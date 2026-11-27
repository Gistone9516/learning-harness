"""공통 타입. SoT(_인터페이스계약.md) 3절과 4절의 enum과 dataclass를 한 곳에 둔다 (IF-3).

모든 dataclass는 frozen이고 목록은 tuple이다. 직렬화는 to_dict, from_dict로 하며
enum은 값 문자열 그대로 내보낸다.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Optional

SCHEMA = 1


class Phase(str, Enum):
    IDLE = "idle"
    WARMUP_PREDICT = "warmup_predict"
    WARMUP_RUN = "warmup_run"
    WARMUP_RESULT = "warmup_result"
    UNIT_RUN = "unit_run"
    UNIT_EXPLAIN = "unit_explain"
    COMBO_RUN = "combo_run"
    COMBO_EXPLAIN = "combo_explain"
    WHY_ANSWER = "why_answer"
    FINAL_RUN = "final_run"
    TRACK_DONE = "track_done"
    # SoT 9절. 단위 예측(IF-34)과 샌드박스(IF-36)
    UNIT_PREDICT = "unit_predict"
    SANDBOX = "sandbox"


class Verdict(str, Enum):
    CORRECT = "correct"
    PARTIAL = "partial"
    WRONG = "wrong"
    HOLD = "hold"


class CardStatus(str, Enum):
    PRESENTED = "presented"
    EXPLAINED = "explained"
    PARTIAL = "partial"
    VERIFIED = "verified"
    FAILED = "failed"
    HELD = "held"


class CardKind(str, Enum):
    UNIT = "unit"
    COMBO = "combo"


class Action(str, Enum):
    SUBMIT = "submit"
    HINT = "hint"
    DISPUTE = "dispute"
    NEXT = "next"
    GIVEUP = "giveup"
    REVEAL_CONFIRM = "reveal_confirm"
    RESET_VM = "reset_vm"
    # SoT 9절. 오늘 수업(IF-35)과 샌드박스 보기(IF-36)
    TOPIC = "topic"
    REVIEW = "review"


class Mode(str, Enum):
    """IF-28 화면 모드. 모드마다 CycleState를 따로 저장한다."""

    PRACTICE = "practice"
    SANDBOX = "sandbox"


class VmState(str, Enum):
    CONNECTING = "connecting"
    READY = "ready"
    DISCONNECTED = "disconnected"
    RESETTING = "resetting"
    RESET_FAILED = "reset_failed"
    ABSENT = "absent"


class AiRole(str, Enum):
    UNIT = "unit"
    VERDICT = "verdict"
    GOAL = "goal"
    WHY = "why"
    HINT = "hint"
    REVEAL = "reveal"
    ARRIVE = "arrive"
    CARD = "card"
    TERM = "term"


# 이벤트에서만 쓰는 값. Action에 없는 두 가지다.
EVENT_SYSTEM = "system"
EVENT_AI = "ai"
# 내부 이벤트. 도착지 설명 만들기와 힌트 단계 끝에서 온 힌트 요청 안내 (CO-4b, CO-4c)
EVENT_ARRIVE = "arrive"
EVENT_HINT_NOTICE = "hint_notice"

# 힌트 단계 (IF-10). 0은 미사용, 3은 정답 공개.
HINT_NONE = 0
HINT_LAST_HINT = 2
HINT_REVEALED = 3

CHALLENGE_KINDS = ("warmup", "unit", "combo", "why", "final")

# IF-29 단위 형식과 변형. 기본값은 지금 리눅스 과목의 모양(cmd, normal)이다.
UNIT_FORMS = ("cmd", "sql", "path", "script")
UNIT_VARIANTS = ("normal", "error")
FORM_DEFAULT = "cmd"
VARIANT_DEFAULT = "normal"
META_SOURCES = ("catalog", "ai")

# 단계 묶음 (core.md 2.1)
RUN_PHASES = frozenset({Phase.WARMUP_RUN, Phase.UNIT_RUN, Phase.COMBO_RUN})
JUDGED_PHASES = frozenset(
    {Phase.WARMUP_RESULT, Phase.UNIT_EXPLAIN, Phase.COMBO_EXPLAIN, Phase.WHY_ANSWER}
)


# ---------------------------------------------------------------- 시각, 카드 키


def parse_ts(ts: str) -> datetime:
    """ISO 문자열을 UTC datetime으로 바꾼다. 시간대가 없으면 UTC로 본다."""
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_unit(unit: str) -> str:
    """앞뒤 공백을 지우고 연속 공백을 하나로 줄인다 (IF-17)."""
    return re.sub(r"\s+", " ", unit.strip())


def unit_key(unit: str) -> str:
    return normalize_unit(unit)


def form_unit_key(unit: str, form: str = FORM_DEFAULT, variant: str = VARIANT_DEFAULT) -> str:
    """IF-32 형식과 변형을 담은 카드 키. cmd이고 normal이면 지금 키 그대로다."""
    key = normalize_unit(unit)
    if form != FORM_DEFAULT:
        key = f"{form}:{key}"
    if variant != VARIANT_DEFAULT:
        key = f"err:{key}"
    return key


def combo_key(uses: "list[str] | tuple[str, ...]") -> str:
    """조합 키는 combo: 뒤에 uses를 정렬해 +로 이은 문자열이다 (IF-17)."""
    return "combo:" + "+".join(sorted(uses))


def card_filename(key: str) -> str:
    """파일 이름은 키의 sha1 앞 12자리에 .md를 붙인다 (IF-17)."""
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12] + ".md"


# ---------------------------------------------------------------- 도우미




# ---------------------------------------------------------------- 데이터 타입


@dataclass(frozen=True)
class RunRecord:
    id: str
    cmd: str
    output: str
    truncated: bool
    exit: Optional[int]
    ts: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cmd": self.cmd,
            "output": self.output,
            "truncated": self.truncated,
            "exit": self.exit,
            "ts": self.ts,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "RunRecord":
        return cls(
            id=d["id"],
            cmd=d["cmd"],
            output=d["output"],
            truncated=bool(d["truncated"]),
            exit=d.get("exit"),
            ts=d["ts"],
        )


@dataclass(frozen=True)
class FileNote:
    """IF-30 관련 기본 파일이나 디렉터리와 그 한 줄 해설."""

    path: str
    about: str

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "about": self.about}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "FileNote":
        return cls(path=d["path"], about=d["about"])


@dataclass(frozen=True)
class UnitMeta:
    """IF-30 단위 정보. 카탈로그나 AI가 채운다."""

    stars: int
    usage: str
    files: tuple[FileNote, ...] = ()
    predict: bool = False
    source: str = "catalog"

    def __post_init__(self) -> None:
        if self.stars not in (1, 2, 3):
            raise ValueError(f"bad stars: {self.stars}")
        if self.source not in META_SOURCES:
            raise ValueError(f"bad meta source: {self.source}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "stars": self.stars,
            "usage": self.usage,
            "files": [f.to_dict() for f in self.files],
            "predict": self.predict,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "UnitMeta":
        return cls(
            stars=int(d["stars"]),
            usage=d["usage"],
            files=tuple(FileNote.from_dict(f) for f in d.get("files") or ()),
            predict=bool(d.get("predict", False)),
            source=d.get("source", "catalog"),
        )


@dataclass(frozen=True)
class Challenge:
    kind: str
    text: str
    card_key: Optional[str]
    area: str
    # 조합과 why 과제가 담는 조합의 단위 키. 그 밖에는 빈 튜플이다.
    uses: tuple[str, ...] = ()
    # IF-29 단위 형식과 변형, IF-30 단위 정보. 옛 기록에는 없고 기본값으로 읽는다.
    form: str = FORM_DEFAULT
    variant: str = VARIANT_DEFAULT
    meta: Optional[UnitMeta] = None

    def __post_init__(self) -> None:
        if self.kind not in CHALLENGE_KINDS:
            raise ValueError(f"bad challenge kind: {self.kind}")
        if self.form not in UNIT_FORMS:
            raise ValueError(f"bad unit form: {self.form}")
        if self.variant not in UNIT_VARIANTS:
            raise ValueError(f"bad unit variant: {self.variant}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "card_key": self.card_key,
            "area": self.area,
            "uses": list(self.uses),
            "form": self.form,
            "variant": self.variant,
            "meta": self.meta.to_dict() if self.meta else None,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Challenge":
        return cls(
            kind=d["kind"],
            text=d["text"],
            card_key=d.get("card_key"),
            area=d["area"],
            uses=tuple(d.get("uses", [])),
            form=d.get("form") or FORM_DEFAULT,
            variant=d.get("variant") or VARIANT_DEFAULT,
            meta=UnitMeta.from_dict(d["meta"]) if d.get("meta") else None,
        )


@dataclass(frozen=True)
class Topic:
    """IF-35 오늘 수업. date는 과목 timezone 기준 YYYY-MM-DD다."""

    text: str
    date: str

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "date": self.date}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Topic":
        return cls(text=d["text"], date=d["date"])


@dataclass(frozen=True)
class ClassMark:
    """IF-35 카드에 붙는 수업 날짜와 주제."""

    date: str
    topic: str

    def to_dict(self) -> dict[str, Any]:
        return {"date": self.date, "topic": self.topic}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ClassMark":
        return cls(date=d["date"], topic=d["topic"])


@dataclass(frozen=True)
class VerdictReply:
    """IF-13a 판정. 한 줄 note를 good, look, terms로 나눴다."""

    verdict: Verdict
    good: str
    look: Optional[str] = None
    terms: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "good": self.good,
            "look": self.look,
            "terms": list(self.terms),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "VerdictReply":
        # 옛 기록은 note 한 칸이다. good으로 옮기고 look과 terms는 비운다.
        if "good" not in d and "note" in d:
            return cls(verdict=Verdict(d["verdict"]), good=d["note"], look=None, terms=())
        return cls(
            verdict=Verdict(d["verdict"]),
            good=d["good"],
            look=d.get("look"),
            terms=tuple(d.get("terms") or ()),
        )


@dataclass(frozen=True)
class ArrivalSection:
    title: str
    body: str

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "body": self.body}


@dataclass(frozen=True)
class Arrival:
    """IF-13c 도착지 설명. 한 줄 요약은 바로 보이고 sections는 펼쳐야 보인다."""

    summary: str
    sections: tuple[ArrivalSection, ...] = ()
    terms: tuple[str, ...] = ()
    # IF-33 고정 칸. AI가 아니라 키트가 단위 정보(meta)에서 채운다.
    usage: Optional[str] = None
    files: tuple[FileNote, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "sections": [s.to_dict() for s in self.sections],
            "terms": list(self.terms),
            "usage": self.usage,
            "files": [f.to_dict() for f in self.files],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Arrival":
        return cls(
            summary=d["summary"],
            sections=tuple(ArrivalSection(s["title"], s["body"]) for s in d.get("sections", [])),
            terms=tuple(d.get("terms") or ()),
            usage=d.get("usage"),
            files=tuple(FileNote.from_dict(f) for f in d.get("files") or ()),
        )


@dataclass(frozen=True)
class AreaStatus:
    id: str
    label: str
    done: bool

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "done": self.done}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "AreaStatus":
        return cls(id=d["id"], label=d["label"], done=bool(d["done"]))


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "reason": self.reason}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "CheckResult":
        return cls(ok=bool(d["ok"]), reason=d.get("reason", ""))


@dataclass(frozen=True)
class AiMeta:
    role: str
    attempts: int
    ms: int
    fallback: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "attempts": self.attempts,
            "ms": self.ms,
            "fallback": self.fallback,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "AiMeta":
        return cls(
            role=d["role"], attempts=int(d["attempts"]), ms=int(d["ms"]), fallback=bool(d["fallback"])
        )


@dataclass(frozen=True)
class CycleState:
    schema: int
    subject: str
    config_hash: str
    seq: int
    phase: Phase
    challenge: Optional[Challenge]
    prediction: Optional[str]
    last_verdict: Optional[VerdictReply]
    notice: Optional[str]
    hint_rung: int
    hint_text: Optional[str]
    disputed: bool
    runs: tuple[RunRecord, ...]
    areas: tuple[AreaStatus, ...]
    area_current: str
    busy: bool
    fallback: Optional[str]
    vm: VmState
    # IF-13 힌트 문장 안에서 누를 수 있는 용어
    hint_terms: tuple[str, ...] = ()
    # IF-13c 이번 과제의 도착지 설명. 새 과제가 제시되면 null (CO-3)
    arrival: Optional[Arrival] = None
    # SoT 9절. 모드(IF-28), 오늘 수업(IF-35), 지도에서 열어 본 경로(IF-37)
    mode: Mode = Mode.PRACTICE
    topic: Optional[Topic] = None
    dirs_seen: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "subject": self.subject,
            "config_hash": self.config_hash,
            "seq": self.seq,
            "phase": self.phase.value,
            "challenge": self.challenge.to_dict() if self.challenge else None,
            "prediction": self.prediction,
            "last_verdict": self.last_verdict.to_dict() if self.last_verdict else None,
            "arrival": self.arrival.to_dict() if self.arrival else None,
            "notice": self.notice,
            "hint_rung": self.hint_rung,
            "hint_text": self.hint_text,
            "hint_terms": list(self.hint_terms),
            "disputed": self.disputed,
            "runs": [r.to_dict() for r in self.runs],
            "areas": [a.to_dict() for a in self.areas],
            "area_current": self.area_current,
            "busy": self.busy,
            "fallback": self.fallback,
            "vm": self.vm.value,
            "mode": self.mode.value,
            "topic": self.topic.to_dict() if self.topic else None,
            "dirs_seen": list(self.dirs_seen),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "CycleState":
        ch = d.get("challenge")
        lv = d.get("last_verdict")
        rung = int(d.get("hint_rung", 0))
        if not 0 <= rung <= HINT_REVEALED:
            raise ValueError(f"bad hint_rung: {rung}")
        return cls(
            schema=int(d.get("schema", SCHEMA)),
            subject=d["subject"],
            config_hash=d["config_hash"],
            seq=int(d["seq"]),
            phase=Phase(d["phase"]),
            challenge=Challenge.from_dict(ch) if ch else None,
            prediction=d.get("prediction"),
            last_verdict=VerdictReply.from_dict(lv) if lv else None,
            arrival=Arrival.from_dict(d["arrival"]) if d.get("arrival") else None,
            notice=d.get("notice"),
            hint_rung=rung,
            hint_text=d.get("hint_text"),
            hint_terms=tuple(d.get("hint_terms") or ()),
            disputed=bool(d.get("disputed", False)),
            runs=tuple(RunRecord.from_dict(r) for r in d.get("runs", [])),
            areas=tuple(AreaStatus.from_dict(a) for a in d.get("areas", [])),
            area_current=d["area_current"],
            # busy는 저장하지 않는다. 읽을 때 항상 거짓이다.
            busy=False,
            fallback=d.get("fallback"),
            vm=VmState(d.get("vm", VmState.ABSENT.value)),
            mode=Mode(d.get("mode") or Mode.PRACTICE.value),
            topic=Topic.from_dict(d["topic"]) if d.get("topic") else None,
            dirs_seen=tuple(d.get("dirs_seen") or ()),
        )


@dataclass(frozen=True)
class TurnRecord:
    schema: int
    seq: int
    ts: str
    subject: str
    phase_before: Phase
    phase_after: Phase
    action: str  # Action 값, "system", "arrive"
    challenge: Optional[Challenge]
    learner_text: Optional[str]
    runs: tuple[RunRecord, ...]
    verdict: Optional[VerdictReply]
    verdict_before: Optional[VerdictReply]
    hint_rung: int
    hint_text: Optional[str]
    disputed: bool
    prediction: Optional[str]
    check: Optional[CheckResult]
    ai: tuple[AiMeta, ...]
    # 힌트 문장 안의 누를 수 있는 용어. 옛 기록에는 없다.
    hint_terms: tuple[str, ...] = ()
    # 이 턴이 끝났을 때의 도착지 설명. 옛 기록에는 없다 (ME-3a가 되살릴 때 쓴다).
    arrival: Optional[Arrival] = None
    # IF-28 이 턴이 난 모드. 옛 기록은 practice다.
    mode: Mode = Mode.PRACTICE

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "seq": self.seq,
            "ts": self.ts,
            "subject": self.subject,
            "phase_before": self.phase_before.value,
            "phase_after": self.phase_after.value,
            "action": self.action,
            "challenge": self.challenge.to_dict() if self.challenge else None,
            "learner_text": self.learner_text,
            "runs": [r.to_dict() for r in self.runs],
            "verdict": self.verdict.to_dict() if self.verdict else None,
            "verdict_before": self.verdict_before.to_dict() if self.verdict_before else None,
            "hint_rung": self.hint_rung,
            "hint_text": self.hint_text,
            "hint_terms": list(self.hint_terms),
            "disputed": self.disputed,
            "prediction": self.prediction,
            "arrival": self.arrival.to_dict() if self.arrival else None,
            "check": self.check.to_dict() if self.check else None,
            "ai": [a.to_dict() for a in self.ai],
            "mode": self.mode.value,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "TurnRecord":
        action = d["action"]
        if action not in (EVENT_SYSTEM, EVENT_ARRIVE):
            action = Action(action).value
        ch, v, vb, ck = d.get("challenge"), d.get("verdict"), d.get("verdict_before"), d.get("check")
        return cls(
            schema=int(d.get("schema", SCHEMA)),
            seq=int(d["seq"]),
            ts=d["ts"],
            subject=d["subject"],
            phase_before=Phase(d["phase_before"]),
            phase_after=Phase(d["phase_after"]),
            action=action,
            challenge=Challenge.from_dict(ch) if ch else None,
            learner_text=d.get("learner_text"),
            runs=tuple(RunRecord.from_dict(r) for r in d.get("runs", [])),
            verdict=VerdictReply.from_dict(v) if v else None,
            verdict_before=VerdictReply.from_dict(vb) if vb else None,
            hint_rung=int(d.get("hint_rung", 0)),
            hint_text=d.get("hint_text"),
            hint_terms=tuple(d.get("hint_terms") or ()),
            disputed=bool(d.get("disputed", False)),
            prediction=d.get("prediction"),
            arrival=Arrival.from_dict(d["arrival"]) if d.get("arrival") else None,
            check=CheckResult.from_dict(ck) if ck else None,
            ai=tuple(AiMeta.from_dict(a) for a in d.get("ai", [])),
            mode=Mode(d.get("mode") or Mode.PRACTICE.value),
        )


@dataclass(frozen=True)
class Card:
    key: str
    kind: CardKind
    area: str
    status: CardStatus
    first_seen: str
    last_seen: str
    last_verified: Optional[str]
    fails: int
    neighbors: tuple[str, ...]
    gist: Optional[str]
    missing: tuple[str, ...]
    # ME-26 형식, 변형, 수업 표시. 옛 카드는 cmd, normal, 빈 목록이다.
    form: str = FORM_DEFAULT
    variant: str = VARIANT_DEFAULT
    classes: tuple[ClassMark, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind.value,
            "area": self.area,
            "status": self.status.value,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "last_verified": self.last_verified,
            "fails": self.fails,
            "neighbors": list(self.neighbors),
            "gist": self.gist,
            "missing": list(self.missing),
            "form": self.form,
            "variant": self.variant,
            "classes": [c.to_dict() for c in self.classes],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Card":
        return cls(
            key=d["key"],
            kind=CardKind(d["kind"]),
            area=d["area"],
            status=CardStatus(d["status"]),
            first_seen=d["first_seen"],
            last_seen=d["last_seen"],
            last_verified=d.get("last_verified"),
            fails=int(d.get("fails", 0)),
            neighbors=tuple(d.get("neighbors", [])),
            gist=d.get("gist"),
            missing=tuple(d.get("missing", [])),
            form=d.get("form") or FORM_DEFAULT,
            variant=d.get("variant") or VARIANT_DEFAULT,
            classes=tuple(ClassMark.from_dict(c) for c in d.get("classes") or ()),
        )


@dataclass(frozen=True)
class CardView:
    """memory가 넘기는 읽기 전용 카드 목록."""

    cards: tuple[Card, ...] = ()

    def by_key(self, key: str) -> Optional[Card]:
        for c in self.cards:
            if c.key == key:
                return c
        return None


# ---------------------------------------------------------------- 과목 config


@dataclass(frozen=True)
class AreaDef:
    id: str
    label: str


@dataclass(frozen=True)
class AiConfig:
    model_turn: str
    model_background: str
    effort_turn: str
    effort_background: str
    max_attempts: int
    timeout_s: int


@dataclass(frozen=True)
class LimitsConfig:
    unit_chars: int
    good_chars: int
    look_chars: int
    term_chars: int
    terms_max: int
    meaning_chars: int
    goal_chars: int
    question_chars: int
    hint_chars: int
    answer_chars: int
    gist_chars: int
    missing_chars: int
    learner_chars: int
    summary_chars: int
    section_title_chars: int
    section_body_chars: int
    sections_max: int
    arrival_terms_max: int


@dataclass(frozen=True)
class RunsConfig:
    keep: int
    head_lines: int
    tail_lines: int
    max_chars: int
    line_chars: int
    buffer_chars: int


@dataclass(frozen=True)
class UnitRule:
    pattern: str
    deny_tokens: tuple[str, ...]
    exists_check: bool


@dataclass(frozen=True)
class CatalogEntry:
    """IF-31 단위 카탈로그 한 줄. config/catalog.json에서 읽으며 config_hash에 넣지 않는다."""

    unit: str
    form: str
    area: str
    stars: int
    usage: str
    files: tuple[FileNote, ...] = ()
    predict: bool = False

    def key(self) -> str:
        return form_unit_key(self.unit, self.form)

    def meta(self) -> UnitMeta:
        return UnitMeta(stars=self.stars, usage=self.usage, files=self.files, predict=self.predict, source="catalog")


@dataclass(frozen=True)
class DirNode:
    """IF-37 디렉터리 지도의 경로 하나."""

    path: str
    label: str


@dataclass(frozen=True)
class SubjectConfig:
    units_per_combo: int
    combos_per_area: int
    warmup_gap_hours: float
    review_age_days: int
    ai: AiConfig
    limits: LimitsConfig
    runs: RunsConfig
    persona: str
    language: str
    timezone: str
    areas: tuple[AreaDef, ...]
    final_task: Mapping[str, Any]
    unit_rule: UnitRule
    prompts: Mapping[str, str]
    vm: Mapping[str, Any]
    memory_floor: float
    memory_band: float
    config_hash: str
    # 병합이 끝난 원본 전체. 해시와 직렬화의 기준이다.
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False)
    # SoT 9절. 과목 경로(IF-27), 형식별 단위 규칙(CO-24), 디렉터리 지도(IF-37)
    path: str = ""
    unit_rules: Mapping[str, UnitRule] = field(default_factory=dict, compare=False)
    dir_map: tuple[DirNode, ...] = ()
    # IF-31 카탈로그. subject.json이 아니라 catalog.json에서 오며 해시에 넣지 않는다.
    catalog: tuple[CatalogEntry, ...] = field(default=(), compare=False)

    def rule_for(self, form: str) -> Optional[UnitRule]:
        """CO-24 형식의 단위 규칙. cmd는 unit_rules에 없으면 unit_rule이다. 허용되지 않은 형식이면 None."""
        if form in self.unit_rules:
            return self.unit_rules[form]
        return self.unit_rule if form == FORM_DEFAULT else None

    def catalog_entry(self, key: str) -> Optional[CatalogEntry]:
        for e in self.catalog:
            if e.key() == key:
                return e
        return None

    def area_ids(self) -> tuple[str, ...]:
        return tuple(a.id for a in self.areas)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.raw)


# ---------------------------------------------------------------- 단계 입출력


@dataclass(frozen=True)
class Event:
    """action은 Action 값, "system", "ai" 중 하나다.

    action이 "ai"일 때 ai는 {role, result, origin, attempts, ms, fallback} 이고
    origin은 이 결과를 낳은 원래 행동이다. 최종 과제 검사 결과는 check로 넘긴다.
    text는 원래 행동의 학습자 원문이다.
    """

    action: str
    text: Optional[str] = None
    ai: Optional[Mapping[str, Any]] = None
    check: Optional[CheckResult] = None


@dataclass(frozen=True)
class StepCtx:
    now: str
    cfg: SubjectConfig
    cards: CardView
    vm_ready: bool


@dataclass(frozen=True)
class StepResult:
    state: CycleState
    need_ai: Optional[AiRole] = None
    need_check: bool = False
    record: Optional[TurnRecord] = None
    error: Optional[str] = None
