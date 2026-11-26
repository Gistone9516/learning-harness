"""SSH 연결, PTY 세션 공유, 재연결 (VM-3, VM-5, VM-6, VM-16).

두 부분이다. AsyncSshTransport는 asyncssh를 늦게 가져오는 어댑터이고,
VmConnection은 Transport 포트만 보는 세션 관리자라 가짜 전송으로 시험한다.
"""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping, Optional

from lh.core.types import RunRecord, RunsConfig, VmState

from .capture import Capture
from .consts import (
    NOTE_NO_INTEGRATION,
    NOTE_SESSION_RESTARTED,
    RECENT_OUTPUT_CHARS,
    RECONNECT_DELAYS_S,
)
from .ports import PtySession, SshTarget, Transport, TransportError

# 비밀값을 읽는 환경 변수 이름 (IF-25)
ENV_KEY = "LH_VM_KEY"
ENV_PASSWORD = "LH_VM_PASSWORD"


def target_from_config(vm_cfg: Mapping[str, Any], env: Mapping[str, str]) -> SshTarget:
    """과목 config의 vm 항목과 환경 변수로 접속 대상을 만든다."""
    return SshTarget(
        host=str(vm_cfg.get("host", "")),
        port=int(vm_cfg.get("port", 22)),
        user=str(vm_cfg.get("user", "")),
        probe_user=str(vm_cfg.get("probe_user", "")),
        key_path=env.get(ENV_KEY) or None,
        password=env.get(ENV_PASSWORD) or None,
    )


def reconnect_delay(attempt: int) -> float:
    """VM-16 재연결 간격. attempt는 0부터 센다. 1, 2, 4, 8초 뒤로는 계속 8초다."""
    return RECONNECT_DELAYS_S[min(attempt, len(RECONNECT_DELAYS_S) - 1)]


# ---------------------------------------------------------------- asyncssh 어댑터


class _AsyncSshPty:
    def __init__(self, process: Any) -> None:
        self._p = process

    async def send(self, data: str) -> None:
        self._p.stdin.write(data.encode("utf-8"))

    async def resize(self, cols: int, rows: int) -> None:
        self._p.change_terminal_size(cols, rows)

    async def output(self) -> AsyncIterator[bytes]:
        try:
            while True:
                chunk = await self._p.stdout.read(4096)
                if not chunk:
                    return
                yield chunk
        except Exception as e:  # asyncssh의 예외 종류가 많아 한곳에서 감싼다
            raise TransportError(str(e)) from e

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            self._p.close()


class AsyncSshTransport:
    """asyncssh로 학습자 PTY와 비대화 명령 채널을 연다. 연결은 계정마다 따로 둔다."""

    def __init__(self, target: SshTarget, connect_timeout_s: float = 10.0) -> None:
        self._target = target
        self._timeout = connect_timeout_s
        self._conns: dict[str, Any] = {}

    async def _connect(self, user: str) -> Any:
        try:
            import asyncssh  # 늦게 가져온다. 설치가 없는 환경에서도 이 모듈을 읽을 수 있게 한다.
        except ImportError as e:
            raise TransportError("asyncssh is not installed") from e
        conn = self._conns.get(user)
        if conn is not None and not conn.is_closed():
            return conn
        t = self._target
        opts: dict[str, Any] = {
            "host": t.host,
            "port": t.port,
            "username": user,
            # 호스트 전용 네트워크의 VM이고 되돌릴 때마다 호스트 키가 바뀐다
            "known_hosts": None,
        }
        if t.key_path:
            opts["client_keys"] = [t.key_path]
        if t.password:
            opts["password"] = t.password
        try:
            conn = await asyncio.wait_for(asyncssh.connect(**opts), self._timeout)
        except (OSError, asyncio.TimeoutError, asyncssh.Error) as e:
            raise TransportError(f"connect {user}: {e}") from e
        self._conns[user] = conn
        return conn

    async def open_pty(self, cols: int, rows: int) -> PtySession:
        conn = await self._connect(self._target.user)
        try:
            proc = await conn.create_process(
                term_type="xterm-256color", term_size=(cols, rows), encoding=None
            )
        except Exception as e:
            raise TransportError(f"open pty: {e}") from e
        return _AsyncSshPty(proc)

    async def run(
        self, cmd: str, *, user: str, timeout: float, stdin: Optional[str] = None
    ) -> tuple[int, str]:
        conn = await self._connect(user)
        try:
            res = await asyncio.wait_for(
                conn.run(cmd, input=stdin, check=False, encoding="utf-8", errors="replace"),
                timeout,
            )
        except asyncio.TimeoutError as e:
            raise TransportError("command timed out") from e
        except Exception as e:
            raise TransportError(f"run: {e}") from e
        code = res.exit_status if res.exit_status is not None else 255
        return int(code), str(res.stdout or "")

    async def can_connect(self) -> bool:
        try:
            await self._connect(self._target.probe_user)
        except TransportError:
            return False
        return True

    async def close(self) -> None:
        conns, self._conns = self._conns, {}
        for c in conns.values():
            with contextlib.suppress(Exception):
                c.close()


# ---------------------------------------------------------------- 세션 관리자


@dataclass
class VmListener:
    """연결이 알리는 사건을 받는 쪽. 모두 동기 함수이고 없으면 건너뛴다."""

    on_state: Optional[Callable[[VmState, Optional[str]], None]] = None
    on_output: Optional[Callable[[str], None]] = None
    on_run: Optional[Callable[[RunRecord], None]] = None
    on_note: Optional[Callable[[str], None]] = None


