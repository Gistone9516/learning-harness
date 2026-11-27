"""AI 응답 파싱과 형식 판정 (CO-8..CO-16). 순수 함수다.

거부 사유는 한 줄짜리 영문 코드다. 이 줄이 다음 시도의 프롬프트 끝에 그대로 붙는다 (CO-17 9번).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional, Union

from . import select as sel
from .defaults import FILES_MAX, STARS, meta_limit
from .types import (
    FORM_DEFAULT,
    UNIT_FORMS,
    UNIT_VARIANTS,
    VARIANT_DEFAULT,
    AiRole,
    SubjectConfig,
    Verdict,
    form_unit_key,
    normalize_unit,
)

OUTSIDE_TEXT_MAX = 40  # CO-8 JSON 바깥에 허용하는 공백 아닌 글자 수
REPEAT_RATIO = 0.5  # CO-14c 두 문장의 핵심 낱말이 이 비율 이상 겹치면 되풀이로 본다

_WORD = re.compile(r"[0-9A-Za-z가-힣]+")
# 낱말 끝에 붙는 흔한 조사. 떼어야 "이름을"과 "이름"을 같은 낱말로 센다.
_PARTICLES = ("에서", "으로", "까지", "부터", "을", "를", "이", "가", "은", "는", "에", "의", "도", "로", "와", "과")


def _content_words(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.lower()):
        for p in _PARTICLES:
            if len(w) > len(p) + 1 and w.endswith(p):
                w = w[: -len(p)]
                break
        if len(w) >= 2:
            out.add(w)
    return out


def _repeats(good: str, look: str) -> bool:
    """CO-14c 짧은 쪽 문장의 핵심 낱말이 REPEAT_RATIO 이상 다른 쪽에도 있으면 되풀이다."""
    a, b = _content_words(good), _content_words(look)
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= REPEAT_RATIO

# 역할별 필수 키와 타입 (IF-14). "str", "list", "str_or_null" 세 가지만 쓴다.
SCHEMAS: dict[AiRole, dict[str, str]] = {
    AiRole.UNIT: {"unit": "str", "area": "str"},
    AiRole.VERDICT: {"intent": "str", "verdict": "str", "good": "str", "look": "str_or_null", "terms": "list"},
    AiRole.GOAL: {"goal": "str", "uses": "list"},
    AiRole.WHY: {"question": "str"},
    AiRole.HINT: {"hint": "str", "terms": "list"},
    AiRole.REVEAL: {"answer": "str"},
    AiRole.ARRIVE: {"summary": "str", "sections": "sections", "terms": "list"},
    AiRole.CARD: {"gist": "str", "missing": "str_or_null"},
    AiRole.TERM: {"meaning": "str"},
}

# 있어도 되고 없어도 되는 키 (CO-24). 리눅스 과목처럼 형식과 단위 정보를 쓰지 않는 과목은 내지 않는다.
OPTIONAL: dict[AiRole, dict[str, str]] = {
    AiRole.UNIT: {"form": "str", "variant": "str", "from": "str", "meta": "meta"},
}

# 문자열 필드가 받는 길이 상한의 limits 키 (IF-20). 여기 없는 필드는 줄바꿈만 막는다.
_LIMIT_KEY: dict[tuple[AiRole, str], str] = {
    (AiRole.UNIT, "unit"): "unit_chars",
    (AiRole.VERDICT, "good"): "good_chars",
    (AiRole.VERDICT, "look"): "look_chars",
    (AiRole.VERDICT, "terms"): "term_chars",
    (AiRole.HINT, "terms"): "term_chars",
    (AiRole.TERM, "meaning"): "meaning_chars",
    (AiRole.GOAL, "goal"): "goal_chars",
    (AiRole.GOAL, "uses"): "unit_chars",
    (AiRole.WHY, "question"): "question_chars",
    (AiRole.HINT, "hint"): "hint_chars",
    (AiRole.REVEAL, "answer"): "answer_chars",
    (AiRole.ARRIVE, "summary"): "summary_chars",
    (AiRole.CARD, "gist"): "gist_chars",
    (AiRole.CARD, "missing"): "missing_chars",
}

# 비어 있으면 쓸모가 없는 필드
_NON_EMPTY = {
    (AiRole.UNIT, "unit"),
    (AiRole.GOAL, "goal"),
    (AiRole.WHY, "question"),
    (AiRole.HINT, "hint"),
    (AiRole.REVEAL, "answer"),
    (AiRole.VERDICT, "good"),
    (AiRole.ARRIVE, "summary"),
    (AiRole.TERM, "meaning"),
}


# CO-14d 입력 맥락의 값
INTENTS = ("explain", "hint", "giveup")


@dataclass(frozen=True)
class Ok:
    data: dict[str, Any]


@dataclass(frozen=True)
class Reject:
    reason: str


@dataclass(frozen=True)
class ValidateCtx:
    cfg: SubjectConfig
    area_current: str
    # 이미 verified인 단위 키 (CO-11)
    verified_keys: frozenset[str] = frozenset()
    # CO-21의 allowed_keys
    allowed_keys: tuple[str, ...] = ()
    # 알려진 모든 단위 키. 허용 밖 단위의 첫 토큰을 찾는 데 쓴다 (CO-12)
    known_unit_keys: tuple[str, ...] = ()
    # CO-16 VM에 물은 결과. 묻지 않았으면 None
    unit_exists: Optional[bool] = None
    # CO-14b term 역할일 때 현재 과제의 단위 문자열들
    current_units: tuple[str, ...] = ()
    # CO-27 오늘 수업이 켜져 있으면 area는 config 영역 어느 것이든 된다. machine.active_topic으로 정한다.
    topic_active: bool = False


Result = Union[Ok, Reject]


def _extract_json(raw: str) -> tuple[Optional[str], int]:
    """첫 {부터 짝이 맞는 }까지와 바깥 글자 수. 문자열 안의 괄호는 세지 않는다."""
    start = raw.find("{")
    if start < 0:
        return None, 0
    depth, in_str, esc = 0, False, False
    for i in range(start, len(raw)):
        ch = raw[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                outside = raw[:start] + raw[i + 1 :]
                return raw[start : i + 1], len("".join(outside.split()))
    return None, 0


def _check_type(kind: str, v: Any) -> bool:
    if kind == "str":
        return isinstance(v, str)
    if kind == "str_or_null":
        return v is None or isinstance(v, str)
    if kind == "sections":
        return isinstance(v, list) and all(
            isinstance(x, dict) and isinstance(x.get("title"), str) and isinstance(x.get("body"), str)
            for x in v
        )
    if kind == "meta":
        return isinstance(v, dict)
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _check_text(role: AiRole, key: str, text: str, cfg: SubjectConfig) -> Optional[str]:
    """CO-10 한 문자열의 줄바꿈과 길이."""
    if "\n" in text or "\r" in text:
        return f"newline_in:{key}"
    lim_key = _LIMIT_KEY.get((role, key))
    if lim_key is not None:
        limit = getattr(cfg.limits, lim_key)
        if len(text) > limit:
            return f"too_long:{key} (max {limit} chars)"
    return None


_DOLLAR = re.compile(r"(^|\s)\$ ")
_HASH_LINE = re.compile(r"(?m)^\s*#")
_CONNECTOR = re.compile(r"\|\||\||&&|;")


def _first_tokens(keys: tuple[str, ...]) -> set[str]:
    return {k.split()[0] for k in keys if k.split()}


def _token_positions(text: str, tokens: set[str]) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    for tok in tokens:
        for m in re.finditer(r"(?<![\w-])" + re.escape(tok) + r"(?![\w-])", text):
            found.append((m.start(), m.end(), tok))
    found.sort()
    return found


def _check_marks(text: str) -> Optional[str]:
    """CO-12 백틱, 줄머리 "$ ", 줄 맨 앞 #. CO-14의 good과 look에도 같이 쓴다."""
    if "`" in text:
        return "backtick_not_allowed"
    if _DOLLAR.search(text):
        return "shell_prompt_not_allowed"
    if _HASH_LINE.search(text):
        return "hash_line_not_allowed"
    return None


