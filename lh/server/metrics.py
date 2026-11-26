"""턴 측정 기록 (SV-14). 과목 _state/log/metrics.jsonl에 쓰는 곳은 이 파일 하나다.

배경 작업의 실패 기록(ME-11)도 같은 파일에 쓰므로 한 줄씩 잠금을 쥐고 덧붙인다.
학습자 원문, 실행 출력, 토큰은 받지도 남기지도 않는다.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Optional


class Metrics:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def write(self, rec: dict[str, Any]) -> None:
        """한 줄을 덧붙인다. 대화 흐름을 막지 않도록 실패는 호출한 쪽에 던지지 않는다."""
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def turn(
        self,
        *,
        ts: str,
        subject: str,
        seq: int,
        role: str,
        attempts: int,
        ms: int,
        fallback: bool,
        reject_reasons: list[str],
        verdict: Optional[str],
        cache_read: int,
        cache_write: int,
    ) -> None:
        rec: dict[str, Any] = {
            "ts": ts,
            "subject": subject,
            "seq": seq,
            "role": role,
            "attempts": attempts,
            "ms": ms,
            "fallback": fallback,
            "reject_reasons": reject_reasons,
            "cache_read": cache_read,
            "cache_write": cache_write,
        }
        if verdict is not None:
            rec["verdict"] = verdict
        self.write(rec)
