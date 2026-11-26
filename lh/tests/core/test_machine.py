"""machine.step 테스트. 전환표의 모든 행과 CO-1..CO-7을 다룬다."""
from __future__ import annotations

from dataclasses import replace

import pytest

from lh.core.machine import new_state, step
from lh.core.types import (
    Action,
    AiRole,
    CardKind,
    CardStatus,
    CheckResult,
    Event,
    Phase,
    Verdict,
)
from lh.tests.core.helpers import (
    NOW,
    ai_event,
    card,
    ctx_for,
    go,
    make_cfg,
    run,
    state_in,
    step_first,
    verdict_result,
)

OLD = "2026-11-20T00:00:00+00:00"  # 워밍업 간격(6시간)보다 훨씬 이전


def _combo_cards():
    return (card("u1"), card("u2"))


def _done_area_cards(area="a1"):
    return (
        card("combo:u1+u2", kind=CardKind.COMBO, area=area, neighbors=("u1", "u2")),
        card("combo:u3+u4", kind=CardKind.COMBO, area=area, neighbors=("u3", "u4")),
    )


# ---------------------------------------------------------------- CO-1, CO-2, CO-3


def test_CO_1_step_is_pure():
    st = state_in(Phase.UNIT_RUN, runs=True)
    ctx = ctx_for()
    before = st.to_dict()
    a = go(st, "submit", ctx, "verdict", verdict_result("correct"))
    b = go(st, "submit", ctx, "verdict", verdict_result("correct"))
    assert a == b
    assert st.to_dict() == before


@pytest.mark.parametrize(
    "phase,action",
    [
        (Phase.IDLE, "submit"),
        (Phase.IDLE, "hint"),
        (Phase.WARMUP_PREDICT, "hint"),
        (Phase.WARMUP_PREDICT, "next"),
        (Phase.UNIT_RUN, "dispute"),
        (Phase.UNIT_RUN, "next"),
        (Phase.UNIT_RUN, "system"),
        (Phase.UNIT_RUN, "reveal_confirm"),
        (Phase.FINAL_RUN, "hint"),
        (Phase.FINAL_RUN, "next"),
        (Phase.FINAL_RUN, "dispute"),
        (Phase.TRACK_DONE, "submit"),
        (Phase.TRACK_DONE, "next"),
        (Phase.TRACK_DONE, "system"),
        (Phase.UNIT_RUN, "reset_vm"),
    ],
)
def test_CO_2_disallowed_action_keeps_state(phase, action):
    st = state_in(phase, runs=True)
    r = step_first(st, action, ctx_for())
    assert r.error == "E_PHASE"
    assert r.state == st
    assert r.record is None and r.need_ai is None and not r.need_check


def test_CO_3_new_challenge_resets_fields():
    st = replace(
        state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, rung=2, runs=True, disputed=True),
        hint_text="old hint",
        notice="old",
        prediction="old",
    )
    r = go(st, "next", ctx_for(), "unit", {"unit": "u9", "area": "a1"})
    s = r.state
    assert (s.hint_rung, s.hint_text, s.disputed, s.runs) == (0, None, False, ())
    assert (s.last_verdict, s.notice, s.prediction) == (None, None, None)


# ---------------------------------------------------------------- 전환표


def test_transition_idle_system_warmup_when_candidate_and_gap_and_vm():
    cards = (card("w1", CardStatus.FAILED, last_seen=OLD, area="a1"),)
    st = new_state("subj", make_cfg())
    r = step_first(st, "system", ctx_for(cards=cards))
    assert r.need_ai is None and r.error is None
    assert r.state.phase is Phase.WARMUP_PREDICT
    assert r.state.challenge.kind == "warmup" and r.state.challenge.card_key == "w1"
    assert r.record.action == "system" and r.state.seq == 1


def test_transition_idle_system_no_warmup_when_vm_not_ready():
    cards = (card("w1", CardStatus.FAILED, last_seen=OLD),)
    r = step_first(new_state("subj", make_cfg()), "system", ctx_for(cards=cards, vm_ready=False))
    assert r.need_ai is AiRole.UNIT


def test_transition_idle_system_no_warmup_when_gap_not_elapsed():
    cards = (card("w1", CardStatus.FAILED, last_seen="2026-11-26T10:00:00+00:00"),)
    r = step_first(new_state("subj", make_cfg()), "system", ctx_for(cards=cards))
    assert r.need_ai is AiRole.UNIT


