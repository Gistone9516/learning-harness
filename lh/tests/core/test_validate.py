"""validate.parse 테스트. 거부 사유마다 하나 이상 (CO-8..CO-16)."""
from __future__ import annotations

import json

import pytest

from lh.core.types import AiRole
from lh.core.validate import Ok, Reject, ValidateCtx, parse
from lh.tests.core.helpers import make_cfg


def ctx(**kw):
    base = dict(
        cfg=make_cfg(),
        area_current="a1",
        verified_keys=frozenset({"vk"}),
        allowed_keys=("u1", "u2 -x"),
        known_unit_keys=("u1", "u2 -x", "zed one", "yar"),
    )
    base.update(kw)
    return ValidateCtx(**base)


def j(**kw):
    return json.dumps(kw)


def reject(role, raw, c=None):
    r = parse(role, raw, c or ctx())
    assert isinstance(r, Reject), r
    return r.reason


def test_ok_for_every_role():
    assert isinstance(parse(AiRole.UNIT, j(unit="new1 a", area="a1"), ctx()), Ok)
    assert isinstance(parse(AiRole.VERDICT, j(intent="explain", verdict="hold", good="g", look="l", terms=[]), ctx()), Ok)
    assert isinstance(parse(AiRole.GOAL, j(goal="make it work", uses=["u1", "u2 -x"]), ctx()), Ok)
    assert isinstance(parse(AiRole.WHY, j(question="why?"), ctx()), Ok)
    assert isinstance(parse(AiRole.HINT, j(hint="think", terms=[]), ctx()), Ok)
    assert isinstance(parse(AiRole.REVEAL, j(answer="x y"), ctx()), Ok)
    assert isinstance(parse(AiRole.CARD, j(gist="g", missing=None), ctx()), Ok)
    assert isinstance(parse(AiRole.TERM, j(meaning="a plain meaning"), ctx()), Ok)


# CO-8
def test_CO_8_takes_first_balanced_object_with_small_surroundings():
    raw = "ok: " + j(hint="a {brace} inside", terms=[]) + " thanks"
    r = parse(AiRole.HINT, raw, ctx())
    assert isinstance(r, Ok) and r.data["hint"] == "a {brace} inside"


def test_CO_8_rejects_long_text_around_json():
    assert reject(AiRole.HINT, "x" * 41 + j(hint="a", terms=[])).startswith("text_outside_json")
    assert reject(AiRole.HINT, j(hint="a", terms=[]) + " trailing" * 8).startswith("text_outside_json")


def test_CO_8_exactly_forty_outside_chars_is_allowed():
    assert isinstance(parse(AiRole.HINT, "x" * 40 + j(hint="a", terms=[]), ctx()), Ok)


def test_CO_8_rejects_missing_or_unbalanced_or_invalid_json():
    assert reject(AiRole.HINT, "no object here") == "no_json_object"
    assert reject(AiRole.HINT, '{"hint": "a"') == "no_json_object"
    assert reject(AiRole.HINT, "{hint: a}") == "invalid_json"


# CO-9
def test_CO_9_rejects_missing_key_wrong_type_and_extra_key():
    assert reject(AiRole.UNIT, j(unit="u")) == "missing_key:area"
    assert reject(AiRole.UNIT, j(unit=3, area="a1")) == "wrong_type:unit"
    assert reject(AiRole.GOAL, j(goal="g", uses="u1")) == "wrong_type:uses"
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1", 2])) == "wrong_type:uses"
    assert reject(AiRole.HINT, j(hint="h", terms=[], extra=1)) == "extra_key:extra"
    assert reject(AiRole.CARD, j(gist="g")) == "missing_key:missing"
    assert reject(AiRole.CARD, j(gist="g", missing=3)) == "wrong_type:missing"


# CO-10
def test_CO_10_rejects_newline_and_over_limit():
    assert reject(AiRole.HINT, '{"hint": "a\\nb", "terms": []}') == "newline_in:hint"
    assert reject(AiRole.HINT, j(hint="a" * 121, terms=[])).startswith("too_long:hint")
    assert isinstance(parse(AiRole.HINT, j(hint="a" * 120, terms=[]), ctx()), Ok)
    assert reject(AiRole.VERDICT, j(intent="explain", verdict="wrong", good="n" * 61, look="l", terms=[])).startswith("too_long:good")
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1", "u2\n"])) == "newline_in:uses"
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1", "q" * 121])).startswith("too_long:uses")
    assert reject(AiRole.CARD, j(gist="g" * 301, missing=None)).startswith("too_long:gist")
    assert reject(AiRole.CARD, j(gist="g", missing="m" * 121)).startswith("too_long:missing")


