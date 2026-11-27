"""턴 처리 루프 (server.md 5절). core.step, AI 호출, 기록, 배경 작업 넣기를 한곳에서 잇는다.

core.step은 한 행동에 두 번 불린다 (CO-0a). 첫 호출은 허용 여부와 필요한 AI 역할을 알려 주고,
그 상태는 프롬프트를 만드는 데만 쓴다. 결과는 처음과 같은 원래 상태와 함께 두 번째 호출에 넣는다.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Callable, Optional, Sequence

from lh.core import select as sel
from lh.core.machine import active_topic, arrive_due, step
from lh.core.prompt import GLOSSARY_RECENT_N, PromptCtx, build
from lh.core.types import (
    EVENT_AI,
    EVENT_ARRIVE,
    EVENT_HINT_NOTICE,
    EVENT_SYSTEM,
    FORM_DEFAULT,
    HINT_LAST_HINT,
    RUN_PHASES,
    Action,
    AiRole,
    AreaStatus,
    Card,
    CardKind,
    CardStatus,
    CardView,
    Challenge,
    CycleState,
    Event,
    Mode,
    Phase,
    RunRecord,
    StepCtx,
    StepResult,
    SubjectConfig,
    TurnRecord,
    VerdictReply,
)
from lh.core.validate import Ok, Reject, ValidateCtx, key_form, parse
from lh.memory.backup import daily_backup
from lh.memory.candidates import append_candidate
from lh.memory.cycle import write_cycle
from lh.memory.search import format_for_prompt, query_for

from .ai import AiBackend
from .consts import DEFAULT_FALLBACK, VM_READY_POLL_S, VM_READY_WAIT_S
from .errors import E_BAD_INPUT, E_BUSY, E_NO_RUN, E_PHASE, E_STALE, E_VM, ApiError
from .subject import Accepted, ModeSlot, SubjectRuntime

log = logging.getLogger("lh.server.turn")

EnqueueCard = Callable[[str, str, int, str], None]

_DETAIL = {
    E_PHASE: "지금 단계에서 허용되지 않는 행동",
    E_NO_RUN: "실행 기록이 없음",
    E_BAD_INPUT: "입력을 처리할 수 없음",
}
# 한 번의 검색에서 가져오는 카드 수 (ME-17의 k 기본값)
SEARCH_K = 8
# SV-17 term 요청에 붙는 context의 최대 글자 수
TERM_CONTEXT_MAX = 200
# 본문 글이 꼭 있어야 하는 행동 (IF-8)
_TEXT_ACTIONS = (Action.SUBMIT.value, Action.DISPUTE.value)
# 본문을 상태 처리기에 넘기는 행동. topic(SV-23)과 review(SV-20)는 글이 비어도 된다.
_CARRY_TEXT = _TEXT_ACTIONS + (Action.TOPIC.value, Action.REVIEW.value)
# SV-9d 받아들여진 뒤 도착지 설명을 이어 붙일 수 있는 행동
_ARRIVE_AFTER = (
    Action.SUBMIT.value,
    Action.DISPUTE.value,
    Action.REVEAL_CONFIRM.value,
    Action.GIVEUP.value,
)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def areas_for(cfg: SubjectConfig, cards: Sequence[Card]) -> tuple[AreaStatus, ...]:
    """영역 완료 여부는 저장하지 않고 카드에서 계산한다. 이번 턴의 카드 갱신이 끝난 뒤 다시 계산하는 데 쓴다."""
    return tuple(AreaStatus(a.id, a.label, sel.area_done(cards, a.id, cfg)) for a in cfg.areas)


def affected_keys(rec: TurnRecord) -> tuple[str, ...]:
    """이 턴이 머리 필드를 바꾸는 카드 키. 조합이면 쓰인 단위의 neighbors도 바뀐다 (ME-5)."""
    ch = rec.challenge
    # topic 기록은 과제를 제시하거나 판정하지 않아 카드를 바꾸지 않는다 (SV-23)
    if ch is None or ch.card_key is None or rec.action == Action.TOPIC.value:
        return ()
    keys = [ch.card_key]
    if ch.kind in ("combo", "why"):
        keys += list(ch.uses)
    return tuple(dict.fromkeys(keys))


def verdict_history(records: Sequence[TurnRecord], ch: Optional[Challenge]) -> tuple[VerdictReply, ...]:
    """이번 과제의 판정 이력, 오래된 순. 과제를 제시한 턴(next, system)에서 거슬러 오르기를 멈춘다."""
    if ch is None:
        return ()
    out = []
    for rec in reversed(records):
        if rec.challenge != ch:
            break
        if rec.verdict is not None:
            out.append(rec.verdict)
        if rec.action in (Action.NEXT.value, EVENT_SYSTEM):
            break
    return tuple(reversed(out))


def last_learner_text(records: Sequence[TurnRecord], ch: Optional[Challenge]) -> Optional[str]:
    """이의 재판정 때 함께 보여 줄 학습자의 마지막 설명."""
    if ch is None:
        return None
    for rec in reversed(records):
        if rec.challenge != ch:
            break
        if rec.action == Action.SUBMIT.value and rec.learner_text:
            return rec.learner_text
        if rec.action in (Action.NEXT.value, EVENT_SYSTEM):
            break
    return None


def challenge_learner_texts(records: Sequence[TurnRecord], ch: Optional[Challenge]) -> tuple[str, ...]:
    """arrive 입력. 이번 과제에서 학습자가 설명으로 낸 글들, 오래된 순. 힌트나 포기 요청 글은 뺀다."""
    if ch is None:
        return ()
    out = []
    for rec in reversed(records):
        if rec.challenge != ch:
            break
        if rec.action == Action.SUBMIT.value and rec.learner_text:
            out.append(rec.learner_text)
        if rec.action in (Action.NEXT.value, EVENT_SYSTEM):
            break
    return tuple(reversed(out))


def challenge_runs(records: Sequence[TurnRecord], ch: Optional[Challenge]) -> tuple[RunRecord, ...]:
    """arrive 입력. 이번 과제의 마지막 실행 기록. why 과제는 직전 조합 과제의 실행 기록을 쓴다."""
    if ch is None:
        return ()
    for rec in reversed(records):
        rc = rec.challenge
        if rc is None:
            continue
        same = rc == ch or (ch.kind == "why" and rc.kind == "combo" and rc.card_key == ch.card_key)
        if same and rec.runs:
            return rec.runs
    return ()


@dataclass(frozen=True)
class AiOutcome:
    """AI 루프의 결과. result가 None이면 재생성 상한에 걸린 것이다."""

    role: str
    result: Optional[dict[str, Any]]
    attempts: int
    ms: int
    reasons: tuple[str, ...]
    cache_read: int
    cache_write: int


class Engine:
    def __init__(
        self,
        ai: AiBackend,
        enqueue_card: EnqueueCard,
        clock: Callable[[], str] = now_iso,
    ) -> None:
        self.ai = ai
        self._enqueue = enqueue_card
        self.clock = clock

    # ---------------------------------------------------------------- 진입점

    async def act(
        self,
        sub: SubjectRuntime,
        seq: int,
        action: str,
        text: Optional[str],
        mode: Mode = Mode.PRACTICE,
    ) -> dict[str, Any]:
        """SV-9b 요청 처리기와 분리된 작업으로 돌려, 화면이 끊겨도 AI 호출과 기록이 끝까지 간다."""
        task = asyncio.ensure_future(self._act(sub, sub.slot(mode), seq, action, text))
        task.add_done_callback(_retrieve)
        return await asyncio.shield(task)

    async def _act(
        self, sub: SubjectRuntime, slot: ModeSlot, seq: int, action: str, text: Optional[str]
    ) -> dict[str, Any]:
        self._check_text(sub, slot, action, text)
        if action not in _CARRY_TEXT:
            text = None
        # SV-4 같은 요청이 다시 오면 처리하지 않고 직전 응답을 돌려준다. 이 검사가 먼저다.
        last = slot.last_accepted
        if last is not None and (last.seq, last.action, last.text) == (seq, action, text):
            return last.response
        # SV-5 잠금이 쥐어져 있으면 기다리지 않는다. 확인과 획득 사이에 await가 없어 쪼개지지 않는다.
        if sub.lock.locked():
            raise ApiError(E_BUSY, "같은 과목의 AI 턴이 진행 중")
        try:
            async with sub.lock:
                try:
                    if seq != slot.state.seq:
                        raise ApiError(
                            E_STALE,
                            f"요청 seq {seq}가 현재 {slot.state.seq}와 다름",
                            slot.snapshot(),
                        )
                    if action == Action.RESET_VM.value:
                        return self._reset_vm(sub, slot)
                    self._check_vm(sub, slot, action)
                    if slot.state.phase is Phase.IDLE and action == Action.NEXT.value:
                        await self.ensure_track_started(sub, slot)
                    accepted, snap = await self._drive(sub, slot, action, text)
                    if accepted:
                        slot.last_accepted = Accepted(seq, action, text, snap)
                    return snap
                finally:
                    if slot.busy:
                        slot.busy = False
                        slot.push_state()
        finally:
            sub.flush_runs()  # 턴이 도는 동안 쌓인 다른 모드의 기록을 잠금이 풀린 뒤 합친다

    async def start_idle(self, sub: SubjectRuntime) -> None:
        """SV-8 idle에서 화면이 붙으면 잠금을 쥐고 system 이벤트를 넣는다. 다른 턴이 돌고 있으면 건너뛴다.

        practice에만 한다 (SV-20). 샌드박스에는 idle이 없다.
        """
        slot = sub.slot(Mode.PRACTICE)
        if sub.lock.locked():
            return
        try:
            async with sub.lock:
                if slot.state.phase is not Phase.IDLE:
                    return
                try:
                    await self.ensure_track_started(sub, slot)
                    await self._drive(sub, slot, EVENT_SYSTEM, None)
                except ApiError as e:
                    log.warning("과목 %s 시작 턴이 거부됨: %s", sub.id, e)
                except Exception:
                    log.exception("과목 %s 시작 턴이 실패함", sub.id)
                finally:
                    if slot.busy:
                        slot.busy = False
                        slot.push_state()
        finally:
            sub.flush_runs()

    # ---------------------------------------------------------------- 검사

    @staticmethod
    def _check_text(sub: SubjectRuntime, slot: ModeSlot, action: str, text: Optional[str]) -> None:
        if action in _CARRY_TEXT and text is not None:
            if len(text) > sub.cfg.limits.learner_chars:
                raise ApiError(
                    E_BAD_INPUT, f"text는 {sub.cfg.limits.learner_chars}자 이하여야 함"
                )  # SV-6
        needs_text = action == Action.DISPUTE.value or (
            action == Action.SUBMIT.value and slot.state.phase is not Phase.FINAL_RUN
        )
        if needs_text and (text is None or not text.strip()):
            raise ApiError(E_BAD_INPUT, "text가 비어 있음")

    @staticmethod
    def _check_vm(sub: SubjectRuntime, slot: ModeSlot, action: str) -> None:
        """SV-4a 실행 단계의 submit은 VM이 ready가 아니면 core.step 전에 E_VM이다. 최종 과제 검사도 VM이 필요하다."""
        if action != Action.SUBMIT.value:
            return
        if (slot.state.phase in RUN_PHASES or slot.state.phase is Phase.FINAL_RUN) and not sub.vm_ready:
            raise ApiError(E_VM, f"실습 VM을 쓸 수 없음 ({sub.vm_state.value})")

    def _reset_vm(self, sub: SubjectRuntime, slot: ModeSlot) -> dict[str, Any]:
        """SV-4a core.step에 넣지 않고 되돌리기를 배경으로 시작한 뒤 현재 상태를 돌려준다. seq와 턴 기록은 그대로다."""
        if sub.vm is None:
            raise ApiError(E_VM, "이 과목에는 실습 VM이 없음")
        sub.start_reset(final=slot.state.phase is Phase.FINAL_RUN)
        return slot.snapshot()

    async def ensure_track_started(self, sub: SubjectRuntime, slot: ModeSlot) -> None:
        """SV-8 트랙 시작(턴 기록이 하나도 없음)이면 먼저 되돌리기를 끝까지 기다린다. 한 번만 한다."""
        if sub.track_reset_done or sub.vm is None:
            return
        records = await asyncio.to_thread(sub.turnlog.read)
        sub.track_reset_done = True
        if records:
            return
        slot.busy = True
        slot.push_state()
        res = await sub.vm.snapshot.reset()
        if not res.ok:
            log.warning("과목 %s 트랙 시작 되돌리기 실패: %s %s", sub.id, res.step, res.message)
            return
        # 되돌린 직후에는 터미널 세션이 아직 붙지 않았다. 첫 단위의 존재 확인이 건너뛰어지지 않게 붙기를 잠시 기다린다.
        deadline = time.monotonic() + VM_READY_WAIT_S
        while not sub.vm_ready and time.monotonic() < deadline:
            await asyncio.sleep(VM_READY_POLL_S)

    # ---------------------------------------------------------------- 한 턴

    def _step_ctx(self, sub: SubjectRuntime, cards: CardView, now: str) -> StepCtx:
        return StepCtx(now=now, cfg=sub.cfg, cards=cards, vm_ready=sub.vm_ready)

    async def _drive(
        self, sub: SubjectRuntime, slot: ModeSlot, action: str, text: Optional[str]
    ) -> tuple[bool, dict[str, Any]]:
        """행동 하나를 끝까지 처리한다. 잠금은 호출한 쪽이 쥐고 있다. (받아들여졌는가, 응답 본문)을 돌려준다.

        SV-9d 받아들여진 뒤 대상 과제가 맞음이거나 정답 공개 상태면 같은 잠금 안에서 arrive를 잇는다.
        """
        accepted, snap = await self._drive_once(sub, slot, action, text)
        if accepted and action in _ARRIVE_AFTER and arrive_due(slot.state):
            try:
                _, snap = await self._drive_once(sub, slot, EVENT_ARRIVE, None, chained=True)
            except Exception:
                # 도착지 설명은 덤이다. 실패해도 이미 받아들여진 턴은 그대로 두고 arrival은 비운다.
                log.warning("과목 %s 도착지 설명 잇기가 실패함", sub.id, exc_info=True)
                snap = slot.push_state()
        return accepted, snap

    async def _drive_once(
        self, sub: SubjectRuntime, slot: ModeSlot, action: str, text: Optional[str], chained: bool = False
    ) -> tuple[bool, dict[str, Any]]:
        state = slot.state
        cards = await asyncio.to_thread(sub.store.load_all)
        ctx = self._step_ctx(sub, cards, self.clock())
        first = _checked(step(state, Event(action=action, text=text), ctx))
        outcome: Optional[AiOutcome] = None
        result = first
        if first.need_ai is not None or first.need_check:
            slot.busy = True
            slot.push_state()
            try:
                if first.need_ai is not None:
                    outcome = await self._ai_loop(
                        sub, slot, first.need_ai, first.state, cards, ctx.now, action, text
                    )
                    if outcome.result is None:
                        return False, self._fallback(sub, slot, state, outcome, mark=not chained)
                    redirect = self._intent_redirect(state, first.need_ai, outcome.result)
                    if redirect is not None:
                        # SV-9e 판정을 버리고 같은 글로 힌트나 포기를 처리한다. 판정 호출은 기록에 남기지 않는다.
                        slot.busy = False
                        return await self._drive_once(sub, slot, redirect, text)
                    event = Event(
                        action=EVENT_AI,
                        text=text,
                        ai={
                            "role": outcome.role,
                            "result": outcome.result,
                            "origin": action,
                            "attempts": outcome.attempts,
                            "ms": outcome.ms,
                            "fallback": False,
                        },
                    )
                else:
                    assert sub.vm is not None
                    event = Event(action=EVENT_AI, text=text, check=await sub.vm.lab.check())
                # CO-0a 두 번째 호출은 첫 호출과 같은 판단 재료(카드, vm_ready)를 써야 같은 계획이 나온다.
                # AI를 기다리는 사이 VM이 붙으면 계획이 워밍업으로 바뀌어 E_PHASE가 나기 때문이다. 시각만 새로 잰다.
                ctx = replace(ctx, now=self.clock())
                result = _checked(step(state, event, ctx))
            except BaseException:
                slot.busy = False
                slot.push_state()
                raise
        assert result.record is not None
        return True, await self._accept(sub, slot, state, result, ctx, outcome)

    @staticmethod
    def _intent_redirect(state: CycleState, role: AiRole, result: dict[str, Any]) -> Optional[str]:
        """SV-9e verdict 결과의 intent가 hint나 giveup이면 대신 처리할 행동. 아니면 None이다."""
        if role is not AiRole.VERDICT:
            return None
        intent = result.get("intent")
        if intent == "giveup":
            return Action.GIVEUP.value
        if intent == "hint":
            # CO-4c 힌트 사다리가 끝났으면 공개하지 않고 안내만 붙인다.
            return EVENT_HINT_NOTICE if state.hint_rung >= HINT_LAST_HINT else Action.HINT.value
        return None

    def _fallback(
        self, sub: SubjectRuntime, slot: ModeSlot, state: CycleState, outcome: AiOutcome, mark: bool = True
    ) -> dict[str, Any]:
        """SV-9a 새 상태를 버리고 행동 전 상태에 fallback만 채운다. seq, phase, hint_rung은 그대로이고 기록은 없다.

        mark가 거짓이면 기본 문구를 붙이지 않는다. 이어 붙이는 arrive가 실패한 경우(SV-9d)다.
        """
        text = sub.cfg.prompts.get("fallback") or DEFAULT_FALLBACK
        slot.busy = False
        if mark:
            slot.state = slot.settle_runs(state, replace(state, fallback=text), self.clock())
        self._write_metrics(sub, state.seq, outcome, fallback=True, verdict=None)
        return slot.push_state()

    async def _accept(
        self,
        sub: SubjectRuntime,
        slot: ModeSlot,
        old: CycleState,
        result: StepResult,
        ctx: StepCtx,
        outcome: Optional[AiOutcome],
    ) -> dict[str, Any]:
        rec = result.record
        assert rec is not None
        # SV-21 새로 제시된 단위가 카탈로그에 없어 AI가 meta를 냈으면 후보 파일에 남긴다.
        presented = result.state.challenge if result.state.challenge != old.challenge else None
        areas = await asyncio.to_thread(self._persist, sub, rec, result.state, presented)
        new = slot.settle_runs(old, replace(result.state, areas=areas), ctx.now)
        slot.state = new
        slot.busy = False
        snap = slot.push_state()
        # 도착지 설명 턴은 카드 상태를 바꾸지 않으니 카드 요약 작업을 넣지 않는다 (CO-4b).
        for key in () if rec.action == EVENT_ARRIVE else affected_keys(rec):
            self._enqueue(sub.id, key, rec.seq, rec.mode.value)
        self._write_metrics(sub, rec.seq, outcome, fallback=False, verdict=rec.verdict.verdict.value if rec.verdict else None)
        if new.phase is Phase.FINAL_RUN and old.phase is not Phase.FINAL_RUN:
            sub.start_reset(final=True)
        return snap

    @staticmethod
    def _persist(
        sub: SubjectRuntime, rec: TurnRecord, state: CycleState, presented: Optional[Challenge] = None
    ) -> tuple[AreaStatus, ...]:
        """ME-1, ME-3 턴 기록을 먼저 쓰고 상태 파일을 나중에 쓴다. 다음 턴이 이번 판정을 보도록 카드 머리 필드도 지금 맞춘다."""
        try:
            daily_backup(sub.paths, rec.ts, sub.cfg.timezone)  # ME-21
        except Exception:
            log.warning("과목 %s 일별 사본을 만들지 못함", sub.id, exc_info=True)
        sub.turnlog.append(rec)
        if presented is not None and rec.mode is Mode.PRACTICE:
            try:
                append_candidate(sub.paths.candidates, presented, rec.ts)
            except OSError:
                log.warning("과목 %s 카탈로그 후보를 쓰지 못함", sub.id, exc_info=True)
        records = sub.turnlog.read()
        for key in affected_keys(rec):
            sub.store.refresh(key, records)
        areas = areas_for(sub.cfg, sub.store.load_all().cards)
        write_cycle(sub.paths, replace(state, areas=areas))
        return areas

    def _write_metrics(
        self,
        sub: SubjectRuntime,
        seq: int,
        outcome: Optional[AiOutcome],
        *,
        fallback: bool,
        verdict: Optional[str],
    ) -> None:
        try:
            sub.metrics.turn(
                ts=self.clock(),
                subject=sub.id,
                seq=seq,
                role=outcome.role if outcome else "none",
                attempts=outcome.attempts if outcome else 0,
                ms=outcome.ms if outcome else 0,
                fallback=fallback,
                reject_reasons=list(outcome.reasons) if outcome else [],
                verdict=verdict,
                cache_read=outcome.cache_read if outcome else 0,
                cache_write=outcome.cache_write if outcome else 0,
            )
        except OSError:
            log.warning("측정 기록을 쓰지 못함", exc_info=True)

    # ---------------------------------------------------------------- AI 루프 (SV-9)

    async def _ai_loop(
        self,
        sub: SubjectRuntime,
        slot: ModeSlot,
        role: AiRole,
        pstate: CycleState,
        cards: CardView,
        now: str,
        action: str,
        text: Optional[str],
    ) -> AiOutcome:
        cfg = sub.cfg
        if slot.mode is Mode.SANDBOX:
            # CO-29 샌드박스는 마지막 실행 기록 하나만 본다. 앞선 기록이 프롬프트에 섞이지 않게 한다.
            pstate = replace(pstate, runs=pstate.runs[-1:])
        pctx = await self._prompt_ctx(sub, slot, role, pstate, cards, now, action, text)
        vctx = self._validate_ctx(cfg, role, pstate, cards, pctx.allowed_keys, now)
        reasons: list[str] = []
        retry: Optional[str] = None
        cache_read = cache_write = 0
        t0 = time.monotonic()
        for attempt in range(1, cfg.ai.max_attempts + 1):
            prompt = build(role, pstate, replace(pctx, retry_reason=retry))
            reply = await self.ai.call(
                role.value,
                prompt,
                model=cfg.ai.model_turn,
                effort=cfg.ai.effort_turn,
                timeout_s=cfg.ai.timeout_s,
            )
            cache_read += reply.cache_read
            cache_write += reply.cache_write
            if not reply.ok:
                # 타임아웃을 포함한 호출 실패는 거부 한 번으로 친다 (SV-12)
                reasons.append("ai_call_failed")
                log.warning("과목 %s %s 호출 실패: %s", sub.id, role.value, reply.error)
                continue
            res = parse(role, reply.text, vctx)
            if isinstance(res, Ok) and role is AiRole.UNIT:
                res = await self._check_unit_exists(sub, res, reply.text, vctx)
            if isinstance(res, Ok) and slot.mode is Mode.SANDBOX and role is AiRole.VERDICT:
                # CO-29 샌드박스에는 힌트와 포기가 없다. 설명으로 읽어 판정하게 다시 부른다.
                if res.data.get("intent") != "explain":
                    res = Reject("intent_not_allowed_in_sandbox (judge the explanation, intent must be explain)")
            if isinstance(res, Ok):
                ms = int((time.monotonic() - t0) * 1000)
                return AiOutcome(role.value, res.data, attempt, ms, tuple(reasons), cache_read, cache_write)
            assert isinstance(res, Reject)
            reasons.append(res.reason)
            retry = res.reason
        ms = int((time.monotonic() - t0) * 1000)
        return AiOutcome(role.value, None, cfg.ai.max_attempts, ms, tuple(reasons), cache_read, cache_write)

    async def _check_unit_exists(
        self, sub: SubjectRuntime, ok: Ok, raw: str, vctx: ValidateCtx
    ) -> Any:
        """CO-16, CO-24 VM이 ready일 때만 단위 형식에 맞는 토큰의 존재를 묻는다. 판정은 validate가 한 곳에서 한다.

        sql은 물음이 없어 prober가 None을 돌려주고 건너뛴다.
        """
        form = ok.data.get("form", FORM_DEFAULT)
        rule = sub.cfg.rule_for(form)
        if rule is None or not rule.exists_check or sub.vm is None:
            return ok
        words = str(ok.data["unit"]).split()
        if not words:
            return ok
        try:
            # 기준 자료와 같은 토큰 고르기를 쓴다 (script는 경로나 .py 낱말)
            token = sub.vm.probe._pick_token(words, form)
            exists = await sub.vm.probe.exists(form, token)
        except Exception:
            log.warning("단위 존재 확인에 실패해 건너뜀", exc_info=True)
            return ok
        if exists is None:
            return ok
        return parse(AiRole.UNIT, raw, replace(vctx, unit_exists=exists))

    @staticmethod
    def _validate_ctx(
        cfg: SubjectConfig,
        role: AiRole,
        pstate: CycleState,
        cards: CardView,
        allowed: tuple[str, ...],
        now: str,
    ) -> ValidateCtx:
        units = [c for c in cards.cards if c.kind is CardKind.UNIT]
        return ValidateCtx(
            cfg=cfg,
            area_current=pstate.area_current,
            verified_keys=_verified_keys(cards),
            allowed_keys=allowed,
            known_unit_keys=tuple(c.key for c in units),
            topic_active=active_topic(pstate, now, cfg) is not None,  # SV-23, CO-27
        )

    async def _prompt_ctx(
        self,
        sub: SubjectRuntime,
        slot: ModeSlot,
        role: AiRole,
        pstate: CycleState,
        cards: CardView,
        now: str,
        action: str,
        text: Optional[str],
    ) -> PromptCtx:
        cfg = sub.cfg
        ch = pstate.challenge
        base = sel.allowed_keys(cards.cards, now, cfg, pstate.area_current)
        allowed: tuple[str, ...] = ()
        if role is AiRole.GOAL:
            allowed = base
        elif role in (AiRole.HINT, AiRole.WHY):
            # SV-9-ctx 지금 다루는 단위 이름이 든 힌트가 허용 밖 토큰으로 거부되지 않게 현재 과제의 키를 더한다.
            extra = ((ch.card_key,) if ch is not None and ch.card_key else ()) + (
                ch.uses if ch is not None else ()
            )
            allowed = tuple(dict.fromkeys(base + extra))
        # 턴 순번과 과제 경계는 모드마다 따로라서 이 모드의 기록만 본다 (SV-19)
        records = [r for r in await asyncio.to_thread(sub.turnlog.read) if r.mode is slot.mode]
        learner = text if action in (Action.SUBMIT.value, Action.REVIEW.value) else None
        dispute = text if action == Action.DISPUTE.value else None
        if dispute is not None:
            learner = last_learner_text(records, ch)
        reference = await self._reference(sub, role, ch)
        arrive_runs: tuple[RunRecord, ...] = ()
        learner_texts: tuple[str, ...] = ()
        if role is AiRole.ARRIVE and slot.mode is Mode.PRACTICE:
            arrive_runs = challenge_runs(records, ch)
            learner_texts = challenge_learner_texts(records, ch)
        # 샌드박스는 같은 명령을 다시 봐도 새 판정이다. 앞선 보기의 판정과 설명을 이력으로 싣지 않는다.
        history = verdict_history(records, ch) if slot.mode is Mode.PRACTICE else ()
        return PromptCtx(
            cfg=cfg,
            allowed_keys=allowed,
            review_pick=sel.review_pick_key(cards.cards, now, cfg, pstate.area_current),
            card_results=await self._card_results(sub, role, pstate, cards, learner),
            verdict_history=history,
            learner_text=learner,
            reference=reference,
            dispute_text=dispute,
            glossary_recent=await self._glossary_recent(sub),
            glossary_meanings=await self._glossary_meanings(sub),
            arrive_runs=arrive_runs,
            learner_texts=learner_texts,
            verified_keys=_verified_keys(cards),
            now=now,
        )

    @staticmethod
    async def _glossary_recent(sub: SubjectRuntime) -> tuple[str, ...]:
        """ME-25 상태 요약에 넣을 최근 용어. 읽지 못해도 턴은 간다."""
        if sub.glossary is None:
            return ()
        try:
            return tuple(await asyncio.to_thread(sub.glossary.recent, GLOSSARY_RECENT_N))
        except Exception:
            log.warning("용어집을 읽지 못해 없이 진행", exc_info=True)
            return ()

    @staticmethod
    async def _glossary_meanings(sub: SubjectRuntime) -> tuple[tuple[str, str], ...]:
        """ME-26 이미 보여 준 용어 뜻. 읽지 못해도 턴은 간다."""
        if sub.glossary is None:
            return ()
        try:
            return tuple(await asyncio.to_thread(sub.glossary.recent_meanings, GLOSSARY_RECENT_N))
        except Exception:
            log.warning("용어 뜻을 읽지 못해 없이 진행", exc_info=True)
            return ()

    # ---------------------------------------------------------------- 용어 뜻 (SV-17)

    async def term(
        self, sub: SubjectRuntime, term: str, context: Optional[str], mode: Mode = Mode.PRACTICE
    ) -> dict[str, Any]:
        """SV-17 사이클 상태, seq, 과목 잠금을 건드리지 않는다. 용어집에 있으면 AI 없이 돌려준다."""
        term = term.strip()
        lim = sub.cfg.limits
        if not term or len(term) > lim.term_chars:
            raise ApiError(E_BAD_INPUT, f"term은 1자 이상 {lim.term_chars}자 이하여야 함")
        if context is not None and len(context) > TERM_CONTEXT_MAX:
            raise ApiError(E_BAD_INPUT, f"context는 {TERM_CONTEXT_MAX}자 이하여야 함")
        gl = sub.glossary
        if gl is not None:
            hit = await asyncio.to_thread(gl.lookup, term)
            if hit is not None:
                return {"term": term, "meaning": hit["meaning"], "cached": True}
        state = sub.slot(mode).state
        ch = state.challenge
        units = tuple(
            dict.fromkeys(
                ([ch.text] if ch is not None and ch.kind in ("unit", "warmup") else [])
                + ([ch.card_key] if ch is not None and ch.card_key else [])
                + list(ch.uses if ch is not None else ())
            )
        )
        vctx = ValidateCtx(cfg=sub.cfg, area_current=state.area_current, current_units=units)
        pctx = PromptCtx(
            cfg=sub.cfg,
            term_text=term,
            term_context=context,
            glossary_recent=await self._glossary_recent(sub),
        )
        retry: Optional[str] = None
        for _ in range(sub.cfg.ai.max_attempts):
            prompt = build(AiRole.TERM, state, replace(pctx, retry_reason=retry))
            reply = await self.ai.call(
                AiRole.TERM.value,
                prompt,
                model=sub.cfg.ai.model_turn,
                effort=sub.cfg.ai.effort_turn,
                timeout_s=sub.cfg.ai.timeout_s,
            )
            if not reply.ok:
                retry = "ai_call_failed"
                continue
            res = parse(AiRole.TERM, reply.text, vctx)
            if isinstance(res, Ok):
                meaning = res.data["meaning"]
                if gl is not None:
                    try:
                        await asyncio.to_thread(gl.store, term, meaning)
                    except OSError:
                        log.warning("용어집에 쓰지 못함", exc_info=True)
                return {"term": term, "meaning": meaning, "cached": False}
            retry = res.reason
        # 기본 문구로 끝나면 용어집에 넣지 않는다.
        return {
            "term": term,
            "meaning": sub.cfg.prompts.get("fallback") or DEFAULT_FALLBACK,
            "cached": False,
        }

    @staticmethod
    async def _reference(sub: SubjectRuntime, role: AiRole, ch: Optional[Challenge]) -> Optional[str]:
        """SV-10 verdict 역할 전에 기준 자료를 얻는다. 3초 제한과 캐시는 Prober가 맡고, 못 얻으면 None이다.

        과제의 형식으로 묻는다 (CO-24). 조합의 단위 키는 형식 접두사를 떼고 형식별로 묶어 묻는다.
        """
        if role not in (AiRole.VERDICT, AiRole.ARRIVE) or sub.vm is None or ch is None:
            return None
        try:
            if ch.kind in ("combo", "why") and ch.uses:
                parts = []
                for form, texts in _uses_by_form(ch.uses).items():
                    got = await sub.vm.probe.reference_for_uses(texts, form)
                    if got:
                        parts.append(got)
                return "\n\n".join(parts) if parts else None
            if ch.kind in ("unit", "warmup"):
                return await sub.vm.probe.reference(ch.text, ch.form)
        except Exception:
            log.warning("기준 자료를 얻지 못해 없이 진행", exc_info=True)
        return None

    @staticmethod
    async def _card_results(
        sub: SubjectRuntime, role: AiRole, pstate: CycleState, cards: CardView, learner: Optional[str]
    ) -> str:
        """ME-19, ME-20 카드 검색 결과. 검색이 실패해도 턴은 간다."""
        q = query_for(role, pstate, sub.cfg, cards.cards, learner)
        if not q.text:
            return ""
        try:
            hits = await asyncio.to_thread(sub.searcher.search, q.text, SEARCH_K, q.exclude)
        except Exception:
            log.warning("카드 검색에 실패해 결과 없이 진행", exc_info=True)
            return ""
        return format_for_prompt(hits)


def _verified_keys(cards: CardView) -> frozenset[str]:
    """CO-11, CO-25, CO-26 이미 verified인 단위의 카드 키. 형식과 변형이 키에 담겨 있다 (IF-32)."""
    return frozenset(
        c.key for c in cards.cards if c.kind is CardKind.UNIT and c.status is CardStatus.VERIFIED
    )


def _uses_by_form(uses: Sequence[str]) -> dict[str, list[str]]:
    """조합의 단위 키를 형식별 단위 글자로 나눈다. 오류 단위 접두사(err:)와 형식 접두사(IF-32)를 뗀다."""
    out: dict[str, list[str]] = {}
    for key in uses:
        bare = key[len("err:") :] if key.startswith("err:") else key
        form = key_form(bare) or FORM_DEFAULT
        out.setdefault(form, []).append(bare[len(form) + 1 :] if form != FORM_DEFAULT else bare)
    return out


def _checked(res: StepResult) -> StepResult:
    if res.error is not None:
        raise ApiError(res.error, _DETAIL.get(res.error, res.error))
    return res


def _retrieve(task: "asyncio.Task[Any]") -> None:
    """요청 처리기가 이미 끊긴 작업의 예외도 한 번은 꺼내 '처리되지 않은 예외' 경고를 막는다."""
    if not task.cancelled():
        task.exception()
