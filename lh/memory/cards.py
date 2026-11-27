"""카드 읽기, 쓰기, 결정적 머리 필드 계산 (ME-4..ME-7, ME-22).

머리 필드(status, fails, neighbors 등)는 턴 로그에서만 계산한다 (derive_cards).
gist와 missing은 배경 작업(writer)이 채우므로 계산에서는 비워 두고, 파일에 이미 있으면 보존한다.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field, replace
from typing import Iterable, Optional

from lh.core.types import (
    FORM_DEFAULT,
    SCHEMA,
    UNIT_FORMS,
    UNIT_VARIANTS,
    VARIANT_DEFAULT,
    Action,
    Card,
    CardKind,
    CardStatus,
    CardView,
    ClassMark,
    Mode,
    TurnRecord,
    Verdict,
)

from .atomic import write as atomic_write
from .paths import StatePaths
from .timeutil import local_date

log = logging.getLogger("lh.memory.cards")

_WHY = "why"
_COMBO_KINDS = ("combo", _WHY)
# status를 정하는 과제 종류. why는 뺀다 (CO-5a).
_STATUS_KINDS = ("warmup", "unit", "combo")


class CardCorrupt(ValueError):
    """카드 파일을 읽을 수 없을 때."""


# ---------------------------------------------------------------- ME-5 머리 필드 계산


@dataclass
class _Acc:
    key: str
    kind: CardKind
    area: str
    first_seen: str
    last_seen: str
    status: CardStatus = CardStatus.PRESENTED
    wrongs: int = 0
    reveals: int = 0
    verified_at: list[str] = field(default_factory=list)
    uses: tuple[str, ...] = ()
    form: str = FORM_DEFAULT
    variant: str = VARIANT_DEFAULT
    classes: list[ClassMark] = field(default_factory=list)


def _apply_verdict(acc: _Acc, rec: TurnRecord) -> None:
    before = rec.verdict_before.verdict if rec.verdict_before else None
    # 이의 재판정은 원래 판정을 대신한다 (CO-5b). 원래 판정이 남긴 흔적을 먼저 되돌린다.
    if before is Verdict.WRONG:
        acc.wrongs -= 1
    elif before is Verdict.CORRECT and acc.verified_at:
        acc.verified_at.pop()
    v = rec.verdict.verdict if rec.verdict else None
    if v is None:
        return
    if v is Verdict.CORRECT:
        acc.status = CardStatus.VERIFIED
        acc.verified_at.append(rec.ts)
    elif v is Verdict.PARTIAL:
        acc.status = CardStatus.PARTIAL
    elif v is Verdict.WRONG:
        acc.wrongs += 1
        acc.status = CardStatus.FAILED if acc.wrongs >= 2 else CardStatus.EXPLAINED
    else:
        acc.status = CardStatus.HELD


def derive_cards(records: Iterable[TurnRecord], tz: str = "UTC") -> dict[str, Card]:
    """ME-5 턴 기록에서 카드 머리 필드를 계산한다. 파일을 읽지 않는 순수 함수다.

    ME-26 오늘 수업(topic 행동)이 켜진 날 practice에서 다룬 카드에는 classes가 붙는다. 날짜는 tz 기준이다.
    topic 기록은 과제를 제시하거나 판정하지 않으므로 카드를 만들거나 바꾸지 않는다.

    정답 공개는 action이 reveal_confirm이나 giveup인 기록이다 (hint_rung 3).
    도착지 설명을 만든 arrive 기록은 판정이 없어 카드 상태를 바꾸지 않는다 (CO-4b). 그 다음 next 기록은
    hint_rung가 0으로 돌아가므로 공개로 세지 않는다.
    """
    accs: dict[str, _Acc] = {}
    topic: Optional[ClassMark] = None
    for rec in records:
        if rec.mode is Mode.PRACTICE and rec.action == Action.TOPIC.value:
            text = (rec.learner_text or "").strip()
            topic = ClassMark(local_date(rec.ts, tz), text) if text else None
            continue
        ch = rec.challenge
        if ch is None or ch.card_key is None:
            continue
        acc = accs.get(ch.card_key)
        if acc is None:
            kind = CardKind.COMBO if ch.kind in _COMBO_KINDS else CardKind.UNIT
            acc = accs[ch.card_key] = _Acc(
                ch.card_key, kind, ch.area, rec.ts, rec.ts, form=ch.form, variant=ch.variant
            )
        acc.last_seen = rec.ts
        if rec.mode is Mode.PRACTICE and topic is not None and topic.date == local_date(rec.ts, tz):
            if topic not in acc.classes:
                acc.classes.append(topic)
        if ch.kind in _COMBO_KINDS and ch.uses:
            acc.uses = tuple(sorted(ch.uses))
        if ch.kind not in _STATUS_KINDS:
            continue  # why 판정은 status와 fails를 바꾸지 않는다
        if rec.action in (Action.REVEAL_CONFIRM.value, Action.GIVEUP.value):
            acc.reveals += 1
            acc.status = CardStatus.FAILED
        _apply_verdict(acc, rec)

    combos = [a for a in accs.values() if a.kind is CardKind.COMBO and a.uses]
    out: dict[str, Card] = {}
    for key, a in accs.items():
        if a.kind is CardKind.COMBO:
            neighbors = a.uses
        else:
            neighbors = tuple(
                sorted({u for c in combos if key in c.uses for u in c.uses if u != key})
            )
        out[key] = Card(
            key=key,
            kind=a.kind,
            area=a.area,
            status=a.status,
            first_seen=a.first_seen,
            last_seen=a.last_seen,
            last_verified=a.verified_at[-1] if a.verified_at else None,
            fails=a.wrongs + a.reveals,
            neighbors=neighbors,
            gist=None,
            missing=(),
            form=a.form,
            variant=a.variant,
            classes=tuple(a.classes),
        )
    return out


# ---------------------------------------------------------------- 파일 형식 (3.1)


@dataclass(frozen=True)
class CardFile:
    card: Card
    schema: int

    @property
    def read_only(self) -> bool:
        """ME-6 키트가 아는 것보다 높은 schema는 읽기 전용이다."""
        return self.schema > SCHEMA


_PLAIN_BAD = set(',[]"\n')


def _fmt_list(items: tuple[str, ...]) -> str:
    # 쉼표나 대괄호가 든 키가 있으면 JSON으로 쓰고, 그 밖에는 명세 예시처럼 [a, b]로 쓴다.
    if any(_PLAIN_BAD & set(i) or i != i.strip() or not i for i in items):
        return json.dumps(list(items), ensure_ascii=False)
    return "[" + ", ".join(items) + "]"


def _parse_list(value: str) -> tuple[str, ...]:
    value = value.strip()
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list) and all(isinstance(x, str) for x in parsed):
            return tuple(parsed)
    except ValueError:
        pass
    if not (value.startswith("[") and value.endswith("]")):
        raise CardCorrupt(f"목록 형식이 아님: {value[:40]}")
    inner = value[1:-1].strip()
    return tuple(p.strip() for p in inner.split(", ")) if inner else ()


def _one_line(text: str) -> str:
    return " ".join(text.split())


def render(card: Card, schema: int = SCHEMA) -> str:
    lv = card.last_verified if card.last_verified else "null"
    lines = [
        "---",
        f"schema: {schema}",
        f"key: {card.key}",
        f"kind: {card.kind.value}",
        f"area: {card.area}",
        f"status: {card.status.value}",
        f"first_seen: {card.first_seen}",
        f"last_seen: {card.last_seen}",
        f"last_verified: {lv}",
        f"fails: {card.fails}",
        f"neighbors: {_fmt_list(card.neighbors)}",
        f"form: {card.form}",
        f"variant: {card.variant}",
        f"classes: {json.dumps([c.to_dict() for c in card.classes], ensure_ascii=False)}",
        "---",
        f"gist: {_one_line(card.gist)}" if card.gist else "gist:",
        "missing:",
    ]
    lines += [f"- {_one_line(m)}" for m in card.missing]
    return "\n".join(lines) + "\n"


def parse(text: str) -> CardFile:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise CardCorrupt("머리 구분선이 없음")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise CardCorrupt("머리 닫는 구분선이 없음") from None
    fields: dict[str, str] = {}
    for ln in lines[1:end]:
        name, sep, value = ln.partition(":")
        if not sep:
            raise CardCorrupt(f"머리 줄 형식 오류: {ln[:40]}")
        fields[name.strip()] = value.strip()

    gist: Optional[str] = None
    missing: list[str] = []
    in_missing = False
    for ln in lines[end + 1 :]:
        if ln.startswith("gist:"):
            gist = ln[len("gist:") :].strip() or None
            in_missing = False
        elif ln.startswith("missing:"):
            in_missing = True
        elif in_missing and ln.startswith("- "):
            missing.append(ln[2:].strip())
    try:
        lv = fields["last_verified"]
        schema = int(fields["schema"])
        # ME-26 옛 카드에는 form, variant, classes가 없고 cmd, normal, 빈 목록으로 읽는다.
        form = fields.get("form", FORM_DEFAULT)
        variant = fields.get("variant", VARIANT_DEFAULT)
        if form not in UNIT_FORMS or variant not in UNIT_VARIANTS:
            raise ValueError(f"형식 값이 맞지 않음: {form}, {variant}")
        raw_classes = json.loads(fields.get("classes", "[]"))
        if not isinstance(raw_classes, list):
            raise ValueError("classes가 목록이 아님")
        card = Card(
            key=fields["key"],
            kind=CardKind(fields["kind"]),
            area=fields["area"],
            status=CardStatus(fields["status"]),
            first_seen=fields["first_seen"],
            last_seen=fields["last_seen"],
            last_verified=None if lv in ("", "null") else lv,
            fails=int(fields["fails"]),
            neighbors=_parse_list(fields["neighbors"]),
            gist=gist,
            missing=tuple(missing),
            form=form,
            variant=variant,
            classes=tuple(ClassMark.from_dict(c) for c in raw_classes),
        )
    except (KeyError, ValueError, TypeError) as e:
        raise CardCorrupt(f"머리 필드 오류: {e}") from e
    return CardFile(card=card, schema=schema)


# ---------------------------------------------------------------- 저장소


@dataclass(frozen=True)
class RefreshResult:
    card: Card
    # 파일이 없거나 깨져 새로 만들었다. gist 작업을 대기열에 넣어야 한다 (ME-7).
    rebuilt: bool
    # 읽기 전용 카드라 쓰지 않았다 (ME-6).
    read_only: bool


class CardStore:
    """cards/ 폴더. 카드마다 잠금을 따로 쥔다 (ME-22)."""

    def __init__(self, paths: StatePaths, tz: str = "UTC") -> None:
        self.paths = paths
        self.tz = tz  # ME-26 classes의 날짜를 가르는 과목 시간대
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    def lock(self, key: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(key, threading.RLock())

    def read(self, key: str) -> Optional[CardFile]:
        """없으면 None, 깨졌으면 CardCorrupt."""
        p = self.paths.card(key)
        if not p.exists():
            return None
        try:
            cf = parse(p.read_bytes().decode("utf-8"))
        except UnicodeDecodeError as e:
            raise CardCorrupt("UTF-8이 아님") from e
        if cf.card.key != key:
            raise CardCorrupt("파일 이름과 키가 맞지 않음")
        return cf

    def write(self, card: Card) -> None:
        atomic_write(self.paths.card(card.key), render(card))

    def load_all(self) -> CardView:
        """읽을 수 있는 카드 전부. 깨진 파일은 건너뛰고 경고를 남긴다."""
        cards: list[Card] = []
        if self.paths.cards.exists():
            for p in sorted(self.paths.cards.glob("*.md")):
                try:
                    cards.append(parse(p.read_bytes().decode("utf-8")).card)
                except (CardCorrupt, UnicodeDecodeError) as e:
                    log.warning("카드 %s를 읽지 못해 건너뜀: %s", p.name, e)
        return CardView(tuple(cards))

    def refresh(self, key: str, records: Iterable[TurnRecord]) -> Optional[RefreshResult]:
        """ME-4 머리 필드만 턴 로그에서 다시 계산해 쓴다. gist와 missing은 파일 것을 보존한다."""
        derived = derive_cards(records, self.tz).get(key)
        if derived is None:
            return None
        return self._apply(derived)

    def refresh_all(self, records: Iterable[TurnRecord]) -> list[str]:
        """모든 카드를 맞추고 새로 만든 카드의 키를 돌려준다 (ME-7)."""
        rebuilt = []
        for key, card in derive_cards(records, self.tz).items():
            if self._apply(card).rebuilt:
                rebuilt.append(key)
        return rebuilt

    def _apply(self, derived: Card) -> RefreshResult:
        with self.lock(derived.key):
            try:
                existing = self.read(derived.key)
            except CardCorrupt as e:
                log.warning("카드 %s가 깨져 턴 로그에서 다시 만듦: %s", derived.key, e)
                existing = None
            if existing is None:
                self.write(derived)
                return RefreshResult(derived, rebuilt=True, read_only=False)
            if existing.read_only:
                return RefreshResult(existing.card, rebuilt=False, read_only=True)
            merged = replace(derived, gist=existing.card.gist, missing=existing.card.missing)
            if merged != existing.card:
                self.write(merged)
            return RefreshResult(merged, rebuilt=False, read_only=False)

    def update_text(
        self, key: str, gist: Optional[str], new_missing: Optional[str], day: str
    ) -> bool:
        """ME-10 gist는 덮어쓰고 missing은 새 문장이 있을 때만 날짜를 붙여 더한다.

        같은 문장이 이미 있으면 더하지 않는다. 바뀐 것이 있으면 True. 읽기 전용이면 쓰지 않는다.
        """
        with self.lock(key):
            cf = self.read(key)
            if cf is None or cf.read_only:
                return False
            card = cf.card
            changed = False
            if gist and gist != card.gist:
                card = replace(card, gist=gist)
                changed = True
            sentence = _one_line(new_missing) if new_missing else ""
            if sentence and all(_strip_date(m) != sentence for m in card.missing):
                card = replace(card, missing=card.missing + (f"[{day}] {sentence}",))
                changed = True
            if changed:
                self.write(card)
            return changed


def _strip_date(item: str) -> str:
    """대괄호 날짜가 붙은 항목에서 문장만 남긴다."""
    if item.startswith("[") and "]" in item:
        return item.split("]", 1)[1].strip()
    return item.strip()


def recent_missing(card: Card, n: int = 3) -> tuple[str, ...]:
    """ME-10 최근 missing n개, 오래된 것부터."""
    return card.missing[-n:]