def _check_sentence(text: str, ctx: ValidateCtx) -> Optional[str]:
    """CO-12 goal, why, hint 문장."""
    bad = _check_marks(text)
    if bad:
        return bad

    allowed_tokens = _first_tokens(ctx.allowed_keys)
    known_tokens = _first_tokens(ctx.known_unit_keys) | allowed_tokens
    foreign = known_tokens - allowed_tokens
    hits = _token_positions(text, known_tokens)
    for _s, _e, tok in hits:
        if tok in foreign:
            return f"foreign_unit_token:{tok}"
    # 단위 첫 토큰 둘 이상이 연결 기호로 이어졌으면 조합 방법을 알려준 것이다.
    for (_s1, e1, _t1), (s2, _e2, _t2) in zip(hits, hits[1:]):
        if _CONNECTOR.search(text[e1:s2]):
            return "chained_units_not_allowed"
    return None


def _check_terms(terms: list[str], text: str, cfg: SubjectConfig) -> Optional[str]:
    """CO-14a 용어는 terms_max개 이하이고 각각 같은 응답의 문장 안에 글자 그대로 나와야 한다."""
    if len(terms) > cfg.limits.terms_max:
        return f"too_many_terms (max {cfg.limits.terms_max})"
    for t in terms:
        if not t.strip():
            return "empty:terms"
        if t not in text:
            return f"term_not_in_text:{t}"
    return None


