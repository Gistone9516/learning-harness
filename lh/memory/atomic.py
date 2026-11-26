"""원자적 쓰기와 내구성 있는 한 줄 추가 (ME-1, ME-3)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Union


def _fsync_dir(directory: Path) -> None:
    """디렉터리 항목 변경을 디스크에 밀어 넣는다. 지원하지 않는 곳에서는 조용히 넘어간다."""
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write(path: Union[str, Path], data: Union[str, bytes]) -> None:
    """임시 파일에 쓰고 fsync한 뒤 os.replace로 바꾼다. 도중에 죽어도 원본은 온전하다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    _fsync_dir(path.parent)


def append_line(path: Union[str, Path], line: str) -> None:
    """한 줄을 덧붙이고 flush와 fsync까지 마친 뒤 돌아온다.

    파일 끝이 개행으로 끝나지 않으면(앞선 쓰기가 중간에 끊긴 흔적) 먼저 개행을 넣어
    새 줄이 깨진 줄에 붙지 않게 한다.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if "\n" in line or "\r" in line:
        raise ValueError("한 줄에는 개행을 넣을 수 없다")
    payload = line.encode("utf-8") + b"\n"
    created = not path.exists()
    with open(path, "ab+") as f:
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                payload = b"\n" + payload
        f.seek(0, os.SEEK_END)
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    if created:
        _fsync_dir(path.parent)