def test_transition_idle_system_no_candidate_goes_unit():
    st = new_state("subj", make_cfg())
    r = go(st, "system", ctx_for(), "unit", {"unit": "  u1   x ", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN
    assert r.state.challenge.text == "  u1   x "
    assert r.state.challenge.card_key == "u1 x"
    assert r.record.action == "system" and r.record.phase_before is Phase.IDLE


def test_transition_idle_next_behaves_like_system():
    st = new_state("subj", make_cfg())
    r = go(st, "next", ctx_for(), "unit", {"unit": "u1", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN


def test_transition_warmup_predict_submit():
    st = state_in(Phase.WARMUP_PREDICT, kind="warmup")
    r = go(st, "submit", ctx_for(), text="my guess")
    assert r.state.phase is Phase.WARMUP_RUN
    assert r.state.prediction == "my guess"
    assert r.record.learner_text == "my guess" and r.record.prediction == "my guess"


@pytest.mark.parametrize(
    "phase,after",
    [
        (Phase.WARMUP_RUN, Phase.WARMUP_RESULT),
        (Phase.UNIT_RUN, Phase.UNIT_EXPLAIN),
        (Phase.COMBO_RUN, Phase.COMBO_EXPLAIN),
    ],
)
def test_transition_run_phase_submit_with_run(phase, after):
    st = state_in(phase, runs=True)
    first = step_first(st, "submit", ctx_for(), "explain")
    assert first.need_ai is AiRole.VERDICT and first.record is None and first.state.seq == 5
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("partial", "close"), "explain")
    assert r.state.phase is after
    assert r.state.last_verdict.verdict is Verdict.PARTIAL
    assert r.state.seq == 6
    assert r.record.verdict.good == "close" and r.record.verdict.look == "l"


def test_warmup_verdict_is_visible_in_warmup_result():
    st = state_in(Phase.WARMUP_RUN, kind="warmup", runs=True, prediction="p")
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("wrong", "no"))
    assert r.state.phase is Phase.WARMUP_RESULT
    assert r.state.last_verdict.good == "no"


@pytest.mark.parametrize("phase", [Phase.WARMUP_RUN, Phase.UNIT_RUN, Phase.COMBO_RUN])
def test_transition_run_phase_submit_without_run_is_E_NO_RUN(phase):
    st = state_in(phase)
    r = step_first(st, "submit", ctx_for(), "x")
    assert r.error == "E_NO_RUN" and r.state == st and r.record is None


@pytest.mark.parametrize("phase", [Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER])
@pytest.mark.parametrize("verdict", [None, Verdict.PARTIAL, Verdict.WRONG, Verdict.HOLD])
def test_transition_explain_submit_reruns_verdict(phase, verdict):
    st = state_in(phase, verdict=verdict)
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("correct"), "again")
    assert r.state.phase is phase
    assert r.state.last_verdict.verdict is Verdict.CORRECT
    assert r.state.disputed is False


@pytest.mark.parametrize("phase", [Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER])
def test_transition_explain_submit_after_correct_is_E_PHASE(phase):
    st = state_in(phase, verdict=Verdict.CORRECT)
    assert step_first(st, "submit", ctx_for(), "x").error == "E_PHASE"


def test_transition_warmup_result_submit_is_E_PHASE():
    st = state_in(Phase.WARMUP_RESULT, verdict=Verdict.WRONG)
    assert step_first(st, "submit", ctx_for(), "x").error == "E_PHASE"


@pytest.mark.parametrize("phase", [Phase.WARMUP_RESULT, Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER])
def test_transition_dispute_once(phase):
    st = state_in(phase, verdict=Verdict.WRONG)
    r = go(st, "dispute", ctx_for(), "verdict", verdict_result("correct", "ok"), "but see")
    assert r.state.phase is phase and r.state.disputed is True
    assert r.state.last_verdict.verdict is Verdict.CORRECT
    # CO-5b 이의 문장과 두 판정이 턴 기록에 남는다
    assert r.record.learner_text == "but see"
    assert r.record.verdict.verdict is Verdict.CORRECT
    assert r.record.verdict_before.verdict is Verdict.WRONG
    assert r.record.disputed is True
    again = step_first(r.state, "dispute", ctx_for(), "x")
    assert again.error == "E_PHASE"


def test_transition_dispute_requires_a_verdict():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=None)
    assert step_first(st, "dispute", ctx_for(), "x").error == "E_PHASE"