def _check_arrival(data: dict[str, Any], cfg: SubjectConfig) -> Optional[str]:
    """CO-14e body만 줄바꿈을 허용한다. 백틱 검사는 하지 않는다(도착지 설명은 명령을 보여줘도 된다)."""
    lim = cfg.limits
    secs = data["sections"]
    if not 1 <= len(secs) <= lim.sections_max:
        return f"sections_count (need 1 to {lim.sections_max})"
    for sec in secs:
        title, body = sec["title"], sec["body"]
        if not title.strip() or "\n" in title or "\r" in title:
            return "bad:section_title"
        if len(title) > lim.section_title_chars:
            return f"too_long:section_title (max {lim.section_title_chars} chars)"
        if not body.strip():
            return "empty:section_body"
        if len(body) > lim.section_body_chars:
            return f"too_long:section_body (max {lim.section_body_chars} chars)"
    terms = data["terms"]
    if len(terms) > lim.arrival_terms_max:
        return f"too_many_terms (max {lim.arrival_terms_max})"
    text = data["summary"] + "\n" + "\n".join(sec["body"] for sec in secs)
    for t in terms:
        if not t.strip() or "\n" in t or len(t) > lim.term_chars:
            return f"bad:terms ({t[:10]})"
        if t not in text:
            return f"term_not_in_text:{t}"
    return None


def key_form(key: str) -> Optional[str]:
    """카드 키(IF-32)가 가리키는 형식. 오류 단위(err:)와 조합(combo:) 키는 None이다."""
    if key.startswith(("err:", "combo:")):
        return None
    for f in UNIT_FORMS:
        if f != FORM_DEFAULT and key.startswith(f + ":"):
            return f
    return FORM_DEFAULT


def _deny_hit(form: str, unit: str, deny: tuple[str, ...]) -> bool:
    """CO-15 공백으로 나눈 토큰이 deny_tokens와 같은가. sql은 대소문자를 가리지 않고 낱말 단위로 본다."""
    if form == "sql":
        words = {w.upper() for w in re.findall(r"\w+", unit)}
        return any(t.upper() in words for t in deny)
    return any(tok in deny for tok in unit.split())


