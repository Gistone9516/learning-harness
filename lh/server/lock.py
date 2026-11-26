"""서버가 과목 폴더를 쥐고 있음을 알리는 파일 잠금 (server.md 9절).

프로세스가 죽으면 운영체제가 잠금을 풀어 주므로 낡은 잠금이 남지 않는다.
관리 명령 new-track은 이 잠금이 잡히지 않을 때만 실행한다.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


class FolderLock:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fd: Optional[int] = None

    def acquire(self) -> bool:
        """잡으면 True. 다른 프로세스가 쥐고 있으면 False."""
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"1")
        if not _try_lock(fd):
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is not None:
            _unlock(self._fd)
            os.close(self._fd)
            self._fd = None


def is_held(path: Path) -> bool:
    """다른 프로세스(서버)가 이 잠금을 쥐고 있는가."""
    lock = FolderLock(path)
    if not lock.acquire():
        return True
    lock.release()
    return False
