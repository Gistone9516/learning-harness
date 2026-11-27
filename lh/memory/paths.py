"""과목 폴더 _state/ 아래 파일 위치 (memory.md 1절). 경로를 정하는 곳은 여기 한 군데다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lh.core.types import Mode, card_filename


@dataclass(frozen=True)
class StatePaths:
    root: Path  # _state/ 폴더

    @property
    def cycle(self) -> Path:
        return self.root / "cycle.json"

    @property
    def sandbox(self) -> Path:
        """IF-28 샌드박스 모드의 상태 파일."""
        return self.root / "sandbox.json"

    def cycle_for(self, mode: Mode) -> Path:
        return self.sandbox if mode is Mode.SANDBOX else self.cycle

    @property
    def dirs_seen(self) -> Path:
        """ME-28 지도에서 열어 본 경로. 두 모드가 함께 쓴다."""
        return self.root / "dirs_seen.json"

    @property
    def candidates(self) -> Path:
        """SV-21 카탈로그에 없어 AI가 meta를 낸 단위의 후보 목록."""
        return self.root / "catalog_candidates.jsonl"

    @property
    def turns(self) -> Path:
        return self.root / "turns.jsonl"

    @property
    def commands(self) -> Path:
        """ME-29 사용한 명령 기록. 두 모드가 한 파일을 쓰고 줄마다 mode를 담는다."""
        return self.root / "commands.jsonl"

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
