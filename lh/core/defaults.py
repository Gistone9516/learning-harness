"""키트 기본값(IF-18..IF-22)과 과목 config 병합, 검증, 해시.

키트 코드가 기본 수치를 두는 곳은 이 파일 하나뿐이다.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any, Mapping

from .types import (
    AiConfig,
    AiRole,
    AreaDef,
    LimitsConfig,
    RunsConfig,
    SubjectConfig,
    UnitRule,
)

# VM-11 기준 자료의 길이 상한과 구획 수, SV-10 시간 제한(초). 과목이 바꾸지 않는 키트 상수다.
REFERENCE_MAX_CHARS = 2500
REFERENCE_SECTIONS = 3
REFERENCE_TIMEOUT_S = 3.0

# 역할별 문구 키. fallback은 역할이 아니라 AI 실패 때의 안내 문구다.
PROMPT_KEYS = tuple(r.value for r in AiRole) + ("fallback",)

DEFAULTS: dict[str, Any] = {
    # IF-18
    "units_per_combo": 2,
    "combos_per_area": 2,
    "warmup_gap_hours": 6,
    "review_age_days": 7,
    # IF-19
    "ai": {
        "model_turn": "sonnet",
        "model_background": "sonnet",
        "effort_turn": "low",
        "effort_background": "low",
        "max_attempts": 3,
        "timeout_s": 60,
    },
    # IF-20
    "limits": {
        "unit_chars": 120,
        "good_chars": 60,
        "look_chars": 60,
        "term_chars": 24,
        "terms_max": 3,
        "meaning_chars": 80,
        "summary_chars": 120,
        "section_title_chars": 20,
        "section_body_chars": 400,
        "sections_max": 4,
        "arrival_terms_max": 5,
        "goal_chars": 160,
        "question_chars": 160,
        "hint_chars": 120,
        "answer_chars": 160,
        "gist_chars": 300,
        "missing_chars": 120,
        "learner_chars": 1500,
    },
    # IF-21
    "runs": {
        "keep": 3,
        "head_lines": 40,
        "tail_lines": 20,
        "max_chars": 6000,
        "line_chars": 500,
        "buffer_chars": 200000,
    },
    # IF-22. 명세에 기본값이 없는 항목은 과목 정보를 가정하지 않는 중립값이다.
    "persona": "",
    "language": "ko",
    "timezone": "Asia/Seoul",
    "final_task": {},
    "unit_rule": {"pattern": "^[^\\n]+$", "deny_tokens": [], "exists_check": False},
    "prompts": {k: "" for k in PROMPT_KEYS},
    "vm": {},
    "memory": {"floor": 0.70, "band": 0.08},
}


class ConfigError(ValueError):
    """과목 config가 쓸 수 없는 모양일 때 던진다 (CO-0)."""


def _merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    """객체는 키별로 합치고 그 밖의 값(배열 포함)은 덮어쓴다."""
    out = copy.deepcopy(dict(base))
    for k, v in over.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def compute_config_hash(merged: Mapping[str, Any]) -> str:
    """병합된 config의 정렬된 JSON을 sha256으로 해시하고 앞 16자리를 쓴다."""
    blob = json.dumps(merged, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _pos_int(m: Mapping[str, Any], key: str, where: str) -> int:
    v = m.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise ConfigError(f"{where}{key} must be a positive integer")
    return v


def _str(m: Mapping[str, Any], key: str, where: str) -> str:
    v = m.get(key)
    if not isinstance(v, str):
        raise ConfigError(f"{where}{key} must be a string")
    return v


def _areas(raw_areas: Any) -> tuple[AreaDef, ...]:
    if not isinstance(raw_areas, list) or not raw_areas:
        raise ConfigError("areas must be a non-empty list")
    out: list[AreaDef] = []
    seen: set[str] = set()
    for a in raw_areas:
        if not isinstance(a, Mapping):
            raise ConfigError("areas items must be objects")
        aid, label = a.get("id"), a.get("label")
        if not isinstance(aid, str) or not aid or not isinstance(label, str):
            raise ConfigError("areas items need string id and label")
        if aid in seen:
            raise ConfigError(f"duplicate area id: {aid}")
        seen.add(aid)
        out.append(AreaDef(id=aid, label=label))
    return tuple(out)


def load_config(raw: Mapping[str, Any]) -> SubjectConfig:
    """과목 config 원본을 기본값과 병합하고 검증한다. 잘못되면 ConfigError (CO-0)."""
    if not isinstance(raw, Mapping):
        raise ConfigError("config must be an object")
    merged = _merge(DEFAULTS, raw)
    areas = _areas(merged.get("areas"))

    for key in ("units_per_combo", "combos_per_area", "review_age_days"):
        _pos_int(merged, key, "")
    gap = merged["warmup_gap_hours"]
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or gap < 0:
        raise ConfigError("warmup_gap_hours must be a non-negative number")

    ai_m, lim_m, run_m = merged["ai"], merged["limits"], merged["runs"]
    ai = AiConfig(
        model_turn=_str(ai_m, "model_turn", "ai."),
        model_background=_str(ai_m, "model_background", "ai."),
        effort_turn=_str(ai_m, "effort_turn", "ai."),
        effort_background=_str(ai_m, "effort_background", "ai."),
        max_attempts=_pos_int(ai_m, "max_attempts", "ai."),
        timeout_s=_pos_int(ai_m, "timeout_s", "ai."),
    )
    limits = LimitsConfig(**{k: _pos_int(lim_m, k, "limits.") for k in DEFAULTS["limits"]})
    runs = RunsConfig(**{k: _pos_int(run_m, k, "runs.") for k in DEFAULTS["runs"]})

    ur = merged["unit_rule"]
    pattern = _str(ur, "pattern", "unit_rule.")
    try:
        re.compile(pattern)
    except re.error as e:
        raise ConfigError(f"unit_rule.pattern is not a valid regex: {e}") from e
    deny = ur.get("deny_tokens")
    if not isinstance(deny, list) or not all(isinstance(t, str) for t in deny):
        raise ConfigError("unit_rule.deny_tokens must be a string list")
    exists_check = ur.get("exists_check")
    if not isinstance(exists_check, bool):
        raise ConfigError("unit_rule.exists_check must be a boolean")

    prompts = merged["prompts"]
    if not isinstance(prompts, Mapping) or not all(isinstance(v, str) for v in prompts.values()):
        raise ConfigError("prompts must map names to strings")

    mem = merged["memory"]
    for key in ("floor", "band"):
        if isinstance(mem.get(key), bool) or not isinstance(mem.get(key), (int, float)):
            raise ConfigError(f"memory.{key} must be a number")

    for key in ("persona", "language", "timezone"):
        _str(merged, key, "")
    for key in ("final_task", "vm"):
        if not isinstance(merged[key], Mapping):
            raise ConfigError(f"{key} must be an object")

    return SubjectConfig(
        units_per_combo=merged["units_per_combo"],
        combos_per_area=merged["combos_per_area"],
        warmup_gap_hours=gap,
        review_age_days=merged["review_age_days"],
        ai=ai,
        limits=limits,
        runs=runs,
        persona=merged["persona"],
        language=merged["language"],
        timezone=merged["timezone"],
        areas=areas,
        final_task=merged["final_task"],
        unit_rule=UnitRule(pattern=pattern, deny_tokens=tuple(deny), exists_check=exists_check),
        prompts=dict(prompts),
        vm=merged["vm"],
        memory_floor=float(mem["floor"]),
        memory_band=float(mem["band"]),
        config_hash=compute_config_hash(merged),
        raw=merged,
    )
