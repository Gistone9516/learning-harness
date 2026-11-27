"""과목 확장 테스트 (core.md 7a의 CO-23..CO-29와 8절 과목 확장 기준, SoT IF-27..IF-37)."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from lh.core.defaults import ConfigError, load_config, meta_limit, parse_catalog
from lh.core.machine import (
    active_topic,
    new_sandbox_state,
    new_state,
    sandbox_target,
    step,
)
from lh.core.prompt import VARIABLE_MARK, PromptCtx, build, build_prefix
from lh.core.select import catalog_picks
from lh.core.types import (
    AiRole,
    CardStatus,
    Event,
    FileNote,
    Mode,
    Phase,
    RunRecord,
    Topic,
    Verdict,
    form_unit_key,
)
from lh.core.validate import Ok, Reject, ValidateCtx, parse
from lh.tests.core.helpers import (
    NOW,
    card,
    ctx_for,
    go,
    make_cfg,
    run,
    state_in,
    step_first,
    verdict_result,
)

CATALOG = [
    {"unit": "SELECT 1", "form": "sql", "area": "a1", "stars": 3, "usage": "daily use", "files": [], "predict": True},
    {"unit": "/etc/hosts", "form": "path", "area": "a1", "stars": 2, "usage": "name lookup",
     "files": [{"path": "/etc/hosts", "about": "static names"}], "predict": False},
    {"unit": "show it", "form": "cmd", "area": "a2", "stars": 1, "usage": "rare"},
]


def cfg_ext(catalog=True, **over):
    cfg = make_cfg(unit_rules={"path": {}, "sql": {}, "script": {}}, **over)
    return replace(cfg, catalog=parse_catalog(CATALOG, cfg)) if catalog else cfg


AI_META = {"stars": 2, "usage": "ai said so", "files": [{"path": "/x", "about": "a file"}], "predict": False}


def vctx(cfg=None, **kw):
    base = dict(cfg=cfg or cfg_ext(), area_current="a1", verified_keys=frozenset({"vk", "sql:SELECT 1"}))
    base.update(kw)
    return ValidateCtx(**base)


def unit_json(**kw):
    d = {"unit": "SELECT 2", "area": "a1", "form": "sql", "variant": "normal", "meta": AI_META}
    d.update(kw)
    return json.dumps({k: v for k, v in d.items() if v is not None})


def rejected(raw, c=None):
    r = parse(AiRole.UNIT, raw, c or vctx())
    assert isinstance(r, Reject), r
    return r.reason


# ------------------------------------------------------------------ defaults (IF-27, CO-24, IF-37, IF-31)


def test_IF_27_path_default_empty_and_pattern():
    assert make_cfg().path == ""
    assert make_cfg(path="my-sql-2").path == "my-sql-2"
    for bad in ("Upper", "a_b", "x" * 25, "한글", "a b"):
        with pytest.raises(ConfigError):
            make_cfg(path=bad)


def test_CO_24_without_cmd_entry_unit_rule_is_used():
    cfg = make_cfg()
    assert cfg.unit_rules == {} and cfg.rule_for("cmd") is cfg.unit_rule
    assert cfg.rule_for("sql") is None


def test_CO_24_cmd_entry_inherits_unit_rule_fields():
    cfg = make_cfg(unit_rule={"pattern": "^x$", "deny_tokens": ["rm"], "exists_check": True},
                   unit_rules={"cmd": {"pattern": "^y$"}})
    r = cfg.rule_for("cmd")
    assert r.pattern == "^y$" and r.deny_tokens == ("rm",) and r.exists_check is True


def test_CO_24_form_defaults():
    cfg = cfg_ext(catalog=False)
    sql, path = cfg.rule_for("sql"), cfg.rule_for("path")
    assert sql.deny_tokens == ("DROP", "TRUNCATE", "GRANT") and sql.exists_check is False
    assert path.pattern == "^/[ -~]*$" and path.exists_check is True
    assert cfg.rule_for("script").exists_check is True


def test_CO_24_unit_rules_override_and_reject_bad_input():
    cfg = make_cfg(unit_rules={"sql": {"deny_tokens": ["DELETE"]}})
    assert cfg.rule_for("sql").deny_tokens == ("DELETE",)
    with pytest.raises(ConfigError):
        make_cfg(unit_rules={"perl": {}})
    with pytest.raises(ConfigError):
        make_cfg(unit_rules={"sql": {"pattern": "("}})
    with pytest.raises(ConfigError):
        make_cfg(unit_rules=["sql"])


def test_IF_37_dir_map():
    cfg = make_cfg(dir_map=[{"path": "/etc", "label": "settings"}, {"path": "/var", "label": "data"}])
    assert [d.path for d in cfg.dir_map] == ["/etc", "/var"] and make_cfg().dir_map == ()
    with pytest.raises(ConfigError):
        make_cfg(dir_map=[{"path": "/etc", "label": "a"}, {"path": "/etc", "label": "b"}])
    with pytest.raises(ConfigError):
        make_cfg(dir_map=[{"path": "/etc"}])


def test_IF_30_limits_default_and_override():
    assert meta_limit(make_cfg(), "usage_chars") == 160 and meta_limit(make_cfg(), "about_chars") == 80
    assert meta_limit(make_cfg(limits={"usage_chars": 50}), "usage_chars") == 50
    with pytest.raises(ConfigError):
        make_cfg(limits={"about_chars": 0})


def test_extension_defaults_leave_linux_hash_alone():
    """확장 항목은 DEFAULTS 밖에 둔다. 쓰지 않는 과목은 병합 원본에도 해시에도 흔적이 없다."""
    cfg = make_cfg()
    assert "path" not in cfg.raw and "unit_rules" not in cfg.raw and "usage_chars" not in cfg.raw["limits"]


def test_IF_31_catalog_not_in_config_hash():
    base = cfg_ext(catalog=False)
    with_cat = replace(base, catalog=parse_catalog(CATALOG, base))
    assert with_cat.config_hash == base.config_hash and with_cat == base
    assert with_cat.catalog_entry("sql:SELECT 1").stars == 3


def test_IF_31_parse_catalog_entries():
    cfg = cfg_ext(catalog=False)
    out = parse_catalog(CATALOG, cfg)
    assert out[1].files == (FileNote("/etc/hosts", "static names"),) and out[0].predict is True
    assert out[2].form == "cmd" and out[2].meta().source == "catalog"


@pytest.mark.parametrize(
    "bad",
    [
        {"unit": "x", "form": "perl", "area": "a1", "stars": 1, "usage": "u"},  # 형식 모름
        {"unit": "x", "form": "script", "area": "zz", "stars": 1, "usage": "u"},  # 영역 모름
        {"unit": "x", "area": "a1", "stars": 0, "usage": "u"},
        {"unit": "x", "area": "a1", "stars": 4, "usage": "u"},
        {"unit": "x", "area": "a1", "stars": True, "usage": "u"},
        {"unit": "x", "area": "a1", "stars": 1, "usage": ""},
        {"unit": "x", "area": "a1", "stars": 1, "usage": "u" * 161},
        {"unit": "", "area": "a1", "stars": 1, "usage": "u"},
        {"unit": "x", "area": "a1", "stars": 1, "usage": "u", "files": [{"path": "/a", "about": "z" * 81}]},
        {"unit": "x", "area": "a1", "stars": 1, "usage": "u", "files": [{"path": "/a", "about": "z"}] * 4},
        {"unit": "x", "area": "a1", "stars": 1, "usage": "u", "predict": "yes"},
        "not an object",
    ],
)
def test_IF_31_parse_catalog_rejects_bad_entries(bad):
    with pytest.raises(ValueError):
        parse_catalog([bad], cfg_ext(catalog=False))


def test_IF_31_catalog_form_must_be_allowed_for_subject():
    with pytest.raises(ValueError):
        parse_catalog([{"unit": "x", "form": "sql", "area": "a1", "stars": 1, "usage": "u"}], make_cfg())


def test_IF_31_parse_catalog_rejects_duplicates_and_non_list():
    e = {"unit": "x", "area": "a1", "stars": 1, "usage": "u"}
    with pytest.raises(ValueError):
        parse_catalog([e, dict(e)], make_cfg())
    with pytest.raises(ValueError):
        parse_catalog({}, make_cfg())


# ------------------------------------------------------------------ validate (CO-24, CO-25, CO-27)


def test_CO_24_linux_unit_reply_without_new_keys_still_ok():
    c = ValidateCtx(cfg=make_cfg(), area_current="a1")
    assert isinstance(parse(AiRole.UNIT, json.dumps({"unit": "x y", "area": "a1"}), c), Ok)


def test_CO_24_form_not_allowed_is_rejected():
    c = ValidateCtx(cfg=make_cfg(), area_current="a1")
    r = parse(AiRole.UNIT, json.dumps({"unit": "x", "area": "a1", "form": "sql"}), c)
    assert r == Reject("form_not_allowed:sql")
    assert rejected(unit_json(form="perl")) == "bad_form:perl"
    assert rejected(unit_json(variant="odd")) == "bad_variant:odd"


def test_CO_24_ok_new_sql_unit_with_meta():
    assert isinstance(parse(AiRole.UNIT, unit_json(), vctx()), Ok)


@pytest.mark.parametrize("unit", ["DROP TABLE t", "drop table t", "Select 1; Truncate t", "x grant all"])
def test_CO_24_sql_deny_tokens_are_case_insensitive(unit):
    assert rejected(unit_json(unit=unit)) == "unit_deny_token"


def test_CO_24_cmd_deny_stays_case_sensitive():
    cfg = make_cfg(unit_rule={"pattern": "^[ -~]+$", "deny_tokens": ["rm"], "exists_check": False})
    c = ValidateCtx(cfg=cfg, area_current="a1")
    assert parse(AiRole.UNIT, json.dumps({"unit": "rm x", "area": "a1"}), c) == Reject("unit_deny_token")
    assert isinstance(parse(AiRole.UNIT, json.dumps({"unit": "RM x", "area": "a1"}), c), Ok)


def test_CO_24_path_pattern():
    assert rejected(unit_json(unit="etc/hosts", form="path")) == "unit_pattern_mismatch"
    assert isinstance(parse(AiRole.UNIT, unit_json(unit="/etc/passwd", form="path"), vctx()), Ok)


def test_CO_24_exists_check_uses_form_rule():
    # sql은 exists_check가 없어 unit_exists가 False여도 통과, path는 거부
    assert isinstance(parse(AiRole.UNIT, unit_json(), vctx(unit_exists=False)), Ok)
    assert rejected(unit_json(unit="/nope", form="path"), vctx(unit_exists=False)) == "unit_not_found_on_vm"


def test_CO_24_verified_check_uses_form_key():
    assert rejected(unit_json(unit="SELECT 1")) == "unit_already_verified"
    # 같은 글자라도 cmd 형식은 다른 카드다
    c = vctx(verified_keys=frozenset({"sql:SELECT 1"}))
    assert isinstance(parse(AiRole.UNIT, unit_json(unit="SELECT 1", form="script", meta=AI_META), c), Ok)


def test_CO_24_meta_required_only_when_not_in_catalog():
    assert rejected(unit_json(meta=None)) == "missing_key:meta"
    # 카탈로그에 있는 단위(/etc/hosts)는 meta가 없어도 된다
    assert isinstance(parse(AiRole.UNIT, unit_json(unit="/etc/hosts", form="path", meta=None), vctx()), Ok)


def test_CO_24_meta_optional_for_subject_without_unit_info():
    c = ValidateCtx(cfg=make_cfg(), area_current="a1")
    assert isinstance(parse(AiRole.UNIT, json.dumps({"unit": "x", "area": "a1"}), c), Ok)


@pytest.mark.parametrize(
    "meta, reason",
    [
        ({**AI_META, "stars": 4}, "bad:meta.stars"),
        ({**AI_META, "stars": True}, "bad:meta.stars"),
        ({**AI_META, "usage": ""}, "bad:meta.usage"),
        ({**AI_META, "usage": "a\nb"}, "newline_in:meta.usage"),
        ({**AI_META, "usage": "u" * 161}, "too_long:meta.usage (max 160 chars)"),
        ({**AI_META, "files": [{"path": "/a", "about": "z"}] * 4}, "bad:meta.files (list of at most 3)"),
        ({**AI_META, "files": [{"path": "/a", "about": "z" * 81}]}, "too_long:meta.files.about (max 80 chars)"),
        ({**AI_META, "files": [{"path": "/a"}]}, "bad:meta.files"),
        ({**AI_META, "predict": "yes"}, "bad:meta.predict"),
        ({**AI_META, "source": "ai"}, "extra_key:meta.source"),
    ],
)
def test_IF_30_meta_checks(meta, reason):
    assert rejected(unit_json(meta=meta)) == reason


def test_CO_24_unit_extra_key_and_wrong_types():
    assert rejected(unit_json(bogus=1)) == "extra_key:bogus"
    assert rejected(unit_json(meta="x")) == "wrong_type:meta"
    assert rejected(unit_json(form=3)) == "wrong_type:form"


def test_CO_25_error_variant_needs_verified_from_of_same_form():
    ok = unit_json(unit="SELECT * FROM nope", variant="error", **{"from": "sql:SELECT 1"})
    assert isinstance(parse(AiRole.UNIT, ok, vctx()), Ok)
    assert rejected(unit_json(unit="SELECT * FROM nope", variant="error")) == "missing_key:from"
    bad = unit_json(unit="SELECT * FROM nope", variant="error", **{"from": "sql:SELECT 9"})
    assert rejected(bad) == "from_not_verified"


def test_CO_25_from_must_match_form_and_differ_from_unit():
    c = vctx(verified_keys=frozenset({"vk", "sql:SELECT 1", "combo:a+b", "err:sql:SELECT x"}))
    mismatch = unit_json(unit="/nope", form="path", variant="error", **{"from": "sql:SELECT 1"})
    assert rejected(mismatch, c) == "from_form_mismatch"
    cmd_from = unit_json(unit="/nope", form="path", variant="error", **{"from": "vk"})
    assert rejected(cmd_from, c) == "from_form_mismatch"
    for src in ("combo:a+b", "err:sql:SELECT x"):
        assert rejected(unit_json(variant="error", **{"from": src}), c) == "from_form_mismatch"
    same = unit_json(unit="SELECT 1", variant="error", **{"from": "sql:SELECT 1"})
    assert rejected(same, c) == "error_unit_same_as_from"


def test_CO_25_from_only_with_error_variant():
    assert rejected(unit_json(**{"from": "sql:SELECT 1"})) == "from_only_for_error_variant"


def test_CO_25_error_unit_already_verified_uses_err_key():
    c = vctx(verified_keys=frozenset({"sql:SELECT 1", "err:sql:SELECT * FROM nope"}))
    raw = unit_json(unit="SELECT * FROM nope", variant="error", **{"from": "sql:SELECT 1"})
    assert rejected(raw, c) == "unit_already_verified"


def test_CO_27_topic_lets_unit_pick_any_configured_area():
    raw = unit_json(area="a2")
    assert rejected(raw).startswith("area_mismatch")
    assert isinstance(parse(AiRole.UNIT, raw, vctx(topic_active=True)), Ok)
    assert rejected(unit_json(area="zz"), vctx(topic_active=True)) == "unknown_area:zz"


# ------------------------------------------------------------------ machine (CO-23, CO-27, CO-29)


def unit_result(**kw):
    d = {"unit": "SELECT 2", "area": "a1", "form": "sql", "variant": "normal", "meta": AI_META}
    d.update(kw)
    return {k: v for k, v in d.items() if v is not None}


def test_CO_23_new_unit_with_predict_goes_to_unit_predict():
    # 카탈로그의 SELECT 1은 predict가 참이다. 카탈로그 meta가 AI의 meta보다 먼저다.
    st = state_in(Phase.IDLE, cfg=cfg_ext(), kind="unit")
    st = replace(st, challenge=None, arrival=None)
    r = go(st, "system", ctx_for(cfg_ext()), "unit", unit_result(unit="SELECT 1"))
    assert r.state.phase is Phase.UNIT_PREDICT and r.error is None
    ch = r.state.challenge
    assert (ch.form, ch.variant, ch.card_key) == ("sql", "normal", "sql:SELECT 1")
    assert ch.meta.source == "catalog" and ch.meta.stars == 3 and ch.meta.predict is True
    assert r.record.challenge == ch and r.record.phase_after is Phase.UNIT_PREDICT


def test_CO_23_ai_meta_without_predict_goes_to_unit_run_with_source_ai():
    cfg = cfg_ext()
    st = replace(state_in(Phase.IDLE, cfg=cfg), challenge=None, arrival=None)
    r = go(st, "system", ctx_for(cfg), "unit", unit_result())
    assert r.state.phase is Phase.UNIT_RUN
    m = r.state.challenge.meta
    assert m.source == "ai" and m.usage == "ai said so" and m.files == (FileNote("/x", "a file"),)


def test_CO_23_ai_meta_predict_true_also_predicts():
    cfg = cfg_ext()
    st = replace(state_in(Phase.IDLE, cfg=cfg), challenge=None, arrival=None)
    r = go(st, "system", ctx_for(cfg), "unit", unit_result(meta={**AI_META, "predict": True}))
    assert r.state.phase is Phase.UNIT_PREDICT


def test_CO_23_next_after_unit_also_enters_predict():
    cfg = cfg_ext()
    st = state_in(Phase.UNIT_EXPLAIN, cfg=cfg, verdict=Verdict.CORRECT)
    r = go(st, "next", ctx_for(cfg), "unit", unit_result(unit="SELECT 1"))
    assert r.state.phase is Phase.UNIT_PREDICT and r.state.prediction is None


def test_linux_unit_reply_keeps_cmd_normal_without_meta():
    cfg = make_cfg()
    st = replace(state_in(Phase.IDLE, cfg=cfg), challenge=None, arrival=None)
    r = go(st, "system", ctx_for(cfg), "unit", {"unit": "ip  addr", "area": "a1"})
    ch = r.state.challenge
    assert r.state.phase is Phase.UNIT_RUN
    assert (ch.card_key, ch.form, ch.variant, ch.meta) == ("ip addr", "cmd", "normal", None)


def test_CO_23_error_unit_card_key_has_err_prefix():
    cfg = cfg_ext()
    st = replace(state_in(Phase.IDLE, cfg=cfg), challenge=None, arrival=None)
    r = go(st, "system", ctx_for(cfg), "unit", unit_result(unit="SELECT * FROM nope", variant="error"))
    assert r.state.challenge.card_key == form_unit_key("SELECT * FROM nope", "sql", "error")
    assert r.state.challenge.card_key == "err:sql:SELECT * FROM nope"
    assert r.state.challenge.meta.source == "ai"  # 오류 단위는 카탈로그 키와 달라 AI meta를 쓴다


def test_CO_23_unit_predict_submit_stores_prediction_and_goes_to_unit_run():
    cfg = cfg_ext()
    st = state_in(Phase.UNIT_PREDICT, cfg=cfg)
    r = go(st, "submit", ctx_for(cfg), text="three rows")
    assert r.error is None and r.need_ai is None
    assert r.state.phase is Phase.UNIT_RUN and r.state.prediction == "three rows"
    assert r.state.seq == st.seq + 1 and r.record.action == "submit" and r.record.prediction == "three rows"


def test_CO_23_unit_predict_accepts_empty_prediction():
    st = state_in(Phase.UNIT_PREDICT)
    for text in ("", None):
        r = go(st, "submit", ctx_for(), text=text)
        assert r.state.phase is Phase.UNIT_RUN and r.state.prediction == ""


@pytest.mark.parametrize("action", ["hint", "giveup", "next", "reveal_confirm", "dispute", "system", "review"])
def test_CO_23_unit_predict_rejects_other_actions(action):
    st = state_in(Phase.UNIT_PREDICT)
    r = step_first(st, action, ctx_for())
    assert r.error == "E_PHASE" and r.state == st and r.record is None


def test_CO_23_unit_predict_is_not_a_run_phase_so_no_run_error():
    # 실행 기록 없이 submit해도 예측은 받는다(E_NO_RUN이 아니다)
    assert step_first(state_in(Phase.UNIT_PREDICT, runs=False), "submit", ctx_for(), "p").error is None


def test_CO_3_prediction_cleared_on_new_challenge():
    cfg = cfg_ext()
    st = state_in(Phase.UNIT_EXPLAIN, cfg=cfg, verdict=Verdict.CORRECT, prediction="old guess")
    r = go(st, "next", ctx_for(cfg), "unit", unit_result())
    assert r.state.prediction is None


def test_CO_28_prediction_survives_into_judging_phase():
    cfg = cfg_ext()
    st = state_in(Phase.UNIT_RUN, cfg=cfg, runs=True, prediction="guess")
    r = go(st, "submit", ctx_for(cfg), "verdict", verdict_result("correct"), text="my words")
    assert r.state.prediction == "guess" and r.record.prediction == "guess"


# 샌드박스

def sandbox_st(cfg=None, runs=True):
    cfg = cfg or cfg_ext()
    st = new_sandbox_state("subj", cfg)
    return replace(st, runs=(RunRecord("r-1-1", 'sql "SELECT 1"', "1", False, 0, NOW),) if runs else ())


def test_new_sandbox_state():
    st = new_sandbox_state("subj", cfg_ext())
    assert st.phase is Phase.SANDBOX and st.mode is Mode.SANDBOX and st.challenge is None and st.seq == 0


def test_CO_23_sandbox_review_without_runs_is_no_run():
    st = sandbox_st(runs=False)
    for text in (None, "I think"):
        r = step_first(st, "review", ctx_for(cfg_ext()), text)
        assert r.error == "E_NO_RUN" and r.state == st and r.record is None


def test_CO_23_sandbox_review_with_text_asks_verdict_and_stores_it():
    cfg = cfg_ext()
    st = sandbox_st(cfg)
    first = step_first(st, "review", ctx_for(cfg), "it prints one")
    assert first.need_ai is AiRole.VERDICT and first.record is None and first.state.seq == st.seq
    # 첫 호출이 돌려준 상태는 프롬프트용이라 과제가 채워져 있다
    assert first.state.challenge.card_key == "sql:SELECT 1"
    r = go(st, "review", ctx_for(cfg), "verdict", verdict_result("correct"), text="it prints one")
    assert r.state.phase is Phase.SANDBOX and r.state.last_verdict.verdict is Verdict.CORRECT
    assert r.state.arrival is None and r.state.challenge is None and r.state.seq == st.seq + 1
    assert r.record.action == "review" and r.record.mode is Mode.SANDBOX
    assert r.record.challenge.card_key == "sql:SELECT 1" and r.record.verdict.verdict is Verdict.CORRECT


@pytest.mark.parametrize("text", [None, "", "   "])
def test_CO_23_sandbox_review_without_text_asks_arrive_with_fixed_fields(text):
    cfg = cfg_ext()
    st = replace(sandbox_st(cfg), runs=(RunRecord("r-1-1", "show  it", "x", False, 0, NOW),))
    assert step_first(st, "review", ctx_for(cfg), text).need_ai is AiRole.ARRIVE
    res = {"summary": "s", "sections": [{"title": "t", "body": "b"}], "terms": []}
    r = go(st, "review", ctx_for(cfg), "arrive", res, text=text)
    assert r.state.arrival.summary == "s" and r.state.last_verdict is None and r.state.phase is Phase.SANDBOX
    assert r.state.arrival.usage == "rare"  # IF-33 카탈로그 meta, cmd 형식
    assert r.state.arrival.files == ()
    assert r.record.challenge.form == "cmd"


def test_CO_23_sandbox_review_replaces_previous_result():
    cfg = cfg_ext()
    st = replace(sandbox_st(cfg), last_verdict=None)
    r1 = go(st, "review", ctx_for(cfg), "arrive", {"summary": "s", "sections": [{"title": "t", "body": "b"}], "terms": []})
    r2 = go(r1.state, "review", ctx_for(cfg), "verdict", verdict_result("wrong"), text="x")
    assert r2.state.arrival is None and r2.state.last_verdict.verdict is Verdict.WRONG


@pytest.mark.parametrize("action", ["submit", "hint", "giveup", "next", "dispute", "reveal_confirm", "system", "topic"])
def test_CO_23_sandbox_rejects_everything_but_review(action):
    st = sandbox_st()
    r = step_first(st, action, ctx_for(cfg_ext()), "t")
    assert r.error == "E_PHASE" and r.state == st and r.record is None


def test_CO_23_review_outside_sandbox_is_e_phase():
    for ph in (Phase.UNIT_RUN, Phase.IDLE):
        assert step_first(state_in(ph, runs=True), "review", ctx_for(), "t").error == "E_PHASE"


def test_CO_29_sandbox_target_form_cmd_fallback_and_catalog():
    cfg = cfg_ext()
    t = sandbox_target(RunRecord("r", 'sql "SELECT  1"', "", False, 0, NOW), cfg)
    assert (t.kind, t.form, t.card_key, t.area) == ("unit", "sql", "sql:SELECT 1", "a1")
    assert t.meta.source == "catalog"
    t = sandbox_target(RunRecord("r", "한글 명령", "", False, 0, NOW), cfg)
    assert (t.form, t.card_key, t.meta, t.area) == ("cmd", "한글 명령", None, "a1")


def test_CO_29_sandbox_target_is_sql_only_for_the_wrapper():
    cfg = make_cfg(unit_rules={"path": {}, "sql": {}, "script": {}})
    # 셸 명령은 패턴이 넓은 sql, script에 맞아도 cmd다
    assert sandbox_target(RunRecord("r", "ls /etc", "", False, 0, NOW), cfg).form == "cmd"
    assert sandbox_target(RunRecord("r", "python3 run.py", "", False, 0, NOW), cfg).form == "cmd"
    t = sandbox_target(RunRecord("r", 'sql "SELECT \\"a\\", \\$x"', "", False, 0, NOW), cfg)
    assert (t.form, t.text) == ("sql", 'SELECT "a", $x')
    # sql을 허용하지 않는 과목에서는 감싸개 명령도 cmd다
    assert sandbox_target(RunRecord("r", 'sql "SELECT 1"', "", False, 0, NOW), make_cfg()).form == "cmd"


# 오늘 수업


def test_CO_23_topic_sets_with_local_date_without_ai():
    st = state_in(Phase.UNIT_RUN)
    ctx = ctx_for(now="2026-11-26T20:00:00+00:00")  # Asia/Seoul로는 11-27 05:00
    r = step_first(st, "topic", ctx, "  joins today  ")
    assert r.error is None and r.need_ai is None and r.need_check is False
    assert r.state.topic == Topic("joins today", "2026-11-27")
    assert r.state.phase is Phase.UNIT_RUN and r.state.seq == st.seq + 1 and r.state.challenge == st.challenge
    assert r.record.action == "topic" and r.record.learner_text == "  joins today  "


def test_CO_23_topic_empty_clears():
    st = replace(state_in(Phase.UNIT_RUN), topic=Topic("x", "2026-11-26"))
    r = step_first(st, "topic", ctx_for(), "")
    assert r.state.topic is None and r.state.seq == st.seq + 1 and r.record is not None
    assert step_first(st, "topic", ctx_for(), None).state.topic is None


@pytest.mark.parametrize("phase", [Phase.IDLE, Phase.UNIT_PREDICT, Phase.WARMUP_PREDICT, Phase.WHY_ANSWER, Phase.TRACK_DONE])
def test_CO_23_topic_accepted_in_any_practice_phase(phase):
    assert step_first(state_in(phase), "topic", ctx_for(), "t").state.topic.text == "t"


def test_IF_35_topic_length_limit_and_newline():
    assert step_first(state_in(Phase.UNIT_RUN), "topic", ctx_for(), "가" * 60).error is None
    assert step_first(state_in(Phase.UNIT_RUN), "topic", ctx_for(), "가" * 61).error == "E_BAD_INPUT"
    assert step_first(state_in(Phase.UNIT_RUN), "topic", ctx_for(), "a\nb").error == "E_BAD_INPUT"


def test_IF_35_topic_not_accepted_in_sandbox_mode():
    r = step_first(sandbox_st(), "topic", ctx_for(cfg_ext()), "t")
    assert r.error == "E_PHASE"


def test_IF_35_topic_of_another_day_reads_as_none():
    cfg = make_cfg()
    st = replace(state_in(Phase.UNIT_RUN), topic=Topic("x", "2026-11-26"))
    assert active_topic(st, "2026-11-26T12:00:00+00:00", cfg).text == "x"
    # 15:00Z는 Seoul로 다음 날 00:00
    assert active_topic(st, "2026-11-26T15:00:00+00:00", cfg) is None
    assert active_topic(state_in(Phase.UNIT_RUN), NOW, cfg) is None


def test_CO_27_topic_lets_challenge_jump_to_ai_chosen_area():
    cfg = cfg_ext()
    st = replace(state_in(Phase.UNIT_EXPLAIN, cfg=cfg, verdict=Verdict.CORRECT), topic=Topic("t", "2026-11-26"))
    r = go(st, "next", ctx_for(cfg), "unit", unit_result(area="a2"))
    assert r.state.area_current == "a2" and r.state.challenge.area == "a2"
    # 오늘 수업이 없으면 영역은 그대로
    st2 = state_in(Phase.UNIT_EXPLAIN, cfg=cfg, verdict=Verdict.CORRECT)
    assert go(st2, "next", ctx_for(cfg), "unit", unit_result()).state.area_current == "a1"


def test_CO_5_warmup_challenge_for_non_cmd_card_strips_key_prefixes():
    cfg = cfg_ext()
    key = form_unit_key("SELECT 9", "sql", "error")
    c = replace(card(key, CardStatus.FAILED, last_seen="2026-11-20T00:00:00+00:00"), form="sql", variant="error")
    r = step_first(new_state("subj", cfg), "system", ctx_for(cfg, cards=(c,)))
    ch = r.state.challenge
    assert r.state.phase is Phase.WARMUP_PREDICT
    assert (ch.kind, ch.text, ch.card_key, ch.form, ch.variant) == ("warmup", "SELECT 9", key, "sql", "error")


def test_IF_33_arrival_fixed_fields_come_from_challenge_meta():
    cfg = cfg_ext()
    st = state_in(Phase.UNIT_EXPLAIN, cfg=cfg, verdict=Verdict.CORRECT, arrival=None)
    meta = cfg.catalog_entry("path:/etc/hosts").meta()
    st = replace(st, challenge=replace(st.challenge, meta=meta, form="path"))
    res = {"summary": "s", "sections": [{"title": "t", "body": "b"}], "terms": []}
    r = go(st, "arrive", ctx_for(cfg), "arrive", res)
    assert r.state.arrival.usage == "name lookup" and r.state.arrival.files == meta.files
    # meta가 없는 과제(리눅스)는 고정 칸이 비어 있다
    st = state_in(Phase.UNIT_EXPLAIN, verdict=Verdict.CORRECT, arrival=None)
    r = go(st, "arrive", ctx_for(), "arrive", res)
    assert r.state.arrival.usage is None and r.state.arrival.files == ()


# ------------------------------------------------------------------ prompt (CO-26, CO-27, CO-28)


def pctx(cfg, **kw):
    return PromptCtx(cfg=cfg, allowed_keys=("u1",), review_pick=None, **kw)


def many_catalog(n, area="a1"):
    return [
        {"unit": f"item{i:02d}" if area == "a1" else f"other{i:02d}", "form": "cmd", "area": area, "stars": 1 + i % 3, "usage": "u"} for i in range(n)
    ]


def test_CO_26_catalog_hint_lists_max_ten_by_stars_and_only_current_area_not_verified():
    cfg = replace(make_cfg(), catalog=parse_catalog(many_catalog(14) + many_catalog(3, "a2"), make_cfg()))
    st = state_in(Phase.UNIT_RUN)
    out = build(AiRole.UNIT, st, pctx(cfg, verified_keys=frozenset({"item02"})))
    tail = out.partition(VARIABLE_MARK)[2]
    lines = [ln for ln in tail.splitlines() if ln.startswith("- item")]
    assert len(lines) == 10 and "Choose from this list when possible" in tail
    stars = [int(ln.rsplit("stars ", 1)[1].rstrip(")")) for ln in lines]
    assert stars == sorted(stars, reverse=True)
    assert all("item02" not in ln for ln in lines)
    assert len(catalog_picks(cfg, "a2", ())) == 3 and catalog_picks(cfg, "a1", ())[0].stars == 3


def test_CO_26_catalog_hint_only_in_unit_role_and_in_section_seven():
    cfg = replace(make_cfg(), catalog=parse_catalog(many_catalog(3), make_cfg()))
    st = state_in(Phase.UNIT_RUN, runs=True)
    assert "item00" not in build(AiRole.VERDICT, st, pctx(cfg))
    assert "item00" not in build(AiRole.HINT, st, pctx(cfg))
    out = build(AiRole.UNIT, st, pctx(cfg))
    assert out.index("item00") > out.index(VARIABLE_MARK)
    assert out.index("Allowed keys") < out.index("item00") < out.index("Role unit")


def test_CO_26_no_catalog_lines_without_catalog_entries():
    out = build(AiRole.UNIT, state_in(Phase.UNIT_RUN), pctx(make_cfg()))
    assert "Catalog units" not in out


def test_CO_26_prefix_is_identical_regardless_of_catalog_and_topic():
    base = make_cfg(unit_rules={"sql": {}})
    with_cat = replace(base, catalog=parse_catalog(many_catalog(5), base))
    st = state_in(Phase.UNIT_RUN)
    st_topic = replace(st, topic=Topic("joins", "2026-11-26"))
    a = build(AiRole.UNIT, st, pctx(base)).partition(VARIABLE_MARK)[0]
    b = build(AiRole.UNIT, st_topic, pctx(with_cat, now=NOW)).partition(VARIABLE_MARK)[0]
    c = build(AiRole.GOAL, st, pctx(with_cat)).partition(VARIABLE_MARK)[0]
    assert a.encode() == b.encode() == c.encode() == (build_prefix(base) + "").partition(VARIABLE_MARK)[0].encode()


def test_CO_17_contract_lists_extended_unit_shape_and_allowed_forms():
    p = build_prefix(cfg_ext(catalog=False))
    assert '"form"?' in p and '"meta"?' in p and "unit forms allowed in this subject: cmd, sql, path, script" in p
    assert "meta.usage: max 160" in p and "about max 80" in p
    assert "unit forms allowed in this subject: cmd;" in build_prefix(make_cfg())


def test_CO_25_and_CO_26_base_rules_present_once_each():
    p = build_prefix(make_cfg())
    assert p.count("Error units:") == 1 and p.count("Catalog preference:") == 1 and "<topic>" in p


def test_CO_27_topic_in_unit_and_goal_only_when_active_today():
    cfg = make_cfg()
    st = replace(state_in(Phase.UNIT_RUN, runs=True), topic=Topic("joins today", "2026-11-26"))
    for role in (AiRole.UNIT, AiRole.GOAL):
        out = build(role, st, pctx(cfg, now=NOW))
        assert "<topic>joins today</topic>" in out and "skip the area order" in out
        assert "<topic>" in out.partition(VARIABLE_MARK)[2]
    assert "<topic>" not in build(AiRole.VERDICT, st, pctx(cfg, now=NOW)).partition(VARIABLE_MARK)[2]
    tail_of = lambda o: o.partition(VARIABLE_MARK)[2]  # noqa: E731
    assert "<topic>" not in tail_of(build(AiRole.UNIT, st, pctx(cfg, now="2026-11-27T15:00:00+00:00")))
    assert "<topic>" not in tail_of(build(AiRole.UNIT, st, pctx(cfg)))  # now가 없으면 오늘 수업이 없는 것으로 본다
    assert "<topic>" not in build(AiRole.UNIT, state_in(Phase.UNIT_RUN), pctx(cfg, now=NOW)).partition(VARIABLE_MARK)[2]


def test_CO_28_unit_verdict_includes_prediction_with_explanation_only_instruction():
    st = state_in(Phase.UNIT_EXPLAIN, runs=True, prediction="three rows")
    out = build(AiRole.VERDICT, st, pctx(make_cfg(), learner_text="it lists"))
    assert "<prediction>three rows</prediction>" in out
    assert "judge the learner's explanation only" in out and "never lowers the verdict" in out
    st_run = replace(st, phase=Phase.UNIT_RUN)
    assert "never lowers the verdict" in build(AiRole.VERDICT, st_run, pctx(make_cfg()))


def test_CO_28_empty_prediction_is_not_sent_for_unit_but_warmup_keeps_it():
    unit = state_in(Phase.UNIT_RUN, runs=True, prediction="")
    out = build(AiRole.VERDICT, unit, pctx(make_cfg())).partition(VARIABLE_MARK)[2]
    assert "<prediction>" not in out and "never lowers" not in out
    warm = state_in(Phase.WARMUP_RUN, kind="warmup", runs=True, prediction="")
    out = build(AiRole.VERDICT, warm, pctx(make_cfg())).partition(VARIABLE_MARK)[2]
    assert "<prediction></prediction>" in out and "this is a warm-up" in out


def test_CO_28_dispute_instruction_wins_over_prediction_instruction():
    st = state_in(Phase.UNIT_EXPLAIN, runs=True, prediction="p")
    out = build(AiRole.VERDICT, st, pctx(make_cfg(), dispute_text="no"))
    assert "disputes the previous verdict" in out and "<prediction>p</prediction>" in out
