"""운영 명령 (server.md 9절).

python -m lh.server.admin new-track <과목 폴더>
python -m lh.server.admin reindex <과목 폴더>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lh.core.defaults import ConfigError, load_config
from lh.memory.cards import CardStore
from lh.memory.embed import shared
from lh.memory.index import SubjectIndex
from lh.memory.paths import StatePaths

from .consts import ARCHIVE_DIR, LOCK_FILE, STATE_DIR
from .lock import is_held
from .registry import config_path


class AdminError(RuntimeError):
    """사용자에게 그대로 보여 줄 실패 사유."""


def _today(folder: Path) -> str:
    """보관 폴더 이름의 날짜. 과목 시간대를 쓰고, config를 못 읽으면 이 PC의 지역 날짜를 쓴다 (IF-22a)."""
    tz_name = "Asia/Seoul"
    try:
        tz_name = load_config(json.loads(config_path(folder).read_text(encoding="utf-8"))).timezone
    except (OSError, ValueError, ConfigError):
        pass
    try:
        return datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except ZoneInfoNotFoundError:
        return datetime.now().strftime("%Y-%m-%d")


def new_track(folder: Path) -> Path:
    """_state/를 _state_archive/<yyyy-mm-dd>/로 옮기고 빈 _state/를 만든다. 서버가 꺼져 있을 때만 한다."""
    folder = Path(folder)
    if not folder.is_dir():
        raise AdminError(f"과목 폴더가 없음: {folder}")
    if is_held(folder / LOCK_FILE):
        raise AdminError("서버가 이 과목을 쥐고 있음. 서버를 끈 뒤 다시 실행해야 함")
    state = folder / STATE_DIR
    day = _today(folder)
    target = folder / ARCHIVE_DIR / day
    if target.exists():
        raise AdminError(f"오늘 보관 폴더가 이미 있음: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if state.exists():
        shutil.move(str(state), str(target))
    else:
        target.mkdir()
    state.mkdir()
    return target


def reindex(folder: Path) -> int:
    """색인을 지우고 다시 빌드한다. 만든 카드 수를 돌려준다."""
    folder = Path(folder)
    if not (folder / STATE_DIR).is_dir():
        raise AdminError(f"_state/가 없음: {folder / STATE_DIR}")
    paths = StatePaths(folder / STATE_DIR)
    shutil.rmtree(paths.index, ignore_errors=True)
    emb = shared()
    emb.wait(timeout=600)  # 모델이 없으면 None이고 FTS5만 만든다
    store = CardStore(paths)
    SubjectIndex(paths, store, emb).build(force=True)
    return len(store.load_all().cards)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lh.server.admin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("new-track", "reindex"):
        sub.add_parser(name).add_argument("folder", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "new-track":
            print(f"보관함: {new_track(args.folder)}")
        else:
            print(f"색인을 다시 만듦: 카드 {reindex(args.folder)}장")
    except AdminError as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