def _check_meta(meta: dict[str, Any], cfg: SubjectConfig) -> Optional[str]:
    """IF-30 AI가 낸 단위 정보. source는 키트가 붙이므로 AI는 내지 않는다."""
    allowed = {"stars", "usage", "files", "predict"}
    for k in sorted(set(meta) - allowed):
        return f"extra_key:meta.{k}"
    stars = meta.get("stars")
    if isinstance(stars, bool) or stars not in STARS:
        return "bad:meta.stars"
    usage = meta.get("usage")
    if not isinstance(usage, str) or not usage.strip():
        return "bad:meta.usage"
    if "\n" in usage or "\r" in usage:
        return "newline_in:meta.usage"
    if len(usage) > meta_limit(cfg, "usage_chars"):
        return f"too_long:meta.usage (max {meta_limit(cfg, 'usage_chars')} chars)"
    files = meta.get("files")
    if not isinstance(files, list) or len(files) > FILES_MAX:
        return f"bad:meta.files (list of at most {FILES_MAX})"
    for f in files:
        if not isinstance(f, dict) or set(f) != {"path", "about"}:
            return "bad:meta.files"
        path, about = f["path"], f["about"]
        if not isinstance(path, str) or not isinstance(about, str) or not path.strip():
            return "bad:meta.files"
        if any(c in path + about for c in "\r\n"):
            return "newline_in:meta.files"
        if len(about) > meta_limit(cfg, "about_chars"):
            return f"too_long:meta.files.about (max {meta_limit(cfg, 'about_chars')} chars)"
    if not isinstance(meta.get("predict"), bool):
        return "bad:meta.predict"
    return None


def _check_unit(data: dict[str, Any], ctx: ValidateCtx) -> Optional[str]:
    """CO-11, CO-15, CO-16, CO-24, CO-25, CO-27."""
    cfg = ctx.cfg
    unit = data["unit"]
    form = data.get("form", FORM_DEFAULT)
    variant = data.get("variant", VARIANT_DEFAULT)
    if form not in UNIT_FORMS:
        return f"bad_form:{form}"
    if variant not in UNIT_VARIANTS:
        return f"bad_variant:{variant}"
    rule = cfg.rule_for(form)
    if rule is None:
        return f"form_not_allowed:{form}"
    # CO-15 단위 전체가 맞아야 한다. 과목 pattern에 ^와 $가 빠져도 일부만 맞는 단위를 통과시키지 않는다.
    if not re.fullmatch(rule.pattern, unit):
        return "unit_pattern_mismatch"
    if _deny_hit(form, unit, rule.deny_tokens):
        return "unit_deny_token"
    area = data["area"]
    if area not in cfg.area_ids():
        return f"unknown_area:{area}"
    # CO-27 오늘 수업이 있으면 영역 순서를 건너뛰어도 된다.
    if not ctx.topic_active and area != ctx.area_current:
        return f"area_mismatch (current area is {ctx.area_current})"
    key = form_unit_key(unit, form, variant)
    if key in ctx.verified_keys:
        return "unit_already_verified"

    # CO-25 오류 단위는 같은 형식의 verified 카드를 비튼 것이다.
    src = data.get("from")
    if variant == "error":
        if src is None:
            return "missing_key:from"
        src = normalize_unit(src)
        if src not in ctx.verified_keys:
            return "from_not_verified"
        if key_form(src) != form:
            return "from_form_mismatch"
        if src == form_unit_key(unit, form):
            return "error_unit_same_as_from"
    elif src is not None:
        return "from_only_for_error_variant"

    # CO-24 카탈로그에 없는 단위는 AI가 meta를 함께 낸다. 있으면 형식만 본다.
    meta = data.get("meta")
    if meta is None:
        if sel.meta_required(cfg, key):
            return "missing_key:meta"
    else:
        bad = _check_meta(meta, cfg)
        if bad:
            return bad
    if rule.exists_check and ctx.unit_exists is False:
        return "unit_not_found_on_vm"
    return None


