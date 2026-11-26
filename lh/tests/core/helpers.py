"""core 테스트가 함께 쓰는 만들기 도우미. 과목 이름은 일부러 중립 문자열을 쓴다."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional

from lh.core.defaults import load_config
from lh.core.machine import new_state
from lh.core.types import (
    Arrival,
    ArrivalSection,
    Card,
    CardKind,
    CardStatus,
    CardView,
    Challenge,
    CycleState,
    Event,
    Phase,
    RunRecord,
    StepCtx,
    StepResult,
    SubjectConfig,
    Verdict,
    VerdictReply,
    VmState,
)

NOW = "2026-11-26T12:00:00+00:00"
SOME_ARRIVAL = Arrival("one line", (ArrivalSection("what", "body"),), ())


def make_cfg(**over: Any) -> SubjectConfig:
    raw: dict[str, Any] = {
        "areas": [{"id": "a1", "label": "Area One"}, {"id": "a2", "label": "Area Two"}],
        "persona": "tutor",
        "prompts": {"unit": "unit wording", "fallback": "try again"},
        "final_task": {"text": "final situation"},
    }
    raw.update(over)
    return load_config(raw)


def card(
    key: str,
    status: CardStatus = CardStatus.VERIFIED,
    kind: CardKind = CardKind.UNIT,
    area: str = "a1",
    last_seen: str = "2026-11-26T11:00:00+00:00",
    last_verified: Optional[str] = "2026-11-26T11:00:00+00:00",
    fails: int = 0,
    neighbors: tuple[str, ...] = (),
) -> Card:
    return Card(
        key=key,
        kind=kind,
        area=area,
        status=status,
        first_seen=last_seen,
        last_seen=last_seen,
        last_verified=last_verified,
        fails=fails,
        neighbors=neighbors,
        gist=None,
        missing=(),
    )


def run(n: int = 1) -> RunRecord:
    return RunRecord(f"r-1-{n}", "cmd", "out", False, 0, NOW)


def state_in(
    phase: Phase,
    cfg: Optional[SubjectConfig] = None,
    *,
    kind: str = "unit",
    text: str = "u1",
    card_key: Optional[str] = "u1",
    area: str = "a1",
    verdict: Optional[Verdict] = None,
    rung: int = 0,
    runs: bool = False,
    disputed: bool = False,
    prediction: Optional[str] = None,
    arrival: Any = "auto",
) -> CycleState:
    """arrival이 "auto"면 판정이 맞음이거나 정답이 공개된 대상 과제(unit, why)에는 도착지 설명이 이미 있는 것으로 둔다.
    도착지 설명이 없는 상태를 시험하려면 None을 넘긴다 (CO-4b)."""
    cfg = cfg or make_cfg()
    st = new_state("subj", cfg)
    if arrival == "auto":
        arrival = SOME_ARRIVAL if kind in ("unit", "why") else None
    return replace(
        st,
        phase=phase,
        challenge=Challenge(kind, text, card_key, area),
        area_current=area,
        last_verdict=VerdictReply(verdict, "good", None if verdict is Verdict.CORRECT else "look") if verdict else None,
        hint_rung=rung,
        runs=(run(),) if runs else (),
        disputed=disputed,
        prediction=prediction,
        arrival=arrival,
        seq=5,
        vm=VmState.READY,
    )


def ctx_for(
    cfg: Optional[SubjectConfig] = None,
    cards: tuple[Card, ...] = (),
    vm_ready: bool = True,
    now: str = NOW,
) -> StepCtx:
    return StepCtx(now=now, cfg=cfg or make_cfg(), cards=CardView(cards), vm_ready=vm_ready)


def ai_event(
    origin: str, role: str, result: dict[str, Any], text: Optional[str] = None
) -> Event:
    return Event(
        action="ai",
        text=text,
        ai={"origin": origin, "role": role, "result": result, "attempts": 1, "ms": 10, "fallback": False},
    )


def go(
    state: CycleState,
    action: str,
    ctx: StepCtx,
    role: Optional[str] = None,
    result: Optional[dict[str, Any]] = None,
    text: Optional[str] = None,
) -> StepResult:
    """학습자 행동 하나를 끝까지 돌린다. AI가 필요하면 결과를 넣어 두 번째 호출까지 한다."""
    first = step_first(state, action, ctx, text)
    if first.need_ai is None:
        return first
    assert role is not None and result is not None, f"need_ai {first.need_ai}"
    assert first.need_ai.value == role
    from lh.core.machine import step

    return step(state, ai_event(action, role, result, text), ctx)


def step_first(state: CycleState, action: str, ctx: StepCtx, text: Optional[str] = None) -> StepResult:
    from lh.core.machine import step

    return step(state, Event(action=action, text=text), ctx)


def verdict_result(v: str, good: str = "g", look: Optional[str] = "l", terms: tuple = ()) -> dict[str, Any]:
    if v == "correct" and look == "l":
        look = None
    return {"intent": "explain", "verdict": v, "good": good, "look": look, "terms": list(terms)}
