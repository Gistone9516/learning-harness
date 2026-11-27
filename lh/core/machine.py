"""사이클 상태 머신 (core.md 2절, CO-1..CO-7). 입출력 없는 순수 함수다.

step은 두 번 불린다. 학습자 행동이 오면 허용 여부를 보고, AI나 검사가 필요하면
need_ai나 need_check를 돌려준다. 이때 record는 없고 seq도 올리지 않는다.
server가 결과를 action "ai" 이벤트로 다시 넣으면 그때 행동이 받아들여진다.
두 번째 호출에도 state는 첫 호출에 넘긴 원래 상태다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Callable, Mapping, Optional
from zoneinfo import ZoneInfo

from . import select as sel
from .defaults import TOPIC_MAX_CHARS
from .types import (
    FORM_DEFAULT,
    VARIANT_DEFAULT,
    FileNote,
    Mode,
    RunRecord,
    Topic,
    UnitMeta,
    form_unit_key,
    normalize_unit,
    EVENT_AI,
    EVENT_ARRIVE,
    EVENT_HINT_NOTICE,
    EVENT_SYSTEM,
    HINT_LAST_HINT,
    HINT_NONE,
    HINT_REVEALED,
    JUDGED_PHASES,
    RUN_PHASES,
    SCHEMA,
    Action,
    AiMeta,
    AiRole,
    AreaStatus,
    Arrival,
    ArrivalSection,
    Card,
    Challenge,
    CheckResult,
    CycleState,
    Event,
    Phase,
    StepCtx,
    StepResult,
    SubjectConfig,
    TurnRecord,
    Verdict,
    VerdictReply,
    VmState,
    combo_key,
    parse_ts,
)

E_PHASE = "E_PHASE"
# CO-29 sql 감싸개 명령 sql "..."와 화면이 큰따옴표 안에 붙인 \ 이스케이프(WB-36)
_SQL_WRAP = re.compile(r'sql "((?:[^"\\]|\\.)*)"')
_SQL_UNESCAPE = re.compile(r"\\(.)")
E_NO_RUN = "E_NO_RUN"
E_BAD_INPUT = "E_BAD_INPUT"

# 정답 공개 뒤 실행 단계에서 넘어가면 가는 판정 단계 (CO-5)
_RUN_TO_JUDGED = {
    Phase.WARMUP_RUN: Phase.WARMUP_RESULT,
    Phase.UNIT_RUN: Phase.UNIT_EXPLAIN,
    Phase.COMBO_RUN: Phase.COMBO_EXPLAIN,
}
# 예측을 받으면 가는 실행 단계 (2.2 전환표, CO-23)
_PREDICT_TO_RUN = {Phase.WARMUP_PREDICT: Phase.WARMUP_RUN, Phase.UNIT_PREDICT: Phase.UNIT_RUN}
# 실행 단계에서 판정을 받으면 가는 판정 단계 (2.2 전환표)
_SUBMIT_TO_JUDGED = _RUN_TO_JUDGED
_EXPLAIN_PHASES = (Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER)
# CO-4b 도착지 설명을 붙이는 과제 종류. 워밍업, 조합 자체, 최종 과제는 대상이 아니다.
_ARRIVAL_KINDS = ("unit", "why")
# CO-4c 힌트 단계가 끝난 학습자가 힌트를 또 청했을 때의 안내
NOTICE_GIVEUP = "다음은 정답 공개예요. 정답이 보고 싶으면 '포기'라고 써 주세요."


# ---------------------------------------------------------------- 시작 상태, 영역


def _areas(cfg: SubjectConfig, cards: tuple[Card, ...]) -> tuple[AreaStatus, ...]:
    """영역 완료 여부는 저장하지 않고 카드에서 매번 계산한다."""
    return tuple(AreaStatus(a.id, a.label, sel.area_done(cards, a.id, cfg)) for a in cfg.areas)


def new_state(subject: str, cfg: SubjectConfig) -> CycleState:
    """새 과목의 처음 상태 (idle)."""
    return CycleState(
        schema=SCHEMA,
        subject=subject,
        config_hash=cfg.config_hash,
        seq=0,
        phase=Phase.IDLE,
        challenge=None,
        prediction=None,
        last_verdict=None,
        notice=None,
        hint_rung=HINT_NONE,
        hint_text=None,
        disputed=False,
        runs=(),
        areas=tuple(AreaStatus(a.id, a.label, False) for a in cfg.areas),
        area_current=cfg.areas[0].id,
        busy=False,
        fallback=None,
        vm=VmState.ABSENT,
    )


def new_sandbox_state(subject: str, cfg: SubjectConfig) -> CycleState:
    """샌드박스 모드의 처음 상태. idle이 없고 언제나 sandbox 단계다 (CO-23, IF-36)."""
    return replace(new_state(subject, cfg), phase=Phase.SANDBOX, mode=Mode.SANDBOX)


def local_date(now: str, cfg: SubjectConfig) -> str:
    """now를 과목 timezone의 YYYY-MM-DD로 바꾼다 (IF-22a)."""
    return parse_ts(now).astimezone(ZoneInfo(cfg.timezone)).date().isoformat()


def active_topic(state: CycleState, now: str, cfg: SubjectConfig) -> Optional[Topic]:
    """IF-35 오늘 수업. 날짜가 오늘이 아니면 읽을 때 없는 것으로 본다."""
    t = state.topic
    return t if t is not None and t.date == local_date(now, cfg) else None


def _present(
    state: CycleState, challenge: Optional[Challenge], phase: Phase, area_current: str
) -> CycleState:
    """CO-3 새 과제가 제시되면 과제별 값을 처음으로 되돌린다."""
    return replace(
        state,
        phase=phase,
        challenge=challenge,
        area_current=area_current,
        hint_rung=HINT_NONE,
        hint_text=None,
        hint_terms=(),
        disputed=False,
        runs=(),
        last_verdict=None,
        notice=None,
        prediction=None,
        arrival=None,
    )


# ---------------------------------------------------------------- 도착지 설명 (CO-4b)


def arrival_eligible(state: CycleState) -> bool:
    """도착지 설명을 붙일 수 있는 과제인가. unit(과 그 실행 단계)과 why만 해당한다."""
    ch = state.challenge
    return ch is not None and ch.kind in _ARRIVAL_KINDS and state.phase not in (
        Phase.IDLE,
        Phase.TRACK_DONE,
    )


def arrive_due(state: CycleState) -> bool:
    """CO-4b 내부 이벤트 arrive의 허용 조건. 설명이 아직 없고 맞았거나 정답이 공개된 대상 과제."""
    if not arrival_eligible(state) or state.arrival is not None:
        return False
    v = state.last_verdict
    return state.hint_rung == HINT_REVEALED or (v is not None and v.verdict is Verdict.CORRECT)


def _arrival_of(result: Mapping[str, Any], meta: Optional[UnitMeta]) -> Arrival:
    """IF-33 usage와 files는 AI가 아니라 과제의 단위 정보(meta)에서 채운다."""
    return Arrival(
        summary=result["summary"],
        sections=tuple(ArrivalSection(x["title"], x["body"]) for x in result["sections"]),
        terms=tuple(result.get("terms", ())),
        usage=meta.usage if meta else None,
        files=meta.files if meta else (),
    )


def _plan_arrive_now(state: CycleState) -> _Plan:
    """arrive 역할을 부르고 결과를 arrival에 채운다. 단계와 카드 상태는 그대로다."""
    meta = state.challenge.meta if state.challenge else None

    def apply(result, _c):
        return _Outcome(replace(state, arrival=_arrival_of(result, meta)), action=EVENT_ARRIVE)

    return _Plan(role=AiRole.ARRIVE, apply=apply)


def _plan_arrive(state: CycleState) -> _Plan:
    return _plan_arrive_now(state) if arrive_due(state) else _err(E_PHASE)


# ---------------------------------------------------------------- 계획


@dataclass(frozen=True)
class _Plan:
    """한 행동이 어떤 AI나 검사를 필요로 하고, 결과가 오면 무엇이 되는지."""

    error: Optional[str] = None
    role: Optional[AiRole] = None
    need_check: bool = False
    # 첫 호출이 돌려줄 상태. AI 프롬프트가 새 영역을 봐야 할 때만 원래 상태와 다르다.
    prompt_state: Optional[CycleState] = None
    # (ai 결과, 검사 결과) -> 결과 상태와 판정 정보
    apply: Optional[Callable[[Optional[Mapping[str, Any]], Optional[CheckResult]], "_Outcome"]] = None


@dataclass(frozen=True)
class _Outcome:
    state: CycleState
    challenge: Optional[Challenge] = None  # 새로 제시한 과제. 없으면 이전 과제를 기록한다
    verdict: Optional[VerdictReply] = None
    verdict_before: Optional[VerdictReply] = None
    check: Optional[CheckResult] = None
    # 턴 기록에 남길 행동. 없으면 받은 행동 그대로다. next가 도착지 설명을 만들었을 때 등에 쓴다.
    action: Optional[str] = None


def _err(code: str) -> _Plan:
    return _Plan(error=code)


def _verdict_of(result: Mapping[str, Any]) -> VerdictReply:
    return VerdictReply(
        Verdict(result["verdict"]),
        result["good"],
        result.get("look"),
        tuple(result.get("terms", ())),
    )


def _next_allowed(state: CycleState) -> bool:
    """CO-4 넘어가기 조건."""
    p = state.phase
    revealed = state.hint_rung == HINT_REVEALED
    if p is Phase.IDLE:
        return True
    if p in RUN_PHASES:
        return revealed
    if p is Phase.WARMUP_RESULT:
        return state.last_verdict is not None or revealed
    if p in _EXPLAIN_PHASES:
        v = state.last_verdict
        # CO-4 partial에서도 넘어갈 수 있다. wrong만 막힌다.
        return (v is not None and v.verdict is not Verdict.WRONG) or revealed
    return False


def _next_area(cfg: SubjectConfig, cards: tuple[Card, ...], current: str) -> Optional[str]:
    """현재 영역 뒤에서 시작해 한 바퀴 돌며 처음 만나는 미완료 영역. 없으면 None."""
    ids = cfg.area_ids()
    i = ids.index(current)
    for aid in ids[i + 1 :] + ids[: i + 1]:
        if not sel.area_done(cards, aid, cfg):
            return aid
    return None


def _unit_meta(cfg: SubjectConfig, key: str, result: Mapping[str, Any]) -> Optional[UnitMeta]:
    """IF-31 카탈로그 값이 먼저이고, 없으면 AI가 낸 값을 source ai로 쓴다. 둘 다 없으면 None."""
    meta = sel.catalog_meta(cfg, key)
    if meta is not None:
        return meta
    raw = result.get("meta")
    if raw is None:
        return None
    return UnitMeta(
        stars=int(raw["stars"]),
        usage=raw["usage"],
        files=tuple(FileNote(f["path"], f["about"]) for f in raw["files"]),
        predict=bool(raw["predict"]),
        source="ai",
    )


def _plan_unit(state: CycleState, area: str, ctx: StepCtx) -> _Plan:
    """unit 역할로 다음 단위를 받아 unit_run으로 간다. meta.predict가 참이면 unit_predict로 간다 (CO-23)."""
    cfg = ctx.cfg
    topic_on = active_topic(state, ctx.now, cfg) is not None

    def apply(result, _check):
        form = result.get("form", FORM_DEFAULT)
        variant = result.get("variant", VARIANT_DEFAULT)
        key = form_unit_key(result["unit"], form, variant)
        meta = _unit_meta(cfg, key, result)
        # CO-27 오늘 수업이 있으면 AI가 고른 영역으로 건너뛴다.
        where = result["area"] if topic_on else area
        ch = Challenge("unit", result["unit"], key, where, form=form, variant=variant, meta=meta)
        phase = Phase.UNIT_PREDICT if meta is not None and meta.predict else Phase.UNIT_RUN
        return _Outcome(_present(state, ch, phase, where), challenge=ch)

    return _Plan(role=AiRole.UNIT, prompt_state=replace(state, area_current=area), apply=apply)


def _card_challenge(card: Card, cfg: SubjectConfig) -> Challenge:
    """워밍업 과제. 카드 키의 형식 접두사(IF-32)를 떼어 단위 글자만 text로 둔다."""
    text = card.key
    if card.variant != VARIANT_DEFAULT:
        text = text[len("err:") :]
    if card.form != FORM_DEFAULT:
        text = text[len(card.form) + 1 :]
    return Challenge(
        "warmup", text, card.key, card.area, form=card.form, variant=card.variant, meta=sel.catalog_meta(cfg, card.key)
    )


def _plan_start(state: CycleState, ctx: StepCtx) -> _Plan:
    """idle에서 첫 과제를 정한다 (전환표 idle 두 행)."""
    cards = ctx.cards.cards
    cfg = ctx.cfg
    last = sel.last_turn_ts(cards)
    target = sel.warmup_target(cards, ctx.now, cfg)
    if (
        target is not None
        and ctx.vm_ready
        and last is not None
        and parse_ts(ctx.now) - parse_ts(last) >= timedelta(hours=cfg.warmup_gap_hours)
    ):
        ch = _card_challenge(target, cfg)

        def apply_warm(_r, _c):
            return _Outcome(_present(state, ch, Phase.WARMUP_PREDICT, state.area_current), challenge=ch)

        return _Plan(apply=apply_warm)
    return _plan_unit(state, state.area_current, ctx)


def _plan_next(state: CycleState, ctx: StepCtx) -> _Plan:
    """next 행동의 허용 여부와 다음 과제 (CO-4, CO-5)."""
    if not _next_allowed(state):
        return _err(E_PHASE)
    # CO-4b 도착지 설명이 없는 대상 과제는 넘어가지 않고 먼저 설명을 만든다.
    if arrival_eligible(state) and state.arrival is None:
        return _plan_arrive_now(state)
    p, cfg, cards = state.phase, ctx.cfg, ctx.cards.cards
    area = state.area_current

    if p is Phase.IDLE:
        return _plan_start(state, ctx)

    if p in RUN_PHASES:
        # 정답 공개 뒤. 짝이 되는 판정 단계에서 next를 누른 것과 같게 바로 다음 과제로 간다 (CO-5).
        # 판정 단계를 한 번 거치게 하면 학습자가 빈 판정 화면에서 다음을 한 번 더 눌러야 한다.
        return _plan_next(replace(state, phase=_RUN_TO_JUDGED[p]), ctx)

    if p in (Phase.WARMUP_RESULT, Phase.UNIT_EXPLAIN):
        if sel.combo_ready(cards, area, cfg):

            def apply_goal(result, _c):
                uses = tuple(result["uses"])
                ch = Challenge("combo", result["goal"], combo_key(uses), area, uses)
                return _Outcome(_present(state, ch, Phase.COMBO_RUN, area), challenge=ch)

            return _Plan(role=AiRole.GOAL, apply=apply_goal)
        return _plan_unit(state, area, ctx)

    if p is Phase.COMBO_EXPLAIN:
        combo = state.challenge.card_key if state.challenge else None
        combo_uses = state.challenge.uses if state.challenge else ()

        def apply_why(result, _c):
            ch = Challenge("why", result["question"], combo, area, combo_uses)
            return _Outcome(_present(state, ch, Phase.WHY_ANSWER, area), challenge=ch)

        return _Plan(role=AiRole.WHY, apply=apply_why)

    # why_answer
    if not sel.area_done(cards, area, cfg):
        return _plan_unit(state, area, ctx)
    nxt = _next_area(cfg, cards, area)
    if nxt is not None:
        return _plan_unit(state, nxt, ctx)

    def apply_final(_r, _c):
        ch = Challenge("final", str(cfg.final_task.get("text", "")), None, area)
        return _Outcome(_present(state, ch, Phase.FINAL_RUN, area), challenge=ch)

    return _Plan(apply=apply_final)


def _plan_submit(state: CycleState, text: Optional[str]) -> _Plan:
    p = state.phase
    # CO-4a 정답을 본 뒤에는 다시 설명해 맞음을 받을 수 없다. 받으면 실패로 남아야 할 카드가 검증됨이 된다.
    if state.hint_rung == HINT_REVEALED:
        return _err(E_PHASE)

    if p in _PREDICT_TO_RUN:
        # 워밍업과 unit_predict는 같은 처리다. 예측은 빈 문장도 받는다 (CO-23).
        def apply_pred(_r, _c):
            return _Outcome(replace(state, phase=_PREDICT_TO_RUN[p], prediction=text or ""))

        return _Plan(apply=apply_pred)

    if p in RUN_PHASES:
        if not state.runs:
            return _err(E_NO_RUN)

        def apply_run(result, _c):
            return _Outcome(
                replace(
                    state,
                    phase=_SUBMIT_TO_JUDGED[p],
                    last_verdict=_verdict_of(result),
                    disputed=False,
                ),
                verdict=_verdict_of(result),
            )

        return _Plan(role=AiRole.VERDICT, apply=apply_run)

    if p in _EXPLAIN_PHASES:
        v = state.last_verdict
        if v is not None and v.verdict is Verdict.CORRECT:
            return _err(E_PHASE)

        def apply_explain(result, _c):
            return _Outcome(
                replace(state, last_verdict=_verdict_of(result), disputed=False),
                verdict=_verdict_of(result),
            )

        return _Plan(role=AiRole.VERDICT, apply=apply_explain)

    if p is Phase.FINAL_RUN:

        def apply_final(_r, check):
            if check is None:
                raise ValueError("check missing")
            if check.ok:
                return _Outcome(
                    replace(state, phase=Phase.TRACK_DONE, challenge=None, notice=None), check=check
                )
            return _Outcome(replace(state, notice=check.reason), check=check)

        return _Plan(need_check=True, apply=apply_final)

    return _err(E_PHASE)


def _plan_dispute(state: CycleState) -> _Plan:
    if (
        state.phase not in JUDGED_PHASES
        or state.last_verdict is None
        or state.disputed
        or state.hint_rung == HINT_REVEALED  # CO-4a
    ):
        return _err(E_PHASE)

    def apply(result, _c):
        new = _verdict_of(result)
        return _Outcome(
            replace(state, last_verdict=new, disputed=True),
            verdict=new,
            verdict_before=state.last_verdict,
        )

    return _Plan(role=AiRole.VERDICT, apply=apply)


def _plan_hint(state: CycleState) -> _Plan:
    if (state.phase not in RUN_PHASES and state.phase not in JUDGED_PHASES) or not (
        state.hint_rung < HINT_LAST_HINT
    ):
        return _err(E_PHASE)

    def apply(result, _c):
        return _Outcome(
            replace(
                state,
                hint_rung=state.hint_rung + 1,
                hint_text=result["hint"],
                hint_terms=tuple(result.get("terms", ())),
            )
        )

    return _Plan(role=AiRole.HINT, apply=apply)


def _plan_giveup(state: CycleState) -> _Plan:
    """CO-4d 힌트 단계와 상관없이 확인 없이 바로 정답을 공개한다."""
    if (state.phase not in RUN_PHASES and state.phase not in JUDGED_PHASES) or (
        state.hint_rung >= HINT_REVEALED
    ):
        return _err(E_PHASE)

    def apply(result, _c):
        return _Outcome(replace(state, hint_rung=HINT_REVEALED, hint_text=result["answer"], hint_terms=()))

    return _Plan(role=AiRole.REVEAL, apply=apply)


def _plan_hint_notice(state: CycleState) -> _Plan:
    """CO-4c 힌트 사다리가 끝났는데 설명 칸에 힌트를 청하면 공개하지 않고 안내만 붙인다."""
    if (state.phase not in RUN_PHASES and state.phase not in JUDGED_PHASES) or (
        state.hint_rung != HINT_LAST_HINT
    ):
        return _err(E_PHASE)

    def apply(_r, _c):
        return _Outcome(replace(state, notice=NOTICE_GIVEUP), action=Action.HINT.value)

    return _Plan(apply=apply)


def _plan_reveal(state: CycleState) -> _Plan:
    if (state.phase not in RUN_PHASES and state.phase not in JUDGED_PHASES) or (
        state.hint_rung != HINT_LAST_HINT
    ):
        return _err(E_PHASE)

    def apply(result, _c):
        return _Outcome(replace(state, hint_rung=HINT_REVEALED, hint_text=result["answer"], hint_terms=()))

    return _Plan(role=AiRole.REVEAL, apply=apply)


def sandbox_target(run: RunRecord, cfg: SubjectConfig) -> Challenge:
    """CO-29 샌드박스 review의 대상. 실행 기록의 명령이 단위 글자가 된다. 카탈로그에 있으면 meta와 영역을 거기서 가져온다.

    형식은 과목이 sql을 허용하고 명령이 sql 감싸개(VM-17)일 때만 sql이고(감싼 따옴표를 벗긴 문장이 단위),
    그 밖에는 언제나 cmd다. sql과 script의 기본 패턴은 아무 ASCII 명령에나 맞아서, 패턴으로 고르면
    ls 같은 셸 명령까지 sql로 잡혔다(통합 검토, 2026-11-27).
    """
    text = normalize_unit(run.cmd)
    form = FORM_DEFAULT
    m = _SQL_WRAP.fullmatch(text)
    if m is not None and cfg.rule_for("sql") is not None:
        form = "sql"
        text = normalize_unit(_SQL_UNESCAPE.sub(r"\1", m.group(1)))
    key = form_unit_key(text, form)
    entry = cfg.catalog_entry(key)
    area = entry.area if entry is not None else cfg.areas[0].id
    return Challenge("unit", text, key, area, form=form, meta=entry.meta() if entry is not None else None)


def _plan_review(state: CycleState, text: Optional[str], ctx: StepCtx) -> _Plan:
    """CO-23, CO-29 샌드박스에서 마지막 실행 기록 하나를 본다. 설명이 있으면 판정, 없으면 도착지 설명."""
    if not state.runs:
        return _err(E_NO_RUN)
    target = sandbox_target(state.runs[-1], ctx.cfg)
    prompt_state = replace(state, challenge=target)
    if (text or "").strip():

        def apply_verdict(result, _c):
            v = _verdict_of(result)
            return _Outcome(
                replace(state, last_verdict=v, arrival=None, disputed=False), challenge=target, verdict=v
            )

        return _Plan(role=AiRole.VERDICT, prompt_state=prompt_state, apply=apply_verdict)

    def apply_arrive(result, _c):
        return _Outcome(
            replace(state, arrival=_arrival_of(result, target.meta), last_verdict=None), challenge=target
        )

    return _Plan(role=AiRole.ARRIVE, prompt_state=prompt_state, apply=apply_arrive)


def _plan_topic(state: CycleState, text: Optional[str], ctx: StepCtx) -> _Plan:
    """IF-35 오늘 수업을 정하거나(문장) 지운다(빈 문장). practice에서만 받고 AI는 부르지 않는다."""
    if state.mode is not Mode.PRACTICE:
        return _err(E_PHASE)
    t = (text or "").strip()
    if len(t) > TOPIC_MAX_CHARS or "\n" in t or "\r" in t:
        return _err(E_BAD_INPUT)

    def apply(_r, _c):
        topic = Topic(t, local_date(ctx.now, ctx.cfg)) if t else None
        return _Outcome(replace(state, topic=topic))

    return _Plan(apply=apply)


def _decide(state: CycleState, action: str, text: Optional[str], ctx: StepCtx) -> _Plan:
    """행동 하나를 계획으로 바꾼다. 허용과 AI 필요 여부는 모두 여기서만 정한다."""
    if action == Action.TOPIC.value:
        return _plan_topic(state, text, ctx)
    if state.phase is Phase.SANDBOX:
        return _plan_review(state, text, ctx) if action == Action.REVIEW.value else _err(E_PHASE)
    if state.phase is Phase.TRACK_DONE:
        return _err(E_PHASE)
    if action == EVENT_SYSTEM:
        return _plan_start(state, ctx) if state.phase is Phase.IDLE else _err(E_PHASE)
    if action == Action.NEXT.value:
        return _plan_next(state, ctx)
    if action == Action.SUBMIT.value:
        return _plan_submit(state, text)
    if action == Action.DISPUTE.value:
        return _plan_dispute(state)
    if action == Action.HINT.value:
        return _plan_hint(state)
    if action == Action.REVEAL_CONFIRM.value:
        return _plan_reveal(state)
    if action == Action.GIVEUP.value:
        return _plan_giveup(state)
    if action == EVENT_ARRIVE:
        return _plan_arrive(state)
    if action == EVENT_HINT_NOTICE:
        return _plan_hint_notice(state)
    # reset_vm은 server가 step 전에 처리한다. 그 밖의 값도 허용하지 않는다.
    return _err(E_PHASE)


# ---------------------------------------------------------------- step


def step(state: CycleState, event: Event, ctx: StepCtx) -> StepResult:
    if event.action == EVENT_AI:
        return _step_result(state, event, ctx)
    plan = _decide(state, event.action, event.text, ctx)
    if plan.error:
        return StepResult(state=state, error=plan.error)
    if plan.role is not None:
        return StepResult(state=plan.prompt_state or state, need_ai=plan.role)
    if plan.need_check:
        return StepResult(state=state, need_check=True)
    return _accept(state, event.action, event.text, plan, None, None, ctx)


def _step_result(state: CycleState, event: Event, ctx: StepCtx) -> StepResult:
    """AI나 검사 결과가 돌아왔을 때. 원래 행동을 다시 판정해 같은 계획인지 확인한다."""
    if event.check is not None:
        origin = Action.SUBMIT.value
    elif event.ai is not None:
        origin = str(event.ai.get("origin", ""))
    else:
        return StepResult(state=state, error=E_PHASE)
    plan = _decide(state, origin, event.text, ctx)
    if plan.error:
        return StepResult(state=state, error=plan.error)
    if event.check is not None:
        if not plan.need_check:
            return StepResult(state=state, error=E_PHASE)
    else:
        if plan.role is None or event.ai.get("role") != plan.role.value:
            return StepResult(state=state, error=E_PHASE)
    try:
        return _accept(
            state, origin, event.text, plan, event.ai.get("result") if event.ai else None, event, ctx
        )
    except (KeyError, ValueError, TypeError):
        return StepResult(state=state, error=E_BAD_INPUT)


def _accept(
    state: CycleState,
    origin: str,
    text: Optional[str],
    plan: _Plan,
    result: Optional[Mapping[str, Any]],
    event: Optional[Event],
    ctx: StepCtx,
) -> StepResult:
    """받아들여진 행동. seq를 올리고 fallback을 지우고 턴 기록을 만든다 (CO-5c)."""
    assert plan.apply is not None
    check = event.check if event is not None else None
    out = plan.apply(result, check)
    cards = ctx.cards.cards
    new = replace(
        out.state,
        seq=state.seq + 1,
        fallback=None,
        busy=False,
        areas=_areas(ctx.cfg, cards),
    )
    ai_meta: tuple[AiMeta, ...] = ()
    if event is not None and event.ai is not None:
        a = event.ai
        ai_meta = (
            AiMeta(
                role=str(a.get("role")),
                attempts=int(a.get("attempts", 1)),
                ms=int(a.get("ms", 0)),
                fallback=bool(a.get("fallback", False)),
            ),
        )
    record = TurnRecord(
        schema=SCHEMA,
        seq=new.seq,
        ts=ctx.now,
        subject=state.subject,
        phase_before=state.phase,
        phase_after=new.phase,
        action=out.action or origin,
        challenge=out.challenge if out.challenge is not None else state.challenge,
        learner_text=text,
        runs=state.runs,
        verdict=out.verdict,
        verdict_before=out.verdict_before,
        hint_rung=new.hint_rung,
        hint_text=new.hint_text,
        hint_terms=new.hint_terms,
        disputed=new.disputed,
        prediction=new.prediction,
        arrival=new.arrival,
        check=out.check,
        ai=ai_meta,
        mode=new.mode,
    )
    return StepResult(state=new, record=record)
