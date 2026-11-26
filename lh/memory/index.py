"""색인 빌드, 서명, FTS5 대체 (ME-14..ME-16). 색인은 카드에서 언제든 다시 만들 수 있는 캐시다."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

import numpy as np

from lh.core.types import Card

from . import atomic, lexical
from .cards import CardStore
from .embed import MODEL_NAME, Embedder, SharedEmbedder, VectorCache
from .paths import StatePaths

log = logging.getLogger("lh.memory.index")

DEBOUNCE_SECONDS = 2.0  # ME-16
FTS_TERM_LIMIT = 30
_TRIGRAM_MIN = 3  # trigram 토크나이저는 세 글자 이상만 찾는다


def doc_text(card: Card) -> str:
    """ME-14 key, area, status, gist, missing을 한 줄로 이은 색인 문서."""
    parts = [card.key, card.area, card.status.value, card.gist or "", *card.missing]
    return " ".join(" ".join(p for p in parts if p).split())


@dataclass(frozen=True)
class BuildResult:
    built: bool  # 서명이 같아 건너뛰었으면 False
    vectors: bool  # 이번 색인에 벡터가 들어 있는가
    new_vectors: int
    pruned: int


class SubjectIndex:
    """과목 하나의 FTS5 색인과 벡터 캐시, 서명."""

    def __init__(
        self,
        paths: StatePaths,
        store: CardStore,
        embedder: Optional[SharedEmbedder] = None,
        model_name: str = MODEL_NAME,
    ) -> None:
        self.paths = paths
        self.store = store
        self.embedder = embedder
        self.model_name = model_name
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- 서명

    def card_signature(self) -> str:
        """ME-15 카드 파일들의 (이름, 수정 시각, 크기) 해시."""
        rows = []
        if self.paths.cards.exists():
            for p in sorted(self.paths.cards.glob("*.md")):
                st = p.stat()
                rows.append(f"{p.name}|{st.st_mtime_ns}|{st.st_size}")
        return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()

    def read_signature(self) -> Optional[dict]:
        try:
            return json.loads(self.paths.signature.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def is_current(self) -> bool:
        """서명이 같고 FTS 파일이 있으며, 벡터를 만들 수 있는 상황이면 벡터도 채워져 있다."""
        sig = self.read_signature()
        if (
            sig is None
            or sig.get("model") != self.model_name
            or sig.get("cards") != self.card_signature()
            or not self.paths.fts.exists()
        ):
            return False
        if not sig.get("vectors") and self._embedder() is not None:
            return False
        return True

    def _embedder(self) -> Optional[Embedder]:
        return self.embedder.get() if self.embedder is not None else None

    # ---------------------------------------------------------------- 빌드

    def build(self, force: bool = False) -> BuildResult:
        with self._lock:
            if not force and self.is_current():
                return BuildResult(False, bool((self.read_signature() or {}).get("vectors")), 0, 0)
            return self._build()

    def ensure_current(self) -> BuildResult:
        return self.build(force=False)

    def _build(self) -> BuildResult:
        cards = self.store.load_all().cards
        texts = [doc_text(c) for c in cards]
        old = self.read_signature()
        if old is not None and old.get("model") != self.model_name:
            # ME-15 모델 이름이 바뀌면 벡터 캐시를 통째로 버린다.
            self.paths.vectors.unlink(missing_ok=True)
        # 서명은 빌드 시작 전에 계산한다. 빌드 중에 카드가 바뀌면 다음 확인에서 다시 빌드된다.
        card_sig = self.card_signature()
        self._write_fts(cards, texts)

        emb = self._embedder()
        new_vectors = pruned = 0
        if emb is not None:
            cache = VectorCache(self.paths.vectors, self.model_name)
            before = len(cache)
            cache.vectors_for(texts, emb)
            pruned = cache.prune(texts)
            new_vectors = len(cache) + pruned - before
            cache.save()
        atomic.write(
            self.paths.signature,
            json.dumps(
                {"model": self.model_name, "cards": card_sig, "vectors": emb is not None},
                ensure_ascii=False,
            ),
        )
        log.info("색인 빌드: 카드 %d장, 새 벡터 %d, 지운 벡터 %d", len(cards), new_vectors, pruned)
        return BuildResult(True, emb is not None, new_vectors, pruned)

    def _write_fts(self, cards: Sequence[Card], texts: Sequence[str]) -> None:
        self.paths.index.mkdir(parents=True, exist_ok=True)
        tmp = self.paths.fts.with_name("fts.db.tmp")
        tmp.unlink(missing_ok=True)
        con = sqlite3.connect(tmp)
        try:
            con.execute("create table docs(id integer primary key, key text unique, text text)")
            con.execute("create virtual table fts using fts5(text, tokenize='trigram')")
            for i, (c, t) in enumerate(zip(cards, texts), 1):
                con.execute("insert into docs(id, key, text) values (?, ?, ?)", (i, c.key, t))
                con.execute("insert into fts(rowid, text) values (?, ?)", (i, t))
            con.commit()
        finally:
            con.close()
        os.replace(tmp, self.paths.fts)

    # ---------------------------------------------------------------- 읽기

    def doc_vectors(self, cards: Sequence[Card], emb: Embedder) -> np.ndarray:
        """카드 순서대로 문서 벡터 행렬. 캐시에 없는 새 텍스트만 임베딩해 캐시에 더한다."""
        texts = [doc_text(c) for c in cards]
        cache = VectorCache(self.paths.vectors, self.model_name)
        before = len(cache)
        mat = cache.vectors_for(texts, emb)
        if len(cache) != before:
            cache.save()
        return mat

    def fts_search(self, query: str, limit: int = 50) -> list[tuple[str, float]]:
        """FTS5 대체 검색. 질의 낱말 중 문서에 든 비율을 점수로 쓴다 (점수 내림차순, 키 순)."""
        terms = sorted(lexical.tokens(query))[:FTS_TERM_LIMIT]
        if not terms or not self.paths.fts.exists():
            return []
        hits: dict[str, int] = {}
        con = sqlite3.connect(f"file:{self.paths.fts.as_posix()}?mode=ro", uri=True)
        try:
            for term in terms:
                if len(term) >= _TRIGRAM_MIN:
                    phrase = '"' + term.replace('"', '""') + '"'
                    rows = con.execute(
                        "select d.key from fts join docs d on d.id = fts.rowid where fts match ?",
                        (phrase,),
                    ).fetchall()
                else:
                    like = "%" + term.replace("%", "").replace("_", "") + "%"
                    rows = con.execute("select key from docs where text like ?", (like,)).fetchall()
                for (key,) in rows:
                    hits[key] = hits.get(key, 0) + 1
        finally:
            con.close()
        scored = [(k, n / len(terms)) for k, n in hits.items()]
        scored.sort(key=lambda kv: (-kv[1], kv[0]))
        return scored[:limit]


class IndexScheduler:
    """ME-16 갱신 표시가 2초 동안 더 없을 때 한 번만 빌드한다."""

    def __init__(
        self,
        index: SubjectIndex,
        delay: float = DEBOUNCE_SECONDS,
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> None:
        self.index = index
        self.delay = delay
        self._on_error = on_error
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None

    def mark(self) -> None:
        """갱신 표시. 이미 기다리는 빌드가 있으면 기다림을 처음부터 다시 센다."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.delay, self._fire)
            self._timer.daemon = True
            self._timer.start()

    @property
    def pending(self) -> bool:
        with self._lock:
            return self._timer is not None

    def _fire(self) -> None:
        with self._lock:
            self._timer = None
        try:
            self.index.build()
        except Exception as e:  # 색인은 캐시이므로 실패해도 학습 흐름을 막지 않는다
            log.warning("색인 빌드 실패: %s", e)
            if self._on_error is not None:
                self._on_error(e)

    def flush(self) -> None:
        """기다리는 빌드가 있으면 기다리지 않고 지금 한다. 종료와 테스트에서 쓴다."""
        with self._lock:
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
            self._fire()

    def close(self) -> None:
        with self._lock:
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
