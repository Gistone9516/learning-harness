"""과목 용어집 (ME-23..ME-25). 학습자가 뜻을 물어본 용어와 쉬운 뜻을 _state/glossary.json에 모은다."""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from . import atomic

log = logging.getLogger("lh.memory.glossary")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_term(term: str) -> str:
    """ME-23 앞뒤 공백을 지우고 ASCII 글자만 소문자로 맞춘다. 한글 같은 다른 글자는 그대로 둔다."""
    t = term.strip()
    return "".join(c.lower() if "A" <= c <= "Z" else c for c in t)


class Glossary:
    def __init__(self, path: Path, clock: Callable[[], str] = _now) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_bytes().decode("utf-8"))
        except (ValueError, OSError) as e:
            log.warning("glossary.json을 읽지 못해 빈 용어집으로 봄: %s", type(e).__name__)
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        atomic.write(self.path, json.dumps(data, ensure_ascii=False, indent=2))

    def lookup(self, term: str) -> Optional[dict[str, Any]]:
        """ME-24 있으면 asked를 1 올리고 항목을 돌려준다. 없으면 None."""
        key = normalize_term(term)
        with self._lock:
            data = self._load()
            entry = data.get(key)
            if not isinstance(entry, dict) or "meaning" not in entry:
                return None
            entry = {**entry, "asked": int(entry.get("asked", 0)) + 1, "last": self._clock()}
            data[key] = entry
            self._save(data)
            return dict(entry)

    def store(self, term: str, meaning: str) -> None:
        """ME-24 AI가 만든 뜻을 넣는다. 이미 있으면 뜻을 지켜 두고 asked만 올린다."""
        key = normalize_term(term)
        if not key:
            return
        now = self._clock()
        with self._lock:
            data = self._load()
            old = data.get(key)
            if isinstance(old, dict) and "meaning" in old:
                data[key] = {**old, "asked": int(old.get("asked", 0)) + 1, "last": now}
            else:
                data[key] = {"meaning": meaning, "asked": 1, "first": now, "last": now}
            self._save(data)

    def recent_meanings(self, n: int = 20) -> list[tuple[str, str]]:
        """ME-26 최근에 보여 준 용어와 그 뜻. 다른 역할이 같은 말과 비유를 다시 쓰게 넘긴다."""
        with self._lock:
            data = self._load()
        items = [(str(v.get("last", "")), k, str(v["meaning"])) for k, v in data.items() if isinstance(v, dict) and "meaning" in v]
        items.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [(k, m) for _, k, m in items[:n]]

    def recent(self, n: int = 20) -> list[str]:
        """ME-25 last 내림차순 용어 키 목록."""
        with self._lock:
            data = self._load()
        items = [(str(v.get("last", "")), k) for k, v in data.items() if isinstance(v, dict)]
        items.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [k for _, k in items[:n]]
