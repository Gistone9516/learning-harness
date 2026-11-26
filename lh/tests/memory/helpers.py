"""memory 테스트 도우미. 과목 이름은 중립 문자열을 쓴다."""
from __future__ import annotations

from typing import Optional, Sequence

import numpy as np

from lh.core.types import (
    SCHEMA,
    Challenge,
    Phase,
    TurnRecord,
    Verdict,
    VerdictReply,
)


def ts(minute: int, hour: int = 12, day: int = 26) -> str:
    return f"2026-11-{day:02d}T{hour:02d}:{minute:02d}:00+00:00"


def unit_ch(key: str = "u1", kind: str = "unit", area: str = "a1") -> Challenge:
    return Challenge(kind, key, key, area)


def combo_ch(uses: tuple[str, ...] = ("u1", "u2"), kind: str = "combo", area: str = "a1") -> Challenge:
    from lh.core.types import combo_key

    return Challenge(kind, "goal text", combo_key(uses), area, uses)


def rec(
    seq: int,
    action: str = "submit",
    challenge: Optional[Challenge] = None,
    verdict: Optional[str] = None,
    verdict_before: Optional[str] = None,
    minute: Optional[int] = None,
    learner: Optional[str] = None,
    phase_before: Phase = Phase.UNIT_RUN,
    phase_after: Phase = Phase.UNIT_EXPLAIN,
    hint_rung: int = 0,
    prediction: Optional[str] = None,
) -> TurnRecord:
    return TurnRecord(
        schema=SCHEMA,
        seq=seq,
        ts=ts(seq if minute is None else minute),
        subject="subj",
        phase_before=phase_before,
        phase_after=phase_after,
        action=action,
        challenge=challenge,
        learner_text=learner,
        runs=(),
        verdict=VerdictReply(Verdict(verdict), "good", None) if verdict else None,
        verdict_before=VerdictReply(Verdict(verdict_before), "old") if verdict_before else None,
        hint_rung=hint_rung,
        hint_text=None,
        disputed=verdict_before is not None,
        prediction=prediction,
        check=None,
        ai=(),
    )


class FakeEmbedder:
    """고정 벡터 가짜 임베더. 텍스트에 든 키워드마다 정해진 방향을 더하고 길이 1로 맞춘다."""

    def __init__(self, table: dict[str, Sequence[float]], name: str = "fake-1", dim: int = 4) -> None:
        self.name = name
        self.table = {k: np.asarray(v, dtype="float32") for k, v in table.items()}
        self.dim = dim
        self.calls: list[str] = []

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        out = []
        for t in texts:
            self.calls.append(t)
            body = t.split(": ", 1)[1] if t.startswith(("passage: ", "query: ")) else t
            v = np.zeros(self.dim, dtype="float32")
            for word, vec in self.table.items():
                if word in body:
                    v += vec
            if not v.any():
                v[-1] = 1.0
            out.append(v / np.linalg.norm(v))
        return np.stack(out)