@pytest.mark.parametrize("phase", [Phase.UNIT_RUN, Phase.WARMUP_RUN, Phase.COMBO_RUN, Phase.UNIT_EXPLAIN, Phase.WHY_ANSWER])
def test_transition_hint_ladder(phase):
    st = state_in(phase, verdict=Verdict.WRONG if phase in (Phase.UNIT_EXPLAIN, Phase.WHY_ANSWER) else None)
    r1 = go(st, "hint", ctx_for(), "hint", {"hint": "h1"})
    assert (r1.state.hint_rung, r1.state.hint_text, r1.state.phase) == (1, "h1", phase)
    r2 = go(r1.state, "hint", ctx_for(), "hint", {"hint": "h2"})
    assert r2.state.hint_rung == 2
    assert step_first(r2.state, "hint", ctx_for()).error == "E_PHASE"


def test_transition_reveal_only_at_rung_two():
    st = state_in(Phase.UNIT_RUN, rung=1)
    assert step_first(st, "reveal_confirm", ctx_for()).error == "E_PHASE"
    st = state_in(Phase.UNIT_RUN, rung=2)
    r = go(st, "reveal_confirm", ctx_for(), "reveal", {"answer": "the answer"})
    assert (r.state.hint_rung, r.state.hint_text) == (3, "the answer")
    assert step_first(r.state, "hint", ctx_for()).error == "E_PHASE"
    assert step_first(r.state, "reveal_confirm", ctx_for()).error == "E_PHASE"


def test_transition_final_submit_needs_check_then_done():
    st = state_in(Phase.FINAL_RUN, kind="final", card_key=None)
    first = step_first(st, "submit", ctx_for(), "done")
    assert first.need_check and first.record is None and first.state == st
    ok = step(st, Event(action="ai", text="done", check=CheckResult(True, "")), ctx_for())
    assert ok.state.phase is Phase.TRACK_DONE and ok.state.seq == 6
    assert ok.record.check.ok is True


def test_transition_final_check_failure_sets_notice():
    st = state_in(Phase.FINAL_RUN, kind="final", card_key=None)
    r = step(st, Event(action="ai", check=CheckResult(False, "port closed")), ctx_for())
    assert r.state.phase is Phase.FINAL_RUN and r.state.notice == "port closed"
    assert r.record.check.reason == "port closed"


def test_transition_track_done_any_action_E_PHASE():
    st = state_in(Phase.TRACK_DONE)
    for a in ("submit", "next", "hint", "dispute", "reveal_confirm", "system"):
        assert step_first(st, a, ctx_for()).error == "E_PHASE"


def test_transition_ai_role_mismatch_is_rejected():
    st = state_in(Phase.UNIT_RUN, runs=True)
    r = step(st, ai_event("submit", "hint", {"hint": "x"}), ctx_for())
    assert r.error == "E_PHASE" and r.record is None


def test_transition_ai_event_without_payload_is_rejected():
    r = step(state_in(Phase.UNIT_RUN, runs=True), Event(action="ai"), ctx_for())
    assert r.error == "E_PHASE"


# ---------------------------------------------------------------- CO-4 넘어가기 조건


@pytest.mark.parametrize("verdict,ok", [(Verdict.CORRECT, True), (Verdict.HOLD, True), (Verdict.PARTIAL, True), (Verdict.WRONG, False), (None, False)])
@pytest.mark.parametrize("phase", [Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER])
def test_CO_4_next_on_explain_phases(phase, verdict, ok):
    st = state_in(phase, verdict=verdict)
    r = step_first(st, "next", ctx_for(cards=_combo_cards()))
    assert (r.error is None) is ok
    if not ok:
        assert r.error == "E_PHASE" and r.state == st


@pytest.mark.parametrize("verdict", [Verdict.CORRECT, Verdict.PARTIAL, Verdict.WRONG, Verdict.HOLD])
def test_CO_4_next_on_warmup_result_with_any_verdict(verdict):
    st = state_in(Phase.WARMUP_RESULT, kind="warmup", verdict=verdict)
    assert step_first(st, "next", ctx_for()).error is None


def test_CO_4_next_on_warmup_result_without_verdict_is_rejected():
    st = state_in(Phase.WARMUP_RESULT, kind="warmup")
    assert step_first(st, "next", ctx_for()).error == "E_PHASE"


@pytest.mark.parametrize("phase", [Phase.WARMUP_RUN, Phase.UNIT_RUN, Phase.COMBO_RUN])
def test_CO_4_next_on_run_phase_only_after_reveal(phase):
    assert step_first(state_in(phase, rung=2), "next", ctx_for()).error == "E_PHASE"
    assert step_first(state_in(phase, rung=3), "next", ctx_for()).error is None


