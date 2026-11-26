"""하루 한 번 일별 사본 (ME-21)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional

from .paths import StatePaths
from .timeutil import local_date

KEEP_DAYS = 7
_DAY_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def daily_backup(paths: StatePaths, now: str, tz_name: str) -> Optional[Path]:
    """그날 첫 턴 때 cards/와 turns.jsonl을 backup/<yyyy-mm-dd>/로 복사하고 폴더를 돌려준다.

    오늘 사본이 이미 있으면 아무것도 하지 않고 None이다. 사본은 최근 7개만 남긴다.
    복사는 임시 이름으로 끝낸 뒤 이름을 바꿔, 도중에 죽어도 반쪽 사본이 날짜 이름으로 남지 않는다.
    """
    day = local_date(now, tz_name)
    target = paths.backup / day
    if target.exists():
        return None
    paths.backup.mkdir(parents=True, exist_ok=True)
    tmp = paths.backup / f"{day}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    if paths.cards.exists():
        shutil.copytree(paths.cards, tmp / "cards")
    if paths.turns.exists():
        shutil.copy2(paths.turns, tmp / "turns.jsonl")
    tmp.rename(target)
    _prune(paths.backup)
    return target


def _prune(backup_dir: Path) -> None:
    days = sorted(p for p in backup_dir.iterdir() if p.is_dir() and _DAY_DIR.match(p.name))
    for old in days[:-KEEP_DAYS]:
        shutil.rmtree(old, ignore_errors=True)
