"""과목 하나의 런타임 묶음 (server.md 4절, SV-4, SV-5, SV-8a).

상태, 잠금, 보류 중인 실행 기록, 직전 수락 응답, 붙은 화면들을 한곳에 둔다.
상태를 바꾸는 쪽은 turn.py와 이 파일의 실행 기록 합치기뿐이다.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Awaitable, Optional

from lh.core.types import (
    CycleState,
    RunRecord,
    SubjectConfig,
    VmState,
    parse_ts,
)
from lh.memory.cards import CardStore
from lh.memory.glossary import Glossary
from lh.memory.index import IndexScheduler, SubjectIndex
from lh.memory.paths import StatePaths
from lh.memory.search import SubjectSearch
from lh.memory.turnlog import TurnLog
from lh.vm.factory import Vm

from .consts import WS_MAX_PENDING
from .metrics import Metrics

log = logging.getLogger("lh.server.subject")


class Client:
    """붙은 화면 하나. 보낼 프레임을 순서대로 쌓아 두고 별도 작업이 한 개씩 보낸다."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self._queue: "asyncio.Queue[Optional[str]]" = asyncio.Queue()
        self._task: Optional["asyncio.Task[None]"] = None
        self.dropped = False

    def start(self) -> None:
        self._task = asyncio.ensure_future(self._pump())

    def send(self, frame: dict[str, Any]) -> None:
        """동기 호출이다. 호출 순서가 곧 화면에 가는 순서다."""
        if self.dropped:
            return
        if self._queue.qsize() >= WS_MAX_PENDING:
            # 못 따라오는 화면은 끊는다. 다시 붙으면 처음부터 받는다.
            self.dropped = True
            asyncio.ensure_future(self.ws.close())
            return
        self._queue.put_nowait(json.dumps(frame, ensure_ascii=False, separators=(",", ":")))

    async def _pump(self) -> None:
        try:
            while True:
                data = await self._queue.get()
                if data is None:
                    return
                await self.ws.send_str(data)
        except (ConnectionError, RuntimeError, asyncio.CancelledError):
            return

    async def stop(self) -> None:
        self._queue.put_nowait(None)
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


@dataclass(frozen=True)
class Accepted:
    """SV-4 직전에 받아들인 요청과 그 응답."""

    seq: int
    action: str
    text: Optional[str]
    response: dict[str, Any]


def merge_runs(
    existing: tuple[RunRecord, ...], extra: list[RunRecord], keep: int
) -> tuple[RunRecord, ...]:
    """실행 기록을 이어 붙이고 최근 keep개만 남긴다 (IF-13, IF-21)."""
    return (existing + tuple(extra))[-keep:]


@dataclass
class SubjectRuntime:
    id: str
    label: str
    folder: Path
    cfg: SubjectConfig
    paths: StatePaths
    store: CardStore
    index: SubjectIndex
    scheduler: IndexScheduler
    searcher: SubjectSearch
    turnlog: TurnLog
    metrics: Metrics
    state: CycleState
    vm: Optional[Vm] = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    rev: int = 0
    busy: bool = False
    pending_runs: list[RunRecord] = field(default_factory=list)
    last_accepted: Optional[Accepted] = None
    clients: set[Client] = field(default_factory=set)
    track_reset_done: bool = False
    _run_turn: int = -1
    _run_n: int = 0
    _tasks: set["asyncio.Task[Any]"] = field(default_factory=set)
    _reset_task: Optional["asyncio.Task[Any]"] = None
    lock_file: Any = None
    glossary: Optional[Glossary] = None

    # ---------------------------------------------------------------- 화면에 내려가는 상태

    @property
    def vm_state(self) -> VmState:
        """VmState는 저장하지 않고 이 값을 그때그때 채운다 (IF-13)."""
        return self.vm.connection.state if self.vm is not None else VmState.ABSENT

    @property
    def vm_ready(self) -> bool:
        return self.vm_state is VmState.READY

    def view(self) -> CycleState:
        return replace(self.state, vm=self.vm_state, busy=self.busy)

    def snapshot(self) -> dict[str, Any]:
        """HTTP 응답 본문 { state, rev } (SV-8a)."""
        return {"state": self.view().to_dict(), "rev": self.rev}

    def push_state(self) -> dict[str, Any]:
        """rev를 하나 올리고 모든 화면에 state 프레임을 보낸다. 같은 내용의 HTTP 응답 본문을 돌려준다."""
        self.rev += 1
        snap = self.snapshot()
        self.broadcast({"t": "state", "s": snap["state"], "rev": snap["rev"]})
        return snap

    def broadcast(self, frame: dict[str, Any]) -> None:
        for c in list(self.clients):
            c.send(frame)

    # ---------------------------------------------------------------- 실행 기록 (SV-8)

    def next_run_id(self) -> str:
        """IF-11 r-<턴 순번>-<n>. 턴이 도는 중에 생긴 기록은 그다음 턴에 묶이므로 순번을 하나 더한다."""
        turn = self.state.seq + (2 if self.busy else 1)
        if turn != self._run_turn:
            self._run_turn, self._run_n = turn, 0
        self._run_n += 1
        return f"r-{turn}-{self._run_n}"

    def on_run(self, rec: RunRecord) -> None:
        """새 실행 기록. run 프레임을 보내고, 잠금이 비어 있으면 곧바로 상태에 합친다."""
        self.pending_runs.append(rec)
        self.broadcast({"t": "run", "r": rec.to_dict()})
        if not self.lock.locked():
            self.state = replace(
                self.state, runs=merge_runs(self.state.runs, self.take_pending(), self.cfg.runs.keep)
            )
            self.push_state()

    def take_pending(self) -> list[RunRecord]:
        out, self.pending_runs = self.pending_runs, []
        return out

    def settle_runs(self, old: CycleState, new: CycleState, now: str) -> CycleState:
        """턴이 끝난 새 상태에 보류 기록을 합친다. 새 과제가 제시된 턴이면 제시 이전 기록은 버린다."""
        pending = self.take_pending()
        if new.challenge != old.challenge:
            cut = parse_ts(now)
            pending = [r for r in pending if parse_ts(r.ts) > cut]
        return replace(new, runs=merge_runs(new.runs, pending, self.cfg.runs.keep))

    # ---------------------------------------------------------------- 배경 작업과 VM 되돌리기

    def spawn(self, coro: Awaitable[Any]) -> "asyncio.Task[Any]":
        """끝나기 전에 수거되지 않도록 붙잡아 두는 배경 작업."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: "asyncio.Task[Any]") -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("과목 %s의 배경 작업이 실패함", self.id, exc_info=task.exception())

    def start_reset(self, final: bool) -> bool:
        """VM 되돌리기를 배경으로 시작한다 (SV-4a). 이미 돌고 있으면 새로 시작하지 않고 False."""
        if self.vm is None:
            return False
        if self._reset_task is not None and not self._reset_task.done():
            return False
        self._reset_task = self.spawn(self.vm.snapshot.reset(final=final))
        return True

    async def close(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for c in list(self.clients):
            await c.stop()
            try:
                await c.ws.close()
            except Exception:  # 이미 닫힌 화면
                pass
        self.clients.clear()
        self.scheduler.close()
        if self.vm is not None:
            await self.vm.connection.stop()

