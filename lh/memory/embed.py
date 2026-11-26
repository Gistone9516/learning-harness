"""임베딩 모델 지연 적재와 벡터 캐시 (ME-12, ME-13).

임베더는 인터페이스다. 실제 모델(sentence-transformers)은 쓰는 순간에만 가져오고,
테스트는 같은 인터페이스의 가짜 임베더를 넣는다.
"""
from __future__ import annotations

import hashlib
import io
import logging
import threading
from pathlib import Path
from typing import Callable, Optional, Protocol, Sequence

import numpy as np

from . import atomic

log = logging.getLogger("lh.memory.embed")

MODEL_NAME = "intfloat/multilingual-e5-small"
TORCH_THREADS = 2
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "


class Embedder(Protocol):
    """name은 벡터 캐시를 가르는 모델 이름이다. encode는 길이 1로 정규화된 벡터를 돌려준다."""

    name: str

    def encode(self, texts: Sequence[str]) -> np.ndarray: ...


def text_key(text: str) -> str:
    """벡터 캐시 키. 텍스트의 sha1이다 (ME-13)."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def encode_passages(emb: Embedder, texts: Sequence[str]) -> np.ndarray:
    return _as_matrix(emb.encode([PASSAGE_PREFIX + t for t in texts]))


def encode_query(emb: Embedder, text: str) -> np.ndarray:
    return _as_matrix(emb.encode([QUERY_PREFIX + text]))[0]


def _as_matrix(v: np.ndarray) -> np.ndarray:
    return np.asarray(v, dtype="float32")


class E5Embedder:
    """multilingual-e5-small, CPU, torch 스레드 2개 (ME-12). 만드는 순간 모델을 적재한다."""

    name = MODEL_NAME

    def __init__(self) -> None:
        import torch  # 지연 가져오기: 설치되지 않은 곳에서도 모듈은 읽힌다
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(TORCH_THREADS)
        self._model = SentenceTransformer(MODEL_NAME, device="cpu")

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        return np.asarray(
            self._model.encode(list(texts), batch_size=16, normalize_embeddings=True),
            dtype="float32",
        )


class SharedEmbedder:
    """서버 하나가 모델 하나를 모든 과목과 공유한다. 첫 get()에서 별도 스레드로 적재한다.

    적재가 끝나기 전의 get()은 None이다. 호출한 쪽은 FTS5만으로 답한다 (ME-12).
    적재가 실패하면 한 번만 로그를 남기고 이후에도 None이다.
    """

    def __init__(self, factory: Callable[[], Embedder] = E5Embedder) -> None:
        self._factory = factory
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._emb: Optional[Embedder] = None
        self._failed = False

    def _load(self) -> None:
        try:
            emb = self._factory()
        except Exception as e:  # 모델이 없거나 적재가 실패해도 검색은 FTS5로 계속된다
            log.warning("임베딩 모델을 적재하지 못함, FTS5만 쓴다: %s", e)
            self._failed = True
            return
        self._emb = emb
        log.info("임베딩 모델 적재 완료: %s", emb.name)

    def get(self) -> Optional[Embedder]:
        with self._lock:
            if self._emb is None and self._thread is None and not self._failed:
                self._thread = threading.Thread(target=self._load, name="embed-load", daemon=True)
                self._thread.start()
            return self._emb

    def wait(self, timeout: Optional[float] = None) -> Optional[Embedder]:
        """테스트와 시작 점검용. 적재 스레드가 끝나기를 기다린다."""
        self.get()
        t = self._thread
        if t is not None:
            t.join(timeout)
        return self._emb


_shared: Optional[SharedEmbedder] = None
_shared_lock = threading.Lock()


def shared() -> SharedEmbedder:
    """프로세스 전체가 쓰는 하나. 모든 과목이 같은 모델을 쓴다."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = SharedEmbedder()
        return _shared


class VectorCache:
    """텍스트 sha1 키의 벡터 캐시 (vectors.npz). 모델 이름이 다르면 통째로 버린다 (ME-15)."""

    def __init__(self, path: Path, model_name: str) -> None:
        self.path = Path(path)
        self.model_name = model_name
        self._vecs: dict[str, np.ndarray] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            with np.load(self.path, allow_pickle=False) as z:
                if str(z["model"]) != self.model_name:
                    log.info("모델 이름이 달라 벡터 캐시를 버림")
                    return
                self._vecs = dict(zip((str(k) for k in z["keys"]), z["vecs"]))
        except Exception as e:  # 깨진 캐시는 캐시일 뿐이라 다시 만들면 된다
            log.warning("벡터 캐시를 읽지 못해 버림: %s", e)

    def __len__(self) -> int:
        return len(self._vecs)

    def __contains__(self, text: str) -> bool:
        return text_key(text) in self._vecs

    def keys(self) -> set[str]:
        return set(self._vecs)

    def vectors_for(self, texts: Sequence[str], emb: Embedder) -> np.ndarray:
        """새 텍스트만 임베딩하고 캐시에 더한 뒤 texts 순서대로 행렬을 돌려준다 (ME-13)."""
        new = list(dict.fromkeys(t for t in texts if text_key(t) not in self._vecs))
        if new:
            for t, v in zip(new, encode_passages(emb, new)):
                self._vecs[text_key(t)] = v
        if not texts:
            return np.zeros((0, 0), dtype="float32")
        return np.stack([self._vecs[text_key(t)] for t in texts])

    def prune(self, live_texts: Sequence[str]) -> int:
        """사라진 텍스트의 벡터를 지우고 지운 개수를 돌려준다 (ME-13)."""
        live = {text_key(t) for t in live_texts}
        gone = [k for k in self._vecs if k not in live]
        for k in gone:
            del self._vecs[k]
        return len(gone)

    def save(self) -> None:
        keys = list(self._vecs)
        vecs = np.stack([self._vecs[k] for k in keys]) if keys else np.zeros((0, 0), "float32")
        buf = io.BytesIO()
        np.savez(buf, model=np.array(self.model_name), keys=np.array(keys, dtype=str), vecs=vecs)
        atomic.write(self.path, buf.getvalue())
