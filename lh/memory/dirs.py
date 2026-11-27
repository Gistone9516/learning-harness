"""디렉터리 기록 (ME-28). 지도 경로 중 실행 기록의 명령에 글자 그대로 나온 것을 모은다."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable

from . import atomic

log = logging.getLogger("lh.memory.dirs")


class DirsSeen:
    """_state/dirs_seen.json. 경로는 줄어들지 않고, 두 모드가 같은 값을 쓴다."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.paths: list[str] = self._load()

    def _load(self) -> list[str]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_bytes().decode("utf-8"))
        except (ValueError, OSError) as e:
            log.warning("dirs_seen.json을 읽지 못해 빈 목록으로 봄: %s", type(e).__name__)
            return []
        if not isinstance(data, list):
            return []
        return [p for p in data if isinstance(p, str)]

    def add_from_cmd(self, cmd: str, candidates: Iterable[str]) -> bool:
        """명령에 지도 경로가 글자 그대로 들어 있으면 더한다. 새로 더한 것이 있으면 True."""
        new = [p for p in candidates if p in cmd and p not in self.paths]
        if not new:
            return False
        self.paths.extend(new)
        atomic.write(self.path, json.dumps(self.paths, ensure_ascii=False, indent=2))
        return True
