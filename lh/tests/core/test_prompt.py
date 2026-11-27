"""prompt.build 테스트 (CO-17, CO-18)."""
from __future__ import annotations

import pytest

from lh.core.prompt import VARIABLE_MARK, PromptCtx, build, build_prefix
from lh.core.types import AiRole, Phase, Verdict, VerdictReply
from lh.tests.core.helpers import make_cfg, state_in


def _ctx(**kw):
    return PromptCtx(cfg=make_cfg(), allowed_keys=("u1", "u2"), review_pick="u1", **kw)


def test_CO_17_prefix_is_byte_identical_across_roles_and_states():
    st1 = state_in(Phase.UNIT_RUN, runs=True)
    st2 = state_in(Phase.WHY_ANSWER, kind="why", area="a2", verdict=Verdict.WRONG, rung=2)
    a = build(AiRole.VERDICT, st1, _ctx(learner_text="because"))
    b = build(AiRole.HINT, st2, _ctx(card_results="card A", retry_reason="too long"))
    pa = a.partition(VARIABLE_MARK)[0]
    pb = b.partition(VARIABLE_MARK)[0]
    assert pa.encode("utf-8") == pb.encode("utf-8")
    assert pa + VARIABLE_MARK == build_prefix(make_cfg())


def test_CO_17_prefix_changes_when_config_changes():
    assert build_prefix(make_cfg()) != build_prefix(make_cfg(persona="other"))


def test_CO_17_prefix_has_rules_contract_persona_wording_areas_final_task():
    p = build_prefix(make_cfg())
    assert "Output exactly one JSON object" in p
    assert '{"goal": str, "uses": str[]}' in p and "(max 160)" in p
    assert "Persona: tutor" in p and "Role wording unit: unit wording" in p
    assert "- a1: Area One" in p and "Final task: final situation" in p
    assert p.index("Output exactly") < p.index("Output contract") < p.index("Persona:")
    assert p.index("Persona:") < p.index("Areas, in order") < p.index(VARIABLE_MARK)
    assert "try again" not in p  # fallback은 학습자에게 가는 문구라 프롬프트에 없다


def test_CO_17_variable_section_order():
    st = state_in(Phase.UNIT_EXPLAIN, runs=True, verdict=Verdict.WRONG, prediction="p")
    ctx = _ctx(
        card_results="CARDS",
        learner_text="L",
        reference="REF",
        retry_reason="REASON",
        verdict_history=(VerdictReply(Verdict.WRONG, "nope", "again"),),
    )
    out = build(AiRole.VERDICT, st, ctx)
    tail = out.partition(VARIABLE_MARK)[2]
    order = [
        tail.index("CARDS"),
        tail.index("Phase: unit_explain"),
        tail.index("wrong: nope / look: again"),
        tail.index("Allowed keys: u1 | u2"),
        tail.index("Review pick: u1"),
        tail.index("Role verdict"),
        tail.index("<learner>L</learner>"),
        tail.index("<run>"),
        tail.index("<reference>"),
        tail.index("<prediction>p</prediction>"),
        tail.index("Previous answer rejected: REASON"),
    ]
    assert order == sorted(order)
    assert out.rstrip().endswith("REASON")


def test_CO_17_no_retry_line_without_reason():
    out = build(AiRole.HINT, state_in(Phase.UNIT_RUN), _ctx())
    assert "Previous answer rejected" not in out


@pytest.mark.parametrize("phase", [Phase.UNIT_EXPLAIN, Phase.WARMUP_RESULT])
def test_CO_18_verdict_instruction_mentions_hold_rule(phase):
    tail = build(AiRole.VERDICT, state_in(phase), _ctx(learner_text="x")).partition(VARIABLE_MARK)[2]
    assert 'answer "hold"' in tail
    assert "neither the reference material nor the run output" in tail


