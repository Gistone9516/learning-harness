"""턴 로그 추가와 읽기 (ME-1, ME-2). 기존 줄은 고치지 않는다."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from lh.core.types import TurnRecord

from . import atomic

log = logging.getLogger("lh.memory.turnlog")


class TurnLog:
    """turns.jsonl 하나. 쓰는 쪽은 과목 잠금을 쥔 채로 부른다 (ME-22)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def append(self, rec: TurnRecord) -> None:
        """ME-1 JSON 한 줄을 쓰고 fsync까지 마친 뒤 돌아온다."""
        line = json.dumps(rec.to_dict(), ensure_ascii=False, separators=(",", ":"))
        atomic.append_line(self.path, line)

    def read(self) -> list[TurnRecord]:
        """ME-2 깨진 줄은 건너뛰고 경고를 남긴다. 마지막 줄이 깨진 것이 흔한 경우다."""
        if not self.path.exists():
            return []
        raw = self.path.read_bytes().decode("utf-8", errors="replace")
        lines = raw.split("\n")
        # 끝의 개행 뒤 빈 조각은 줄이 아니다.
        if lines and lines[-1] == "":
            lines.pop()
        out: list[TurnRecord] = []
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                out.append(TurnRecord.from_dict(json.loads(line)))
            except (ValueError, KeyError, TypeError) as e:
                where = "마지막 줄" if i == len(lines) else f"{i}번째 줄"
                log.warning("턴 로그 %s이 깨져 건너뜀: %s (%s)", where, self.path, type(e).__name__)
        return out

    def last(self) -> Optional[TurnRecord]:
        recs = self.read()
        return recs[-1] if recs else None
