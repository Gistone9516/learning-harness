"""도착지 설명과 입력의 맥락 (IF-13c, CO-4b, CO-4c, CO-4d, CO-14d, CO-14e, 고정 규칙 2, 3, 17, 18)."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from lh.core.machine import NOTICE_GIVEUP, arrive_due, step
from lh.core.prompt import VARIABLE_MARK, PromptCtx, build, build_prefix
from lh.core.types import (
    Arrival,
    ArrivalSection,
    AiRole,
    CycleState,
    Event,
    Phase,
    TurnRecord,
    Verdict,
)
from lh.core.validate import Ok, Reject, ValidateCtx, parse
from lh.tests.core.helpers import (
    SOME_ARRIVAL,
    ai_event,
    ctx_for,
    go,
    make_cfg,
    run,
    state_in,
    step_first,
    verdict_result,
)

ARRIVE_RESULT = {
    "summary": "one line",
    "sections": [{"title": "what", "body": "first line\nsecond line"}],
    "terms": ["first"],
}


# ---------------------------------------------------------------- IF-13c


def test_IF_13c_arrival_roundtrip_in_state_and_record():
    arr = Arrival("sum", (ArrivalSection("t1", "b1"), ArrivalSection("t2", "b2")), ("sum",))
    st = replace(state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT), arrival=arr)
    d = json.loads(json.dumps(st.to_dict()))
    assert d["arrival"] == {
        "summary": "sum",
        "sections": [{"title": "t1", "body": "b1"}, {"title": "t2", "body": "b2"}],
        "terms": ["sum"],
        "usage": None,
        "files": [],
    }
    assert CycleState.from_dict(d) == st
    # 옛 상태 파일에는 arrival이 없다
    del d["arrival"]
    assert CycleState.from_dict(d).arrival is None


def test_IF_13c_turn_record_carries_arrival():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, arrival=None)
    r = go(st, "arrive", ctx_for(), "arrive", ARRIVE_RESULT)
    rec = r.record
    assert rec.arrival == r.state.arrival and rec.arrival.summary == "one line"
    assert TurnRecord.from_dict(json.loads(json.dumps(rec.to_dict()))) == rec


def test_IF_20_new_arrival_limits_defaults():
    lim = make_cfg().limits
    assert (lim.summary_chars, lim.section_title_chars, lim.section_body_chars) == (120, 20, 400)
    assert (lim.sections_max, lim.arrival_terms_max) == (4, 5)


# ---------------------------------------------------------------- CO-3


def test_CO_3_new_challenge_clears_arrival():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    assert st.arrival is not None
    r = go(st, "next", ctx_for(), "unit", {"unit": "u9", "area": "a1"})
    assert r.state.arrival is None


# ---------------------------------------------------------------- CO-4b


@pytest.mark.parametrize(
    "kwargs,phase",
    [
        (dict(kind="unit", verdict=Verdict.CORRECT), Phase.UNIT_EXPLAIN),
        (dict(kind="unit", rung=3, runs=True), Phase.UNIT_RUN),
        (dict(kind="unit", verdict=Verdict.WRONG, rung=3), Phase.UNIT_EXPLAIN),
        (dict(kind="why", verdict=Verdict.CORRECT, card_key="combo:u1+u2"), Phase.WHY_ANSWER),
    ],
)
def test_CO_4b_arrive_event_runs_arrive_role_and_keeps_phase(kwargs, phase):
    st = state_in(phase, arrival=None, **kwargs)
    assert arrive_due(st)
    r = go(st, "arrive", ctx_for(), "arrive", ARRIVE_RESULT)
    assert r.error is None
    assert r.state.phase is phase and r.state.arrival.summary == "one line"
    assert r.state.arrival.sections == (ArrivalSection("what", "first line\nsecond line"),)
    assert r.state.seq == st.seq + 1 and r.record.action == "arrive"
    assert r.record.verdict is None and r.record.phase_before is r.record.phase_after is phase


@pytest.mark.parametrize(
    "phase,kwargs",
    [
        (Phase.WARMUP_RESULT, dict(kind="warmup", verdict=Verdict.CORRECT)),
        (Phase.COMBO_EXPLAIN, dict(kind="combo", card_key="combo:u1+u2", verdict=Verdict.CORRECT)),
        (Phase.COMBO_RUN, dict(kind="combo", card_key="combo:u1+u2", rung=3, runs=True)),
        (Phase.FINAL_RUN, dict(kind="final", card_key=None, rung=3)),
    ],
)
def test_CO_4b_warmup_combo_final_are_not_eligible(phase, kwargs):
    st = state_in(phase, arrival=None, **kwargs)
    assert not arrive_due(st)
    assert step_first(st, "arrive", ctx_for()).error == "E_PHASE"


def test_CO_4b_arrive_needs_correct_or_reveal_and_no_arrival_yet():
    partial = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.PARTIAL, arrival=None)
    assert step_first(partial, "arrive", ctx_for()).error == "E_PHASE"
    done = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    assert done.arrival is not None
    assert step_first(done, "arrive", ctx_for()).error == "E_PHASE"


def test_CO_4b_next_without_arrival_runs_arrive_instead_of_moving():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.PARTIAL, arrival=None)
    first = step_first(st, "next", ctx_for())
    assert first.need_ai is AiRole.ARRIVE and first.error is None
    r = go(st, "next", ctx_for(), "arrive", ARRIVE_RESULT)
    assert r.state.phase is Phase.UNIT_EXPLAIN and r.state.challenge == st.challenge
    assert r.state.arrival is not None and r.state.last_verdict == st.last_verdict
    # next가 일으킨 설명도 턴 기록에는 arrive로 남는다. next로 남으면 새 과제 제시로 읽힌다.
    assert r.record.action == "arrive" and r.state.seq == st.seq + 1


def test_CO_4b_next_with_arrival_moves_per_co5():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.PARTIAL, arrival=SOME_ARRIVAL)
    r = go(st, "next", ctx_for(), "unit", {"unit": "u9", "area": "a1"})
    assert r.state.phase is Phase.UNIT_RUN and r.state.challenge.text == "u9"


def test_CO_4b_next_after_reveal_in_run_phase_without_arrival_arrives_first():
    st = state_in(Phase.UNIT_RUN, rung=3, runs=True, arrival=None)
    assert step_first(st, "next", ctx_for()).need_ai is AiRole.ARRIVE


def test_CO_4b_next_still_blocked_when_wrong_even_without_arrival():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.WRONG, arrival=None)
    assert step_first(st, "next", ctx_for()).error == "E_PHASE"


def test_CO_4b_next_on_non_eligible_challenge_moves_without_arrive():
    st = state_in(Phase.COMBO_EXPLAIN, kind="combo", card_key="combo:u1+u2", verdict=Verdict.CORRECT, arrival=None)
    assert step_first(st, "next", ctx_for()).need_ai is AiRole.WHY


# ---------------------------------------------------------------- CO-4d


@pytest.mark.parametrize("rung", [0, 1, 2])
@pytest.mark.parametrize("phase", [Phase.UNIT_RUN, Phase.UNIT_EXPLAIN])
def test_CO_4d_giveup_reveals_without_confirm_at_any_rung(phase, rung):
    st = state_in(phase, rung=rung, runs=True, verdict=Verdict.WRONG if phase is Phase.UNIT_EXPLAIN else None)
    first = step_first(st, "giveup", ctx_for())
    assert first.need_ai is AiRole.REVEAL
    r = go(st, "giveup", ctx_for(), "reveal", {"answer": "the answer"}, "I give up")
    assert r.state.hint_rung == 3 and r.state.hint_text == "the answer"
    assert r.record.action == "giveup" and r.record.learner_text == "I give up"


def test_CO_4d_giveup_not_allowed_after_reveal_or_in_other_phases():
    assert step_first(state_in(Phase.UNIT_RUN, rung=3, runs=True), "giveup", ctx_for()).error == "E_PHASE"
    assert step_first(state_in(Phase.IDLE), "giveup", ctx_for()).error == "E_PHASE"
    assert step_first(state_in(Phase.FINAL_RUN, kind="final", card_key=None), "giveup", ctx_for()).error == "E_PHASE"


def test_CO_4d_after_giveup_submit_is_blocked_like_reveal():
    st = state_in(Phase.UNIT_EXPLAIN, rung=3, verdict=Verdict.WRONG)
    assert step_first(st, "submit", ctx_for(), "x").error == "E_PHASE"


# ---------------------------------------------------------------- CO-4c


def test_CO_4c_hint_notice_at_last_rung_sets_notice_and_keeps_rung():
    st = state_in(Phase.UNIT_EXPLAIN, rung=2, verdict=Verdict.PARTIAL)
    r = step(st, Event(action="hint_notice", text="힌트 주세요"), ctx_for())
    assert r.error is None and r.need_ai is None
    assert r.state.notice == NOTICE_GIVEUP and r.state.hint_rung == 2
    assert r.state.last_verdict == st.last_verdict and r.state.seq == st.seq + 1
    assert r.record.action == "hint" and r.record.learner_text == "힌트 주세요"


def test_CO_4c_hint_notice_only_at_last_rung():
    st = state_in(Phase.UNIT_EXPLAIN, rung=1, verdict=Verdict.PARTIAL)
    assert step(st, Event(action="hint_notice"), ctx_for()).error == "E_PHASE"


# ---------------------------------------------------------------- CO-14d


def _v(**kw):
    base = dict(intent="explain", verdict="wrong", good="g", look="l", terms=[])
    base.update(kw)
    return json.dumps(base)


def _ctx():
    return ValidateCtx(cfg=make_cfg(), area_current="a1")


@pytest.mark.parametrize("intent", ["explain", "hint", "giveup"])
def test_CO_14d_intent_values_are_accepted(intent):
    assert isinstance(parse(AiRole.VERDICT, _v(intent=intent), _ctx()), Ok)


def test_CO_14d_intent_missing_or_unknown_is_rejected():
    r = parse(AiRole.VERDICT, _v(intent="question"), _ctx())
    assert isinstance(r, Reject) and r.reason == "bad_intent:question"
    raw = json.dumps(dict(verdict="wrong", good="g", look="l", terms=[]))
    assert parse(AiRole.VERDICT, raw, _ctx()) == Reject("missing_key:intent")


# ---------------------------------------------------------------- CO-14e


def _a(**kw):
    base = json.loads(json.dumps(ARRIVE_RESULT))
    base.update(kw)
    return json.dumps(base)


def _bad(raw):
    r = parse(AiRole.ARRIVE, raw, _ctx())
    assert isinstance(r, Reject), r
    return r.reason


def test_CO_14e_valid_arrival_allows_newline_in_body_and_backticks():
    r = parse(AiRole.ARRIVE, _a(sections=[{"title": "t", "body": "run `ls`\nthen look"}], terms=[]), _ctx())
    assert isinstance(r, Ok)
    assert isinstance(parse(AiRole.ARRIVE, _a(), _ctx()), Ok)


def test_CO_14e_summary_rules():
    assert _bad(_a(summary="")) == "empty:summary"
    assert _bad(_a(summary="s" * 121)).startswith("too_long:summary")
    assert _bad(_a(summary="a\nb", terms=[])) == "newline_in:summary"


def test_CO_14e_sections_count_title_and_body_limits():
    ok = {"title": "t", "body": "b"}
    assert _bad(_a(sections=[], terms=[])).startswith("sections_count")
    assert _bad(_a(sections=[ok] * 5, terms=[])).startswith("sections_count")
    assert isinstance(parse(AiRole.ARRIVE, _a(sections=[ok] * 4, terms=[]), _ctx()), Ok)
    assert _bad(_a(sections=[{"title": "t" * 21, "body": "b"}], terms=[])).startswith("too_long:section_title")
    assert _bad(_a(sections=[{"title": "a\nb", "body": "b"}], terms=[])) == "bad:section_title"
    assert _bad(_a(sections=[{"title": "t", "body": "  "}], terms=[])) == "empty:section_body"
    assert _bad(_a(sections=[{"title": "t", "body": "b" * 401}], terms=[])).startswith("too_long:section_body")
    assert _bad(_a(sections=[{"title": "t"}], terms=[])) == "wrong_type:sections"
    assert _bad(_a(sections="text", terms=[])) == "wrong_type:sections"


def test_CO_14e_terms_count_and_verbatim_in_summary_or_body():
    assert isinstance(parse(AiRole.ARRIVE, _a(terms=["one", "second"]), _ctx()), Ok)  # summary와 body에서 찾는다
    assert _bad(_a(terms=["absent"])) == "term_not_in_text:absent"
    many = ["one", "line", "first", "second", "what", "t6"]
    assert _bad(_a(summary="one line what t6", terms=many)).startswith("too_many_terms")


def test_CO_14e_unknown_key_is_rejected():
    assert _bad(_a(extra="x")) == "extra_key:extra"


# ---------------------------------------------------------------- 고정 규칙 2, 3, 17, 18, 계약


def test_rules_2_and_3_allow_arrive_role_to_explain_and_state_the_answer():
    p = build_prefix(make_cfg())
    r2 = next(x for x in p.splitlines() if x.startswith("2. "))
    r3 = next(x for x in p.splitlines() if x.startswith("3. "))
    assert '"arrive"' in r2 and "explain fully" in r2
    assert 'unless the role is "reveal" or "arrive"' in r3 and "may state the answer" in r3


def test_rule_17_intent_classification_default_is_explain():
    p = build_prefix(make_cfg())
    r = next(x for x in p.splitlines() if x.startswith("17. "))
    assert '"intent"' in r and "unless it is clearly only a request for help" in r
    assert '"hint"' in r and '"giveup"' in r and "mixes" in r and "unclear" in r and '"explain"' in r


def test_rule_18_arrive_persona_and_sections():
    p = build_prefix(make_cfg())
    r = next(x for x in p.splitlines() if x.startswith("18. "))
    for part in ("guide", "beginner", "what it does", "line by line", "analogy", "where it is used", '"why"'):
        assert part in r
    # 소제목은 과목과 턴마다 같아야 한다(2026-11-27, 패널 문구 일관성)
    for title in ("무엇을 하나요", "이번 출력 읽기", "비유로 보면", "어디에 쓰나요"):
        assert f'"{title}"' in r


def test_rule_21_korean_register_is_haeyo():
    p = build_prefix(make_cfg())
    r = next(x for x in p.splitlines() if x.startswith("21. "))
    assert "해요체" in r and "합니다체" in r and "음슴체" in r and "보여 줘요" in r


def test_arrive_contract_line_and_verdict_intent_in_prefix():
    p = build_prefix(make_cfg())
    assert '{"summary": str, "sections": {"title": str, "body": str}[], "terms": str[]}' in p
    assert '"intent": "explain"|"hint"|"giveup"' in p
    assert "- arrive: " in p and "(max 120)" in p
    assert "arrive sections: 1 to 4 items, title max 20, body max 400" in p


def test_prefix_stays_byte_identical_across_roles_with_arrive():
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, runs=True, arrival=None)
    ctx = PromptCtx(cfg=make_cfg(), allowed_keys=("u1",))
    a = build(AiRole.ARRIVE, st, ctx).partition(VARIABLE_MARK)[0]
    b = build(AiRole.VERDICT, st, ctx).partition(VARIABLE_MARK)[0]
    assert a.encode("utf-8") == b.encode("utf-8")
    assert a == build_prefix(make_cfg()).partition(VARIABLE_MARK)[0]


def test_arrive_prompt_carries_runs_learner_texts_verdicts_and_reference():
    st = replace(state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, arrival=None), runs=(run(),))
    ctx = PromptCtx(
        cfg=make_cfg(),
        learner_texts=("first try", "second try"),
        reference="REF TEXT",
        verdict_history=(),
    )
    out = build(AiRole.ARRIVE, st, ctx).partition(VARIABLE_MARK)[2]
    assert "Role arrive" in out
    assert "<learner>first try</learner>" in out and "<learner>second try</learner>" in out
    assert out.index("first try") < out.index("second try")
    assert "$ cmd" in out and "<reference>\nREF TEXT\n</reference>" in out


def test_arrive_prompt_uses_challenge_runs_when_state_runs_are_empty():
    st = state_in(Phase.WHY_ANSWER, kind="why", verdict=Verdict.CORRECT, arrival=None)
    ctx = PromptCtx(cfg=make_cfg(), arrive_runs=(run(),))
    assert "<run>" in build(AiRole.ARRIVE, st, ctx)


def test_arrive_verdict_history_appears_in_state_summary():
    from lh.core.types import VerdictReply

    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, arrival=None)
    ctx = PromptCtx(cfg=make_cfg(), verdict_history=(VerdictReply(Verdict.PARTIAL, "gg", "ll"),))
    assert "partial: gg / look: ll" in build(AiRole.ARRIVE, st, ctx)


def test_verdict_result_helper_has_intent():
    assert verdict_result("correct")["intent"] == "explain"
    assert ai_event("submit", "verdict", verdict_result("wrong")).ai["role"] == "verdict"
