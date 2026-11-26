"""과목 폴더 _state/ 아래 파일 위치 (memory.md 1절). 경로를 정하는 곳은 여기 한 군데다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lh.core.types import card_filename


@dataclass(frozen=True)
class StatePaths:
    root: Path  # _state/ 폴더

    @property
    def cycle(self) -> Path:
        return self.root / "cycle.json"

    @property
    def turns(self) -> Path:
        return self.root / "turns.jsonl"

    @property
    def cards(self) -> Path:
        return self.root / "cards"

    @property
    def index(self) -> Path:
        return self.root / "index"

    @property
    def vectors(self) -> Path:
        return self.index / "vectors.npz"

    @property
    def fts(self) -> Path:
        return self.index / "fts.db"

    @property
    def signature(self) -> Path:
        return self.index / "signature.json"

    @property
    def glossary(self) -> Path:
        return self.root / "glossary.json"

    @property
    def metrics(self) -> Path:
        return self.root / "log" / "metrics.jsonl"

    @property
    def backup(self) -> Path:
        return self.root / "backup"

    def card(self, key: str) -> Path:
        return self.cards / card_filename(key)