class VmConnection:
    """과목마다 하나. 학습자 PTY 세션을 유지하고 여러 화면이 같은 출력을 보게 한다 (VM-3)."""

    def __init__(
        self,
        transport: Transport,
        runs_cfg: RunsConfig,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        capture: Optional[Capture] = None,
        cols: int = 80,
        rows: int = 24,
    ) -> None:
        self._t = transport
        self.capture = capture or Capture(runs_cfg)
        self._sleep = sleep
        self._cols, self._rows = cols, rows
        self._listeners: list[VmListener] = []
        self._session: Optional[PtySession] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._state = VmState.CONNECTING
        self._detail: Optional[str] = None
        self._recent = ""
        self._suspended = False
        self._stopped = False
        self._resume = asyncio.Event()
        self._resume.set()
        self._had_session = False
        self._fresh = False

    # ------------------------------------------------------------ 구독과 상태

    def add_listener(self, listener: VmListener) -> None:
        self._listeners.append(listener)

    @property
    def state(self) -> VmState:
        return self._state

    @property
    def detail(self) -> Optional[str]:
        return self._detail

    def recent_output(self) -> str:
        """새 화면에 보낼 최근 터미널 출력 (SV-7)."""
        return self._recent

    def report(self, state: VmState, detail: Optional[str] = None) -> None:
        """바깥(스냅숏 되돌리기 등)이 알리는 상태도 같은 길로 퍼뜨린다."""
        if state is self._state and detail == self._detail:
            return
        self._state, self._detail = state, detail
        for ls in self._listeners:
            if ls.on_state:
                ls.on_state(state, detail)

    def _emit_note(self, text: str) -> None:
        for ls in self._listeners:
            if ls.on_note:
                ls.on_note(text)

    # ------------------------------------------------------------ 입력

    async def send_input(self, data: str) -> bool:
        """어느 화면에서 온 입력이든 그대로 넘긴다. 세션이 없으면 버리고 False."""
        s = self._session
        if s is None:
            return False
        self.capture.note_input(data)
        try:
            await s.send(data)
        except TransportError:
            return False
        return True

    async def resize(self, cols: int, rows: int) -> None:
        self._cols, self._rows = cols, rows
        s = self._session
        if s is not None:
            with contextlib.suppress(TransportError):
                await s.resize(cols, rows)

    # ------------------------------------------------------------ 생애

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._loop())

    async def stop(self) -> None:
        self._stopped = True
        self._resume.set()
        await self._drop_session()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        await self._t.close()

    async def suspend(self) -> None:
        """되돌리는 동안 세션을 닫고 재연결을 멈춘다. 상태 알림은 되돌리기 쪽이 맡는다."""
        self._suspended = True
        self._resume.clear()
        await self._drop_session()

    async def resume(self) -> None:
        """되돌리기가 끝난 뒤 새 세션으로 이어 붙게 한다."""
        self._suspended = False
        self._fresh = True
        self._resume.set()

    async def _drop_session(self) -> None:
        s, self._session = self._session, None
        if s is not None:
            with contextlib.suppress(Exception):
                await s.close()

    # ------------------------------------------------------------ 연결 루프 (VM-16)

    async def _loop(self) -> None:
        attempt = 0
        while not self._stopped:
            await self._resume.wait()
            if self._stopped:
                return
            if self._fresh:
                self._fresh = False
                attempt = 0
            if attempt == 0:
                self.report(VmState.CONNECTING)
            try:
                session = await self._t.open_pty(self._cols, self._rows)
            except TransportError:
                self.report(VmState.DISCONNECTED)
                await self._sleep(reconnect_delay(attempt))
                attempt += 1
                continue
            if self._suspended or self._stopped:
                with contextlib.suppress(Exception):
                    await session.close()
                continue
            attempt = 0
            self._session = session
            self.capture.reset()
            if self._had_session:
                # 이전 세션의 화면을 버린다. 남겨 두면 옛 프롬프트 뒤에 새 프롬프트가 같은 줄로 이어 붙는다.
                # 열려 있는 화면에는 터미널 초기화 신호(ESC c)를 보내 같은 상태로 맞춘다.
                self._recent = ""
                for ls in self._listeners:
                    if ls.on_output:
                        ls.on_output("\x1bc")
                self._emit_note(NOTE_SESSION_RESTARTED)
            self._had_session = True
            self.report(VmState.READY)
            await self._pump(session)
            self._session = None
            if self._stopped or self._suspended:
                continue
            self.report(VmState.DISCONNECTED)
            await self._sleep(reconnect_delay(attempt))
            attempt += 1

    async def _pump(self, session: PtySession) -> None:
        try:
            await self._read_all(session)
        except TransportError:
            pass

    async def _read_all(self, session: PtySession) -> None:
        async for chunk in session.output():
            res = self.capture.feed(chunk)
            if res.screen:
                self._recent = (self._recent + res.screen)[-RECENT_OUTPUT_CHARS:]
                for ls in self._listeners:
                    if ls.on_output:
                        ls.on_output(res.screen)
            for r in res.runs:
                for ls in self._listeners:
                    if ls.on_run:
                        ls.on_run(r)
            if res.no_integration:
                self._emit_note(NOTE_NO_INTEGRATION)