def test_CO_10_limits_follow_config():
    c = ctx(cfg=make_cfg(limits={"hint_chars": 5}))
    assert reject(AiRole.HINT, j(hint="abcdef", terms=[]), c).startswith("too_long:hint")


# CO-11
def test_CO_11_unit_pattern_deny_area_and_verified():
    c = ctx(cfg=make_cfg(unit_rule={"pattern": "^[a-z][a-z0-9]*( .*)?$", "deny_tokens": ["bad"]}))
    assert reject(AiRole.UNIT, j(unit="1x", area="a1"), c) == "unit_pattern_mismatch"
    assert reject(AiRole.UNIT, j(unit="ok bad", area="a1"), c) == "unit_deny_token"
    assert reject(AiRole.UNIT, j(unit="ok", area="zz"), c) == "unknown_area:zz"
    assert reject(AiRole.UNIT, j(unit="ok", area="a2"), c).startswith("area_mismatch")
    assert reject(AiRole.UNIT, j(unit="vk", area="a1"), c) == "unit_already_verified"


# CO-12
def test_CO_12_backtick_dollar_hash():
    for role, key in [(AiRole.GOAL, "goal"), (AiRole.WHY, "question"), (AiRole.HINT, "hint")]:
        extra = {"uses": ["u1", "u2 -x"]} if role is AiRole.GOAL else ({"terms": []} if role is AiRole.HINT else {})
        assert reject(role, j(**{key: "try `x`"}, **extra)) == "backtick_not_allowed"
        assert reject(role, j(**{key: "$ run it"}, **extra)) == "shell_prompt_not_allowed"
        assert reject(role, j(**{key: "so then $ run"}, **extra)) == "shell_prompt_not_allowed"
        assert reject(role, j(**{key: "# heading"}, **extra)) == "hash_line_not_allowed"


def test_CO_12_foreign_unit_token_rejected_but_allowed_first_token_is_fine():
    assert reject(AiRole.HINT, j(hint="think about zed", terms=[])) == "foreign_unit_token:zed"
    assert isinstance(parse(AiRole.HINT, j(hint="think about u1 and u2", terms=[]), ctx()), Ok)
    # 허용 키와 첫 토큰이 같은 단위는 허용 밖으로 보지 않는다
    c = ctx(known_unit_keys=("u1", "u1 other"))
    assert isinstance(parse(AiRole.HINT, j(hint="use u1 here", terms=[]), c), Ok)
    # 단어의 일부는 걸리지 않는다
    assert isinstance(parse(AiRole.HINT, j(hint="zedlike words", terms=[]), ctx()), Ok)


def test_CO_12_chained_unit_tokens_rejected():
    assert reject(AiRole.HINT, j(hint="run u1 | u2 now", terms=[])) == "chained_units_not_allowed"
    assert reject(AiRole.HINT, j(hint="u1 && u2", terms=[])) == "chained_units_not_allowed"
    assert reject(AiRole.HINT, j(hint="u1 ; u2", terms=[])) == "chained_units_not_allowed"
    assert isinstance(parse(AiRole.HINT, j(hint="u1 then u2", terms=[]), ctx()), Ok)


# CO-13
def test_CO_13_uses_must_be_allowed_and_two_or_more():
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1", "nope"])) == "uses_not_allowed:nope"
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1"])) == "uses_needs_two_distinct"
    assert reject(AiRole.GOAL, j(goal="g", uses=["u1", "u1"])) == "uses_needs_two_distinct"
    assert reject(AiRole.GOAL, j(goal="g", uses=[])) == "uses_needs_two_distinct"


# CO-14
def v(**kw):
    base = dict(intent="explain", verdict="wrong", good="g", look="l", terms=[])
    base.update(kw)
    return j(**base)


def test_CO_14_verdict_value_good_and_look():
    assert reject(AiRole.VERDICT, v(verdict="great")) == "bad_verdict:great"
    assert reject(AiRole.VERDICT, v(good="")) == "empty:good"
    assert reject(AiRole.VERDICT, v(look=None)) == "empty:look"
    assert reject(AiRole.VERDICT, v(look="l" * 61)).startswith("too_long:look")
    assert isinstance(parse(AiRole.VERDICT, v(verdict="correct", look=None), ctx()), Ok)
    assert reject(AiRole.VERDICT, '{"verdict": "correct", "note": "n"}').startswith("missing_key")


def test_CO_14_good_and_look_obey_co12_marks():
    assert reject(AiRole.VERDICT, v(good="use `ls`")) == "backtick_not_allowed"
    assert reject(AiRole.VERDICT, v(look="try $ ls")) == "shell_prompt_not_allowed"