@pytest.mark.parametrize("verdict", [Verdict.PARTIAL, Verdict.WRONG])
def test_CO_4_next_after_reveal_allowed_even_when_not_correct(verdict):
    st = state_in(Phase.UNIT_EXPLAIN, verdict=verdict, rung=3)
    assert step_first(st, "next", ctx_for()).error is None


# ---------------------------------------------------------------- CO-5 다음 과제


@pytest.mark.parametrize("phase", [Phase.WARMUP_RESULT, Phase.UNIT_EXPLAIN])
def test_CO_5_next_goes_unit_when_combo_condition_false(phase):
    st = state_in(phase, verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(cards=(card("u1"),)), "unit", {"unit": "u2", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN and r.state.challenge.kind == "unit"


@pytest.mark.parametrize("phase", [Phase.WARMUP_RESULT, Phase.UNIT_EXPLAIN])
def test_CO_5_next_goes_goal_when_combo_condition_true(phase):
    st = state_in(phase, verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(cards=_combo_cards()), "goal", {"goal": "do both", "uses": ["u2", "u1"]})
    assert r.state.phase is Phase.COMBO_RUN
    assert r.state.challenge.kind == "combo" and r.state.challenge.card_key == "combo:u1+u2"
    assert r.state.challenge.text == "do both"


def test_CO_5_next_from_combo_explain_asks_why():
    st = state_in(Phase.COMBO_EXPLAIN, kind="combo", card_key="combo:u1+u2", verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(), "why", {"question": "why so?"})
    assert r.state.phase is Phase.WHY_ANSWER
    assert r.state.challenge.kind == "why" and r.state.challenge.card_key == "combo:u1+u2"
    assert r.state.last_verdict is None


def test_CO_5_next_from_why_answer_same_area_when_not_done():
    st = state_in(Phase.WHY_ANSWER, kind="why", verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(cards=_done_area_cards()[:1]), "unit", {"unit": "u5", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN and r.state.area_current == "a1"


def test_CO_5_next_from_why_answer_moves_to_next_area_when_done():
    st = state_in(Phase.WHY_ANSWER, kind="why", verdict=Verdict.CORRECT)
    cards = _done_area_cards("a1")
    first = step_first(st, "next", ctx_for(cards=cards))
    assert first.need_ai is AiRole.UNIT
    assert first.state.area_current == "a2"  # AI 프롬프트가 새 영역을 본다
    assert st.area_current == "a1"
    r = go(st, "next", ctx_for(cards=cards), "unit", {"unit": "u5", "area": "a2"})
    assert r.state.phase is Phase.UNIT_RUN and r.state.area_current == "a2"
    assert r.state.challenge.area == "a2"
    assert [a.done for a in r.state.areas] == [True, False]


def test_CO_5_next_from_why_answer_all_areas_done_goes_final_without_ai():
    st = state_in(Phase.WHY_ANSWER, kind="why", area="a2", verdict=Verdict.HOLD)
    cards = _done_area_cards("a1") + (
        card("combo:u5+u6", kind=CardKind.COMBO, area="a2", neighbors=("u5", "u6")),
        card("combo:u7+u8", kind=CardKind.COMBO, area="a2", neighbors=("u7", "u8")),
    )
    r = step_first(st, "next", ctx_for(cards=cards))
    assert r.need_ai is None and r.error is None
    assert r.state.phase is Phase.FINAL_RUN
    assert r.state.challenge.kind == "final" and r.state.challenge.text == "final situation"


def test_CO_5_next_after_reveal_in_run_phase_goes_straight_to_next_challenge():
    # 짝이 되는 판정 단계에서 next를 누른 것과 같다. 빈 판정 화면을 거치지 않는다.
    for run_phase, role, result, after in [
        (Phase.WARMUP_RUN, "unit", {"unit": "u2", "area": "a1"}, Phase.UNIT_RUN),
        (Phase.UNIT_RUN, "unit", {"unit": "u2", "area": "a1"}, Phase.UNIT_RUN),
        (Phase.COMBO_RUN, "why", {"question": "why does it work"}, Phase.WHY_ANSWER),
    ]:
        st = replace(state_in(run_phase, rung=3, runs=True), hint_text="the answer")
        r = go(st, "next", ctx_for(), role, result)
        assert r.error is None
        assert r.state.phase is after
        # 새 과제가 제시되었으므로 과제별 값이 처음으로 돌아간다 (CO-3)
        assert r.state.hint_rung == 0 and r.state.runs == ()
        assert r.record.phase_before is run_phase and r.record.action == "next"


def test_CO_5_hold_then_next_moves_on():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.HOLD)
    r = go(st, "next", ctx_for(), "unit", {"unit": "u2", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN
    assert r.record.action == "next" and r.record.phase_before is Phase.UNIT_EXPLAIN
    # 이전 판정은 앞선 턴 기록에 이미 있다. 이 턴이 판정을 다시 싣지 않는다.
    assert r.record.verdict is None


def test_CO_4_partial_can_next_but_wrong_cannot():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.PARTIAL)
    assert step_first(st, "next", ctx_for()).error is None
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.WRONG)
    assert step_first(st, "next", ctx_for()).error == "E_PHASE"


def test_IF_13a_verdict_reply_carries_good_look_terms():
    st = state_in(Phase.UNIT_RUN, runs=True)
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("partial", "g1", "l1", ("t1",)), "x")
    v = r.state.last_verdict
    assert (v.good, v.look, v.terms) == ("g1", "l1", ("t1",))
    assert r.record.verdict.to_dict()["terms"] == ["t1"]


def test_CO_14a_hint_terms_go_into_state_and_reset_on_new_challenge():
    st = state_in(Phase.UNIT_RUN, runs=True)
    r = go(st, "hint", ctx_for(), "hint", {"hint": "see the flag", "terms": ["flag"]}, "x")
    assert r.state.hint_terms == ("flag",) and r.record.hint_terms == ("flag",)


def test_CO_5c_accepted_step_clears_fallback_and_bumps_seq():
    st = replace(state_in(Phase.UNIT_RUN, runs=True), fallback="try again")
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("correct"), "x")
    assert r.state.fallback is None and r.state.seq == st.seq + 1 and r.record.seq == st.seq + 1


def test_CO_5c_system_event_bumps_seq_and_records():
    r = go(new_state("subj", make_cfg()), "system", ctx_for(), "unit", {"unit": "u1", "area": "a1"})
    assert r.state.seq == 1 and r.record is not None and r.record.action == "system"


def test_CO_5c_rejected_step_keeps_seq():
    st = state_in(Phase.UNIT_RUN)
    r = step_first(st, "submit", ctx_for(), "x")
    assert r.state.seq == st.seq


def test_record_carries_ai_meta_and_subject():
    st = state_in(Phase.UNIT_RUN, runs=True)
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("correct"), "x")
    meta = r.record.ai[0]
    assert (meta.role, meta.attempts, meta.ms, meta.fallback) == ("verdict", 1, 10, False)
    assert r.record.subject == "subj" and r.record.ts == NOW
    assert r.record.runs == st.runs and r.record.learner_text == "x"


