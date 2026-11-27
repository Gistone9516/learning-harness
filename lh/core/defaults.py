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
    FORM_DEFAULT,
    UNIT_FORMS,
    AiConfig,
    AiRole,
    AreaDef,
    CatalogEntry,
    DirNode,
    FileNote,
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

# SoT 9절 확장 항목의 기본값. 해시가 바뀌지 않게 DEFAULTS 밖에 둔다. 그래서 확장 항목을 쓰지 않는
# 과목(리눅스)은 config_hash가 그대로다. 과목이 직접 쓴 값은 병합 결과에 들어가 해시에도 든다.
PATH_PATTERN = r"[a-z0-9-]{1,24}"  # IF-27
EXTRA_LIMITS: dict[str, int] = {"usage_chars": 160, "about_chars": 80}  # IF-30 단위 정보 글자 상한
TOPIC_MAX_CHARS = 60  # IF-35
FILES_MAX = 3  # IF-30
STARS = (1, 2, 3)  # IF-30

# CO-24 형식별 단위 규칙의 기본값. cmd는 과목의 unit_rule을 기본으로 삼으므로 여기에 없다.
FORM_RULE_DEFAULTS: dict[str, dict[str, Any]] = {
    "sql": {"pattern": "^[ -~]+$", "deny_tokens": ["DROP", "TRUNCATE", "GRANT"], "exists_check": False},
    "path": {"pattern": "^/[ -~]*$", "deny_tokens": [], "exists_check": True},
    "script": {"pattern": "^[ -~]+$", "deny_tokens": [], "exists_check": True},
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


def _rule(m: Mapping[str, Any], where: str) -> UnitRule:
    """단위 규칙 한 벌(pattern, deny_tokens, exists_check)을 검사해 만든다."""
    pattern = _str(m, "pattern", where)
    try:
        re.compile(pattern)
    except re.error as e:
        raise ConfigError(f"{where}pattern is not a valid regex: {e}") from e
    deny = m.get("deny_tokens")
    if not isinstance(deny, list) or not all(isinstance(t, str) for t in deny):
        raise ConfigError(f"{where}deny_tokens must be a string list")
    exists_check = m.get("exists_check")
    if not isinstance(exists_check, bool):
        raise ConfigError(f"{where}exists_check must be a boolean")
    return UnitRule(pattern=pattern, deny_tokens=tuple(deny), exists_check=exists_check)


def _unit_rules(raw_rules: Any, base: UnitRule) -> dict[str, UnitRule]:
    """CO-24 형식별 규칙. 적힌 필드만 기본값 위에 덮는다. cmd는 unit_rule이 기본이다."""
    if not isinstance(raw_rules, Mapping):
        raise ConfigError("unit_rules must be an object")
    out: dict[str, UnitRule] = {}
    for form, over in raw_rules.items():
        if form not in UNIT_FORMS:
            raise ConfigError(f"unit_rules: unknown form {form}")
        if not isinstance(over, Mapping):
            raise ConfigError(f"unit_rules.{form} must be an object")
        if form == FORM_DEFAULT:
            default = {"pattern": base.pattern, "deny_tokens": list(base.deny_tokens), "exists_check": base.exists_check}
        else:
            default = FORM_RULE_DEFAULTS[form]
        out[form] = _rule(_merge(default, over), f"unit_rules.{form}.")
    return out


def _path(value: Any) -> str:
    """IF-27 과목 경로. 비어 있으면 server가 폴더 이름으로 채운다."""
    if not isinstance(value, str) or (value and not re.fullmatch(PATH_PATTERN, value)):
        raise ConfigError(f"path must match {PATH_PATTERN} or be empty")
    return value


def _dir_map(raw_map: Any) -> tuple[DirNode, ...]:
    if not isinstance(raw_map, list):
        raise ConfigError("dir_map must be a list")
    out: list[DirNode] = []
    seen: set[str] = set()
    for d in raw_map:
        if not isinstance(d, Mapping) or not isinstance(d.get("path"), str) or not d["path"].strip():
            raise ConfigError("dir_map items need a string path")
        if not isinstance(d.get("label"), str):
            raise ConfigError("dir_map items need a string label")
        if d["path"] in seen:
            raise ConfigError(f"duplicate dir_map path: {d['path']}")
        seen.add(d["path"])
        out.append(DirNode(path=d["path"], label=d["label"]))
    return tuple(out)


def meta_limit(cfg: SubjectConfig, key: str) -> int:
    """IF-30 단위 정보 글자 상한(usage_chars, about_chars). LimitsConfig 밖에 있어 병합된 원본에서 읽는다."""
    return int(cfg.raw.get("limits", {}).get(key, EXTRA_LIMITS[key]))


def parse_catalog(raw_list: Any, cfg: SubjectConfig) -> tuple[CatalogEntry, ...]:
    """IF-31 catalog.json의 목록을 검사해 CatalogEntry로 바꾼다. 잘못된 항목이 있으면 ValueError.

    카탈로그는 config_hash에 들지 않으므로 cfg에는 dataclasses.replace(cfg, catalog=...)로 붙인다.
    """
    if not isinstance(raw_list, list):
        raise ValueError("catalog must be a list")
    out: list[CatalogEntry] = []
    seen: set[str] = set()
    for i, e in enumerate(raw_list):
        where = f"catalog[{i}]"
        if not isinstance(e, Mapping):
            raise ValueError(f"{where} must be an object")
        unit, form, area = e.get("unit"), e.get("form", FORM_DEFAULT), e.get("area")
        if not isinstance(unit, str) or not unit.strip() or "\n" in unit:
            raise ValueError(f"{where}.unit must be a one-line string")
        if form not in UNIT_FORMS or cfg.rule_for(form) is None:
            raise ValueError(f"{where}.form not allowed for this subject: {form}")
        if area not in cfg.area_ids():
            raise ValueError(f"{where}.area unknown: {area}")
        stars = e.get("stars")
        if isinstance(stars, bool) or stars not in STARS:
            raise ValueError(f"{where}.stars must be 1, 2 or 3")
        usage = e.get("usage")
        if not isinstance(usage, str) or not usage.strip() or len(usage) > meta_limit(cfg, "usage_chars"):
            raise ValueError(f"{where}.usage must be a non-empty string within the limit")
        files = e.get("files", [])
        if not isinstance(files, list) or len(files) > FILES_MAX:
            raise ValueError(f"{where}.files must be a list of at most {FILES_MAX}")
        notes: list[FileNote] = []
        for f in files:
            if (
                not isinstance(f, Mapping)
                or not isinstance(f.get("path"), str)
                or not f["path"].strip()
                or not isinstance(f.get("about"), str)
                or len(f["about"]) > meta_limit(cfg, "about_chars")
            ):
                raise ValueError(f"{where}.files items need path and about within the limit")
            notes.append(FileNote(path=f["path"], about=f["about"]))
        predict = e.get("predict", False)
        if not isinstance(predict, bool):
            raise ValueError(f"{where}.predict must be a boolean")
        entry = CatalogEntry(
            unit=unit, form=form, area=area, stars=stars, usage=usage, files=tuple(notes), predict=predict
        )
        if entry.key() in seen:
            raise ValueError(f"{where} duplicates {entry.key()}")
        seen.add(entry.key())
        out.append(entry)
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

    unit_rule = _rule(merged["unit_rule"], "unit_rule.")
    unit_rules = _unit_rules(merged.get("unit_rules", {}), unit_rule)
    path = _path(merged.get("path", ""))
    dir_map = _dir_map(merged.get("dir_map", []))
    for key in EXTRA_LIMITS:
        if key in lim_m:
            _pos_int(lim_m, key, "limits.")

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
        unit_rule=unit_rule,
        prompts=dict(prompts),
        vm=merged["vm"],
        memory_floor=float(mem["floor"]),
        memory_band=float(mem["band"]),
        config_hash=compute_config_hash(merged),
        raw=merged,
        path=path,
        unit_rules=unit_rules,
        dir_map=dir_map,
    )
