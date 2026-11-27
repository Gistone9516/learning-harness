"""배경 카드 기록 작업 (ME-8..ME-11).

대기열 처리 스레드는 server/jobs.py가 돌린다. 여기는 일감을 받고(enqueue), 하나를 처리하는
것(process)까지만 맡는다. AI 호출 함수는 server가 만들 때 넘긴다 (IF-2).
"""
from __future__ import annotations

import logging
import queue
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from lh.core import prompt as core_prompt
from lh.core.types import AiRole, Card, Mode, SubjectConfig, TurnRecord
from lh.core.validate import Ok, ValidateCtx
from lh.core.validate import parse as parse_ai

from .cards import CardStore, recent_missing
from .cycle import recover_state
from .paths import StatePaths
from .timeutil import local_date
from .turnlog import TurnLog

log = logging.getLogger("lh.memory.writer")

RETRY_DELAY_SECONDS = 10.0  # ME-11
CARD_ROLE = AiRole.CARD.value
AiCall = Callable[[str, str], str]


@dataclass(frozen=True)
class Job:
    subject: str
    card_key: str
    seq: int
    # 턴 순번은 모드마다 따로 세므로 어느 모드의 기록인지 함께 적는다 (ME-27)
    mode: str = Mode.PRACTICE.value


@dataclass(frozen=True)
class WriterTarget:
    """과목 하나에 작업이 필요로 하는 것. server가 과목을 등록할 때 만든다."""

    paths: StatePaths
    cfg: SubjectConfig
    store: CardStore
    mark_dirty: Callable[[], None]  # ME-9 3번, 색인 갱신 표시 (IndexScheduler.mark)
    metrics: Callable[[dict[str, Any]], None]  # log/metrics.jsonl에 한 줄 남긴다


class WriterError(RuntimeError):
    """AI 응답이 재시도 상한까지 거부되었을 때."""


class Writer:
    def __init__(
        self,
        ai_call: AiCall,
        targets: Callable[[str], WriterTarget],
        sleep: Callable[[float], None] = time.sleep,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        self._ai_call = ai_call
        self._targets = targets
        self._sleep = sleep
        self._retry_delay = retry_delay
        self._queue: "queue.Queue[Job]" = queue.Queue()

    # ---------------------------------------------------------------- 대기열

    def enqueue(self, subject: str, card_key: str, seq: int, mode: str = Mode.PRACTICE.value) -> None:
        """ME-8 턴을 기록한 직후 부른다. 기다리지 않고 바로 돌아온다."""
        self._queue.put(Job(subject, card_key, seq, mode))

    def enqueue_rebuilt(self, subject: str, keys: Sequence[str], records: Sequence[TurnRecord]) -> None:
        """ME-7 새로 만든 카드의 gist 작업을 넣는다. 그 카드의 마지막 판정 기록을 쓴다."""
        for key in keys:
            mine = [r for r in records if r.challenge is not None and r.challenge.card_key == key]
            judged = [r for r in mine if r.verdict is not None]
            pick = (judged or mine or [None])[-1]
            if pick is not None:
                self.enqueue(subject, key, pick.seq, pick.mode.value)

    def next_job(self, timeout: Optional[float] = None) -> Optional[Job]:
        try:
            return self._queue.get(timeout=timeout) if timeout else self._queue.get_nowait()
        except queue.Empty:
            return None

    def pending(self) -> int:
        return self._queue.qsize()

    # ---------------------------------------------------------------- 처리

    def process(self, job: Job) -> bool:
        """ME-11 실패하면 retry_delay 뒤 한 번 다시 하고, 또 실패하면 측정 기록에 남기고 버린다."""
        try:
            target = self._targets(job.subject)
        except Exception as e:
            log.error("과목 %s를 찾지 못해 작업을 버림: %s", job.subject, e)
            return False
        try:
            self._run(job, target)
            return True
        except Exception as e:
            log.warning("카드 작업 실패, %.0f초 뒤 한 번 더: %s %s", self._retry_delay, job, e)
        self._sleep(self._retry_delay)
        try:
            self._run(job, target)
            return True
        except Exception as e:
            log.error("카드 작업을 버림: %s %s", job, e)
            target.metrics(
                {
                    "event": "card_job_failed",
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "subject": job.subject,
                    "card_key": job.card_key,
                    "seq": job.seq,
                    "error": f"{type(e).__name__}: {str(e)[:200]}",
                }
            )
            return False

    def _run(self, job: Job, t: WriterTarget) -> None:
        """ME-9 머리 필드 갱신, 판정이 있었다면 gist와 missing 갱신, 색인 갱신 표시."""
        records = TurnLog(t.paths.turns).read()
        res = t.store.refresh(job.card_key, records)
        if res is None:
            log.warning("턴 로그에 없는 카드라 건너뜀: %s", job.card_key)
            return
        rec = next((r for r in records if r.seq == job.seq and r.mode.value == job.mode), None)
        if (
            rec is not None
            and rec.verdict is not None
            and rec.challenge is not None
            and rec.challenge.card_key == job.card_key
            and not res.read_only
        ):
            self._summarize(job, t, records, rec, res.card)
        t.mark_dirty()

    def _summarize(
        self, job: Job, t: WriterTarget, records: Sequence[TurnRecord], rec: TurnRecord, card: Card
    ) -> None:
        cfg = t.cfg
        cards = t.store.load_all().cards
        upto = [r for r in records if r.seq <= job.seq]
        state = recover_state(upto, cfg, job.subject, cards, rec.mode)
        ctx = core_prompt.PromptCtx(
            cfg=cfg,
            card_results=_card_block(card),
            verdict_history=(rec.verdict,) if rec.verdict else (),
            learner_text=rec.learner_text,
        )
        vctx = ValidateCtx(cfg=cfg, area_current=state.area_current)
        reason: Optional[str] = None
        data: Optional[dict[str, Any]] = None
        for _ in range(cfg.ai.max_attempts):
            prompt = core_prompt.build(AiRole.CARD, state, replace(ctx, retry_reason=reason))
            result = parse_ai(AiRole.CARD, self._ai_call(CARD_ROLE, prompt), vctx)
            if isinstance(result, Ok):
                data = result.data
                break
            reason = result.reason
        if data is None:
            raise WriterError(f"card 응답이 거부됨: {reason}")
        # CO-5a why 판정은 조합 카드의 missing과 last_seen만 바꾼다. gist는 건드리지 않는다.
        is_why = rec.challenge is not None and rec.challenge.kind == "why"
        t.store.update_text(
            job.card_key,
            None if is_why else data["gist"],
            data["missing"],
            local_date(rec.ts, cfg.timezone),
        )


def _card_block(card: Card) -> str:
    """ME-10 card 역할 입력 중 그 카드의 기존 gist와 최근 missing 3개."""
    lines = [f"Card: {card.key}", f"Gist so far: {card.gist or 'none'}"]
    missing = recent_missing(card)
    lines.append("Recent missing:" + ("" if missing else " none"))
    lines += [f"- {m}" for m in missing]
    return "\n".join(lines)
