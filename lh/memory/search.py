"""검색과 프롬프트용 결과 서식 (ME-17..ME-20)."""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional, Sequence

from lh.core.select import review_score
from lh.core.types import AiRole, Card, CardKind, CardStatus, CycleState, SubjectConfig, parse_ts

from . import lexical
from .cards import CardStore
from .embed import Embedder, SharedEmbedder, encode_query
from .index import SubjectIndex, doc_text
from .timeutil import local_md

# ME-17 점수 가중. 키트 수치이며 과목 config가 아니라 명세에 고정된 값이다.
LEXICAL_WEIGHT = 0.03
REVIEW_WEIGHT = 0.05
REVIEW_SCALE = 8.0
LINE_CHARS = 200  # ME-19
MIN_QUERY_CHARS = 2
RECENT_VERIFIED = 3  # ME-20


@dataclass(frozen=True)
class Hit:
    key: str
    score: float
    card: Card
    day: str  # MM-dd, 과목 시간대 기준 마지막으로 본 날


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _review_part(card: Card, now: str, cfg: SubjectConfig) -> float:
    return REVIEW_WEIGHT * min(review_score(card, now, cfg) / REVIEW_SCALE, 1.0)


class SubjectSearch:
    """과목 하나의 검색. 카드는 매번 폴더에서 읽으므로 색인이 조금 낡아도 결과는 최신이다."""

    def __init__(
        self,
        store: CardStore,
        index: SubjectIndex,
        embedder: Optional[SharedEmbedder],
        cfg: SubjectConfig,
        clock: Callable[[], str] = _now_utc,
    ) -> None:
        self.store = store
        self.index = index
        self.embedder = embedder
        self.cfg = cfg
        self.clock = clock

    def search(self, query: str, k: int = 8, exclude: Sequence[str] = ()) -> list[Hit]:
        q = " ".join(query.split())
        if len(q) < MIN_QUERY_CHARS:
            return []
        skip = set(exclude)
        cards = [c for c in self.store.load_all().cards if c.key not in skip]
        if not cards:
            return []
        emb = self.embedder.get() if self.embedder is not None else None
        scored = self._score_vector(q, cards, emb) if emb is not None else self._score_fts(q, cards)
        if not scored:
            return []
        scored.sort(key=lambda s: (-s[0], parse_ts(s[1].last_seen), s[1].key))
        if emb is not None:
            # ME-18 최고점에서 band 안이고 floor 이상인 것만 남긴다.
            best = scored[0][0]
            scored = [
                s for s in scored if s[0] >= self.cfg.memory_floor and s[0] >= best - self.cfg.memory_band
            ]
        tz = self.cfg.timezone
        return [Hit(c.key, sc, c, local_md(c.last_seen, tz)) for sc, c in scored[:k]]

    def _score_vector(
        self, q: str, cards: list[Card], emb: Embedder
    ) -> list[tuple[float, Card]]:
        """ME-17 코사인 유사도, 형태소 겹침, 복습 가중을 더한다."""
        now = self.clock()
        mat = self.index.doc_vectors(cards, emb)
        sem = mat @ encode_query(emb, q)
        qt = lexical.tokens(q)
        doc_toks = [lexical.tokens(doc_text(c)) for c in cards]
        n = len(cards)
        df: dict[str, int] = {}
        for ts in doc_toks:
            for w in ts:
                df[w] = df.get(w, 0) + 1
        out = []
        for i, c in enumerate(cards):
            lex = sum(math.log(1 + n / df[w]) for w in qt if w in doc_toks[i])
            out.append((float(sem[i]) + LEXICAL_WEIGHT * lex + _review_part(c, now, self.cfg), c))
        return out

    def _score_fts(self, q: str, cards: list[Card]) -> list[tuple[float, Card]]:
        """적재 중이거나 모델이 없을 때의 대체. 코사인이 없어 floor와 band는 적용하지 않는다."""
        self.index.ensure_current()
        by_key = {c.key: c for c in cards}
        now = self.clock()
        out = []
        for key, frac in self.index.fts_search(q, limit=max(len(cards), 1)):
            c = by_key.get(key)
            if c is not None:
                out.append((frac + _review_part(c, now, self.cfg), c))
        return out


# ---------------------------------------------------------------- 과목별 등록

_registry: dict[str, SubjectSearch] = {}
_registry_lock = threading.Lock()


def register(subject: str, searcher: SubjectSearch) -> None:
    with _registry_lock:
        _registry[subject] = searcher


def unregister(subject: str) -> None:
    with _registry_lock:
        _registry.pop(subject, None)


def search(subject: str, query: str, k: int = 8, exclude: Sequence[str] = ()) -> list[Hit]:
    with _registry_lock:
        searcher = _registry.get(subject)
    if searcher is None:
        raise KeyError(f"검색이 등록되지 않은 과목: {subject}")
    return searcher.search(query, k, exclude)


# ---------------------------------------------------------------- 서식


def _line(h: Hit) -> str:
    gist = " ".join((h.card.gist or "").split())
    text = f"- [{h.day} {h.card.status.value}] {h.key}" + (f": {gist}" if gist else "")
    return text if len(text) <= LINE_CHARS else text[: LINE_CHARS - 1] + "…"


def format_for_prompt(hits: Sequence[Hit], budget_chars: int = 1600) -> str:
    """ME-19 날짜 오름차순 한 줄 서식. 점수 순서로 예산에 들어가는 만큼 담고 날짜순으로 낸다.

    같은 결과면 같은 글자가 나온다. 점수는 글자에 넣지 않아 프롬프트 캐시를 지킨다.
    """
    chosen: list[Hit] = []
    used = 0
    for h in hits:
        cost = len(_line(h)) + (1 if chosen else 0)
        if used + cost > budget_chars:
            break
        chosen.append(h)
        used += cost
    chosen.sort(key=lambda h: (parse_ts(h.card.last_seen), h.key))
    return "\n".join(_line(h) for h in chosen)


# ---------------------------------------------------------------- 질의 구성 (ME-20)


@dataclass(frozen=True)
class SearchQuery:
    text: str
    exclude: tuple[str, ...]


def query_for(
    role: AiRole,
    state: CycleState,
    cfg: SubjectConfig,
    cards: Sequence[Card],
    learner_text: Optional[str] = None,
) -> SearchQuery:
    """ME-20 역할별 질의. 현재 과제 카드는 exclude에 넣는다(상태 요약 쪽에 따로 실린다).

    명세는 unit, goal, verdict만 정한다. 그 밖의 역할은 빈 질의라 검색 결과가 없다.
    """
    ch = state.challenge
    exclude = (ch.card_key,) if ch is not None and ch.card_key else ()
    if role in (AiRole.UNIT, AiRole.GOAL):
        label = next((a.label for a in cfg.areas if a.id == state.area_current), state.area_current)
        verified = sorted(
            (c for c in cards if c.kind is CardKind.UNIT and c.status is CardStatus.VERIFIED),
            key=lambda c: (parse_ts(c.last_verified or c.last_seen), c.key),
            reverse=True,
        )[:RECENT_VERIFIED]
        return SearchQuery(" ".join([label, *(c.key for c in verified)]), exclude)
    if role is AiRole.VERDICT:
        parts = [ch.text if ch is not None else "", learner_text or ""]
        return SearchQuery(" ".join(p for p in parts if p), exclude)
    return SearchQuery("", exclude)