def test_CO_18_warmup_verdict_compares_prediction_with_run():
    st = state_in(Phase.WARMUP_RUN, kind="warmup", runs=True, prediction="guess")
    tail = build(AiRole.VERDICT, st, _ctx()).partition(VARIABLE_MARK)[2]
    assert "Compare the learner's <prediction> with" in tail and "<run>" in tail
    plain_state = state_in(Phase.UNIT_EXPLAIN, runs=True)
    plain = build(AiRole.VERDICT, plain_state, _ctx()).partition(VARIABLE_MARK)[2]
    assert "Compare the learner's <prediction>" not in plain


def test_CO_18_dispute_instruction_and_tag():
    out = build(AiRole.VERDICT, state_in(Phase.UNIT_EXPLAIN), _ctx(dispute_text="D"))
    tail = out.partition(VARIABLE_MARK)[2]
    assert "<dispute>D</dispute>" in tail and 'answer "hold"' in tail


def test_CO_17_build_is_deterministic():
    st = state_in(Phase.UNIT_RUN, runs=True)
    assert build(AiRole.HINT, st, _ctx()) == build(AiRole.HINT, st, _ctx())


def test_IF_14_contract_lists_good_look_terms_and_term_role():
    prefix = build_prefix(make_cfg())
    assert '"good": str, "look": str|null, "terms": str[]' in prefix
    assert '"hint": str, "terms": str[]' in prefix
    assert '- term: {"meaning": str} (max 80)' in prefix
    assert '"note"' not in prefix


def test_CO_18b_rubric_rule_13_in_fixed_rules():
    prefix = build_prefix(make_cfg())
    assert "13. Judging rubric" in prefix
    assert "plain own words" in prefix and "contradicts the run output" in prefix


def test_CO_18c_good_first_and_look_as_suggestion_rule_14():
    prefix = build_prefix(make_cfg())
    assert "14. Put the good part first" in prefix and "not a command" in prefix


def test_CO_18a_look_rule_12_points_to_where():
    prefix = build_prefix(make_cfg())
    assert "12. A verdict has three fields" in prefix and "never states the missing fact" in prefix


def test_CO_17_term_rule_15_and_tags():
    prefix = build_prefix(make_cfg())
    assert "15. Role term" in prefix and "<term>, <context>" in prefix


def test_CO_17_item7_glossary_recent_in_state_summary():
    st = state_in(Phase.UNIT_RUN)
    out = build(AiRole.UNIT, st, _ctx(glossary_recent=("flag", "kernel")))
    assert "Terms the learner asked about: flag, kernel" in out.partition(VARIABLE_MARK)[2]
    out2 = build(AiRole.UNIT, st, _ctx(glossary_recent=tuple(f"t{i}" for i in range(30))))
    line = [x for x in out2.splitlines() if x.startswith("Terms the learner asked about")][0]
    assert len(line.split(", ")) == 20
    assert "Terms the learner asked about: none" in build(AiRole.UNIT, st, _ctx())


def test_ME_26_known_meanings_go_to_writing_roles_only():
    st = state_in(Phase.UNIT_EXPLAIN)
    ctx = _ctx(glossary_meanings=(("인터페이스", "네트워크로 나가는 문"),))
    for role in (AiRole.VERDICT, AiRole.ARRIVE, AiRole.HINT):
        assert "인터페이스 = 네트워크로 나가는 문" in build(role, st, ctx)
    assert "reuse the same words and analogy" not in build(AiRole.UNIT, state_in(Phase.UNIT_RUN), ctx)
    assert "reuse the same words and analogy" not in build(AiRole.VERDICT, st, _ctx())


def test_CO_17_item8_term_and_context_tags():
    st = state_in(Phase.UNIT_RUN)
    out = build(AiRole.TERM, st, _ctx(term_text="kernel", term_context="Linux 6.1 kernel"))
    tail = out.partition(VARIABLE_MARK)[2]
    assert tail.index("Role term") < tail.index("<term>kernel</term>") < tail.index("<context>Linux 6.1 kernel</context>")