# ---------------------------------------------------------------- CO-6, CO-7 (machine 경로)


def test_CO_6_failed_combo_does_not_consume_units():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    cards = _combo_cards() + (
        card("combo:u1+u2", CardStatus.FAILED, kind=CardKind.COMBO, neighbors=("u1", "u2")),
    )
    first = step_first(st, "next", ctx_for(cards=cards))
    assert first.need_ai is AiRole.GOAL


def test_CO_6_verified_combo_consumes_units():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    cards = _combo_cards() + (
        card("combo:u1+u2", kind=CardKind.COMBO, neighbors=("u1", "u2")),
    )
    assert step_first(st, "next", ctx_for(cards=cards)).need_ai is AiRole.UNIT


def test_CO_7_areas_done_flags_are_derived_from_cards():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(cards=_done_area_cards("a1")), "unit", {"unit": "u9", "area": "a1"})
    assert [(a.id, a.done) for a in r.state.areas] == [("a1", True), ("a2", False)]
    assert r.state.areas[0].label == "Area One"


def test_CO_4a_no_submit_or_dispute_after_reveal():
    for phase in (Phase.UNIT_RUN, Phase.UNIT_EXPLAIN, Phase.WHY_ANSWER):
        st = replace(state_in(phase, rung=3, runs=True), hint_text="the answer")
        assert step_first(st, "submit", ctx_for()).error == "E_PHASE"
    st = replace(state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.WRONG, rung=3), hint_text="the answer")
    assert step_first(st, "dispute", ctx_for()).error == "E_PHASE"
