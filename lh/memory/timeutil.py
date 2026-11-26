"""날짜 표시용 시간대 변환 (IF-22a). 경과 시간 계산은 core.types.parse_ts로 UTC에서 한다."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lh.core.types import parse_ts

log = logging.getLogger("lh.memory.time")


@lru_cache(maxsize=None)
def _zone(name: str):  # type: ignore[no-untyped-def]
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        log.warning("시간대 %s를 찾지 못해 UTC로 표시한다", name)
        return timezone.utc


def to_local(ts: str, tz_name: str) -> datetime:
    return parse_ts(ts).astimezone(_zone(tz_name))


def local_date(ts: str, tz_name: str) -> str:
    """yyyy-mm-dd 형식. 백업 폴더 이름에 쓴다."""
    return to_local(ts, tz_name).strftime("%Y-%m-%d")


def local_md(ts: str, tz_name: str) -> str:
    """MM-dd 형식. 검색 결과 표시에 쓴다."""
    return to_local(ts, tz_name).strftime("%m-%d")