def test_CO_14a_terms_limit_and_must_appear_in_text():
    assert isinstance(parse(AiRole.VERDICT, v(good="the flag was seen", terms=["flag"]), ctx()), Ok)
    assert isinstance(parse(AiRole.VERDICT, v(look="see the flag", terms=["flag"]), ctx()), Ok)
    assert reject(AiRole.VERDICT, v(terms=["absent"])) == "term_not_in_text:absent"
    assert reject(AiRole.VERDICT, v(good="a b c d", look="x", terms=["a", "b", "c", "d"])).startswith("too_many_terms")
    assert reject(AiRole.VERDICT, v(terms=["t" * 25])).startswith("too_long:terms")
    assert reject(AiRole.HINT, j(hint="see the flag", terms=["nope"])) == "term_not_in_text:nope"
    assert isinstance(parse(AiRole.HINT, j(hint="see the flag", terms=["flag"]), ctx()), Ok)


def test_CO_14b_term_meaning_rules():
    assert reject(AiRole.TERM, j(meaning="")) == "empty:meaning"
    assert reject(AiRole.TERM, j(meaning="m" * 81)).startswith("too_long:meaning")
    c = ctx(current_units=("ip addr",))
    assert reject(AiRole.TERM, j(meaning="it is what ip addr prints"), c) == "meaning_contains_current_unit"
    assert isinstance(parse(AiRole.TERM, j(meaning="a network address"), c), Ok)


# CO-15
def test_CO_15_pattern_is_whole_unit_regex_and_deny_matches_whole_tokens():
    c = ctx(cfg=make_cfg(unit_rule={"pattern": "^[a-z]+$", "deny_tokens": ["rm"]}))
    assert reject(AiRole.UNIT, j(unit="a b", area="a1"), c) == "unit_pattern_mismatch"
    c2 = ctx(cfg=make_cfg(unit_rule={"pattern": "^.+$", "deny_tokens": ["rm"]}))
    assert reject(AiRole.UNIT, j(unit="x rm y", area="a1"), c2) == "unit_deny_token"
    assert isinstance(parse(AiRole.UNIT, j(unit="x rmx y", area="a1"), c2), Ok)


# CO-16
@pytest.mark.parametrize(
    "exists,check,ok", [(False, True, False), (True, True, True), (None, True, True), (False, False, True)]
)
def test_CO_16_exists_check(exists, check, ok):
    rule = {"pattern": "^.+$", "deny_tokens": [], "exists_check": check}
    c = ctx(cfg=make_cfg(unit_rule=rule), unit_exists=exists)
    r = parse(AiRole.UNIT, j(unit="foo", area="a1"), c)
    assert isinstance(r, Ok) is ok
    if not ok:
        assert r.reason == "unit_not_found_on_vm"


def test_reject_reasons_are_single_line():
    for raw in ['{"hint": "a\\nb", "terms": []}', "nothing", j(hint="`x`", terms=[])]:
        assert "\n" not in reject(AiRole.HINT, raw)


def test_CO_14c_look_must_not_restate_good():
    # 같은 말을 되풀이하면 거부한다
    assert reject(
        AiRole.VERDICT, v(good="연결 목록을 잘 봤어요.", look="연결 목록을 다시 살펴볼까요?")
    ).startswith("look_repeats_good")
    # 조사가 달라도 같은 낱말로 센다
    assert reject(
        AiRole.VERDICT, v(good="인터페이스 이름을 찾았어요.", look="인터페이스 이름이 맞는지 볼까요?")
    ).startswith("look_repeats_good")
    # 이어지는 다음 걸음은 통과한다
    ok = parse(
        AiRole.VERDICT,
        v(good="인터페이스 이름 세 개를 잘 찾았어요.", look="그중에서 옆에 붙은 UP이 셋 다 같은지 볼까요?"),
        ctx(),
    )
    assert isinstance(ok, Ok)


def test_CO_14d_request_intent_skips_other_checks():
    # 버려질 판정 칸이 비어 있거나 되풀이해도 다시 생성하지 않는다
    for intent in ("hint", "giveup"):
        raw = json.dumps({"intent": intent, "verdict": "partial", "good": "", "look": None, "terms": []})
        assert isinstance(parse(AiRole.VERDICT, raw, ctx()), Ok)
    raw = json.dumps({"intent": "explain", "verdict": "partial", "good": "", "look": None, "terms": []})
    assert isinstance(parse(AiRole.VERDICT, raw, ctx()), Reject)