def parse(role: AiRole, raw: str, ctx: ValidateCtx) -> Result:
    """AI 원문을 역할 규칙으로 판정한다. 통과하면 Ok(dict), 아니면 Reject(reason)."""
    cfg = ctx.cfg
    body, outside = _extract_json(raw)
    if body is None:
        return Reject("no_json_object")
    if outside > OUTSIDE_TEXT_MAX:
        return Reject(f"text_outside_json ({outside} chars, max {OUTSIDE_TEXT_MAX})")
    try:
        data = json.loads(body)
    except ValueError:
        return Reject("invalid_json")
    if not isinstance(data, dict):
        return Reject("json_not_object")

    # CO-9 필수 키, 타입, 남는 키
    schema = SCHEMAS[role]
    for key, kind in schema.items():
        if key not in data:
            return Reject(f"missing_key:{key}")
        if not _check_type(kind, data[key]):
            return Reject(f"wrong_type:{key}")
    optional = OPTIONAL.get(role, {})
    for key, kind in optional.items():
        if key in data and not _check_type(kind, data[key]):
            return Reject(f"wrong_type:{key}")
    extra = sorted(set(data) - set(schema) - set(optional))
    if extra:
        return Reject(f"extra_key:{extra[0]}")

    # CO-14d 요청(hint, giveup)으로 분류된 판정은 server가 버리므로 나머지 칸은 검사하지 않는다.
    # 버릴 칸 때문에 다시 생성하면 기다리는 시간과 사용량만 늘어난다.
    if role is AiRole.VERDICT and data["intent"] in INTENTS and data["intent"] != "explain":
        return Ok(data)

    # CO-10 줄바꿈과 상한
    for key in schema:
        if schema[key] == "sections":
            continue  # CO-14e에서 따로 본다
        v = data[key]
        items = v if isinstance(v, list) else [v]
        for item in items:
            if item is None:
                continue
            bad = _check_text(role, key, item, cfg)
            if bad:
                return Reject(bad)
            if (role, key) in _NON_EMPTY and not item.strip():
                return Reject(f"empty:{key}")

    for key in optional:
        if key in data and isinstance(data[key], str) and ("\n" in data[key] or "\r" in data[key]):
            return Reject(f"newline_in:{key}")

    if role is AiRole.UNIT:
        bad = _check_unit(data, ctx)
        if bad:
            return Reject(bad)
    elif role in (AiRole.GOAL, AiRole.WHY, AiRole.HINT):
        key = {AiRole.GOAL: "goal", AiRole.WHY: "question", AiRole.HINT: "hint"}[role]
        bad = _check_sentence(data[key], ctx)
        if bad:
            return Reject(bad)
        if role is AiRole.HINT:
            # CO-14a
            bad = _check_terms(data["terms"], data["hint"], cfg)
            if bad:
                return Reject(bad)
        if role is AiRole.GOAL:
            # CO-13
            uses = [normalize_unit(u) for u in data["uses"]]
            for u in uses:
                if u not in ctx.allowed_keys:
                    return Reject(f"uses_not_allowed:{u}")
            if len(set(uses)) < 2:
                return Reject("uses_needs_two_distinct")
    elif role is AiRole.VERDICT:
        # CO-14
        # CO-14d intent는 값의 종류만 본다. 어느 쪽이 맞는지는 고정 규칙 17번이 정한다.
        if data["intent"] not in INTENTS:
            return Reject(f"bad_intent:{data['intent']}")
        if data["verdict"] not in {v.value for v in Verdict}:
            return Reject(f"bad_verdict:{data['verdict']}")
        # CO-14 good은 언제나 있고 look은 correct일 때만 비어도 된다.
        if data["verdict"] != Verdict.CORRECT.value and (data["look"] is None or not data["look"].strip()):
            return Reject("empty:look")
        for key in ("good", "look"):
            text = data[key]
            if text is None:
                continue
            bad = _check_marks(text)
            if bad:
                return Reject(bad)
        # CO-14c look은 good을 되풀이하지 않고 이어지는 다음 걸음이어야 한다.
        if data["look"] and _repeats(data["good"], data["look"]):
            return Reject("look_repeats_good (continue from good with a new place to look, do not restate it)")
        # CO-14a
        joined = data["good"] + " " + (data["look"] or "")
        bad = _check_terms(data["terms"], joined, cfg)
        if bad:
            return Reject(bad)
    elif role is AiRole.ARRIVE:
        bad = _check_arrival(data, cfg)
        if bad:
            return Reject(bad)
    elif role is AiRole.TERM:
        # CO-14b 지금 단위가 용어 뜻에 그대로 들어가면 답이 새는 것이다.
        for cur in ctx.current_units:
            cur = cur.strip()
            if cur and re.search(r"(?<![\w-])" + re.escape(cur) + r"(?![\w-])", data["meaning"]):
                return Reject("meaning_contains_current_unit")
    return Ok(data)
