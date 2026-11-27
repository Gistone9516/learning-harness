"""types 직렬화와 defaults (IF-3..IF-22, CO-0)."""
from __future__ import annotations

import json

import pytest

from lh.core.defaults import DEFAULTS, ConfigError, load_config
from lh.core.machine import new_state
from lh.core.types import (
    Card,
    CardKind,
    CardStatus,
    CheckResult,
    CycleState,
    Phase,
    TurnRecord,
    Verdict,
    card_filename,
    combo_key,
    unit_key,
)
from lh.tests.core.helpers import card, ctx_for, go, make_cfg, state_in, verdict_result

RAW = {"areas": [{"id": "x", "label": "X"}]}


def test_IF_4_to_IF_7_enum_values_exact():
    assert [p.value for p in Phase] == [
        "idle", "warmup_predict", "warmup_run", "warmup_result", "unit_run", "unit_explain",
        "combo_run", "combo_explain", "why_answer", "final_run", "track_done",
        "unit_predict", "sandbox",
    ]
    assert [v.value for v in Verdict] == ["correct", "partial", "wrong", "hold"]
    assert [s.value for s in CardStatus] == [
        "presented", "explained", "partial", "verified", "failed", "held",
    ]
    assert [k.value for k in CardKind] == ["unit", "combo"]


def test_IF_13_cycle_state_roundtrip_and_field_names():
    st = state_in(Phase.UNIT_EXPLAIN, make_cfg(), verdict=Verdict.WRONG, runs=True, rung=2)
    d = st.to_dict()
    assert list(d) == [
        "schema", "subject", "config_hash", "seq", "phase", "challenge", "prediction", "last_verdict",
        "arrival", "notice", "hint_rung", "hint_text", "hint_terms", "disputed", "runs", "areas", "area_current", "busy",
        "fallback", "vm", "mode", "topic", "dirs_seen",
    ]
    assert CycleState.from_dict(json.loads(json.dumps(d))) == st


def test_IF_13_busy_is_always_false_when_read():
    d = new_state("s", make_cfg()).to_dict()
    d["busy"] = True
    assert CycleState.from_dict(d).busy is False


def test_IF_10_hint_rung_out_of_range_rejected():
    d = new_state("s", make_cfg()).to_dict()
    d["hint_rung"] = 4
    with pytest.raises(ValueError):
        CycleState.from_dict(d)


def test_IF_15_turn_record_roundtrip():
    st = state_in(Phase.UNIT_RUN, runs=True)
    r = go(st, "submit", ctx_for(), "verdict", verdict_result("correct"), "x").record
    d = r.to_dict()
    assert list(d)[:5] == ["schema", "seq", "ts", "subject", "phase_before"]
    assert TurnRecord.from_dict(json.loads(json.dumps(d))) == r


def test_IF_15_check_roundtrip():
    assert CheckResult.from_dict(CheckResult(False, "why").to_dict()) == CheckResult(False, "why")


def test_IF_16_card_roundtrip():
    c = card("k", neighbors=("a", "b"))
    assert Card.from_dict(json.loads(json.dumps(c.to_dict()))) == c
    assert list(c.to_dict()) == [
        "key", "kind", "area", "status", "first_seen", "last_seen", "last_verified",
        "fails", "neighbors", "gist", "missing", "form", "variant", "classes",
    ]


def test_IF_17_keys_and_filename():
    assert unit_key("  a   b \t c ") == "a b c"
    assert combo_key(["z", "a b"]) == "combo:a b+z"
    name = card_filename("k")
    assert name.endswith(".md") and len(name) == 12 + 3
    assert name[:-3] == "13fbd79c3d39"  # sha1("k")[:12]


def test_defaults_match_IF_18_to_IF_22():
    cfg = load_config(RAW)
    assert (cfg.units_per_combo, cfg.combos_per_area, cfg.warmup_gap_hours, cfg.review_age_days) == (
        2, 2, 6, 7)
    assert (cfg.ai.model_turn, cfg.ai.model_background) == ("sonnet", "sonnet")
    assert (cfg.ai.effort_turn, cfg.ai.effort_background) == ("low", "low")
    assert (cfg.ai.max_attempts, cfg.ai.timeout_s) == (3, 60)
    assert tuple(vars(cfg.limits).values()) == (
        120, 60, 60, 24, 3, 80, 160, 160, 120, 160, 300, 120, 1500, 120, 20, 400, 4, 5)
    assert tuple(vars(cfg.runs).values()) == (3, 40, 20, 6000, 500, 200000)
    assert (cfg.language, cfg.timezone) == ("ko", "Asia/Seoul")
    assert (cfg.memory_floor, cfg.memory_band) == (0.70, 0.08)


def test_defaults_merge_overrides_per_key():
    cfg = load_config({**RAW, "ai": {"max_attempts": 5}, "limits": {"unit_chars": 50}})
    assert cfg.ai.max_attempts == 5 and cfg.ai.timeout_s == 60
    assert cfg.limits.unit_chars == 50 and cfg.limits.good_chars == 60


def test_IF_13a_old_note_record_still_loads():
    from lh.core.types import VerdictReply

    v = VerdictReply.from_dict({"verdict": "partial", "note": "old line"})
    assert (v.good, v.look, v.terms) == ("old line", None, ())
    new = VerdictReply.from_dict({"verdict": "wrong", "good": "g", "look": "l", "terms": ["t"]})
    assert VerdictReply.from_dict(new.to_dict()) == new


def test_CO_0_empty_areas_raise():
    with pytest.raises(ConfigError):
        load_config({"areas": []})
    with pytest.raises(ConfigError):
        load_config({})


def test_CO_0_duplicate_area_ids_raise():
    with pytest.raises(ConfigError, match="duplicate"):
        load_config({"areas": [{"id": "a", "label": "A"}, {"id": "a", "label": "B"}]})


@pytest.mark.parametrize(
    "bad",
    [
        {"units_per_combo": 0},
        {"ai": {"max_attempts": "3"}},
        {"limits": {"unit_chars": -1}},
        {"unit_rule": {"pattern": "("}},
        {"unit_rule": {"deny_tokens": "rm"}},
        {"prompts": {"unit": 3}},
        {"areas": [{"id": "a"}]},
    ],
)
def test_CO_0_bad_values_raise(bad):
    with pytest.raises(ConfigError):
        load_config({**RAW, **bad})


def test_config_hash_is_stable_and_sensitive():
    a = load_config(RAW)
    b = load_config(dict(reversed(list(RAW.items()))))
    assert a.config_hash == b.config_hash and len(a.config_hash) == 16
    assert load_config({**RAW, "persona": "p"}).config_hash != a.config_hash
    # 기본값을 명시한 것과 생략한 것은 같다
    assert load_config({**RAW, "units_per_combo": 2}).config_hash == a.config_hash


def test_config_load_does_not_mutate_input_or_defaults():
    raw = {"areas": [{"id": "x", "label": "X"}], "ai": {"timeout_s": 9}}
    snap = json.dumps(raw, sort_keys=True)
    cfg = load_config(raw)
    assert json.dumps(raw, sort_keys=True) == snap
    assert DEFAULTS["ai"]["timeout_s"] == 60 and cfg.ai.timeout_s == 9


def test_IF_12_challenge_uses():
    from lh.core.types import Challenge

    c = Challenge("combo", "goal", "combo:a+b", "a1", ("a", "b"))
    assert c.to_dict()["uses"] == ["a", "b"]
    assert Challenge.from_dict(c.to_dict()) == c
    assert Challenge.from_dict({"kind": "unit", "text": "t", "card_key": "t", "area": "a1"}).uses == ()
    # 조합과 why 과제가 uses를 싣는다
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT)
    cards = (card("u1"), card("u2"))
    r = go(st, "next", ctx_for(cards=cards), "goal", {"goal": "g", "uses": ["u2", "u1"]})
    assert r.state.challenge.uses == ("u2", "u1")
    assert r.record.challenge.uses == ("u2", "u1")
    st2 = state_in(Phase.COMBO_EXPLAIN, kind="combo", card_key="combo:u1+u2", verdict=Verdict.CORRECT)
    import dataclasses
    st2 = dataclasses.replace(st2, challenge=dataclasses.replace(st2.challenge, uses=("u1", "u2")))
    r2 = go(st2, "next", ctx_for(), "why", {"question": "q"})
    assert r2.state.challenge.uses == ("u1", "u2")
    u = go(st, "next", ctx_for(), "unit", {"unit": "u3", "area": "a1"})
    assert u.state.challenge.uses == ()
