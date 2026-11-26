"""시험과 가짜 VM 모드(LH_VM_FAKE)용 가짜 전송과 가짜 vmrun. 실제 연결은 하지 않는다."""
from __future__ import annotations

import asyncio
from typing import AsyncIterator, Callable, Optional, Sequence

from .ports import PtySession, TransportError


class FakePty:
    """바이트를 밀어 넣으면 output으로 나오는 가짜 PTY."""

    def __init__(self) -> None:
        self._q: asyncio.Queue[Optional[bytes]] = asyncio.Queue()
        self.sent: list[str] = []
        self.sizes: list[tuple[int, int]] = []
        self.closed = False

    def push(self, data: bytes) -> None:
        self._q.put_nowait(data)

    def end(self) -> None:
        """원격이 연결을 끊은 것처럼 출력을 끝낸다."""
        self._q.put_nowait(None)

    async def send(self, data: str) -> None:
        if self.closed:
            raise TransportError("closed")
        self.sent.append(data)

    async def resize(self, cols: int, rows: int) -> None:
        self.sizes.append((cols, rows))

    async def output(self) -> AsyncIterator[bytes]:
        while True:
            item = await self._q.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        self.closed = True
        self._q.put_nowait(None)


RunHandler = Callable[[str, str, Optional[str]], tuple[int, str]]


class FakeTransport:
    """open_pty가 처음 fail_opens번 실패하는 가짜 전송. run은 핸들러가 답한다."""

    def __init__(self, handler: Optional[RunHandler] = None, fail_opens: int = 0) -> None:
        self.handler: RunHandler = handler or (lambda cmd, user, stdin: (0, ""))
        self.fail_opens = fail_opens
        self.ptys: list[FakePty] = []
        self.calls: list[tuple[str, str, Optional[str]]] = []
        self.connectable = True
        self.closed = False
        self.open_event = asyncio.Event()

    async def open_pty(self, cols: int, rows: int) -> PtySession:
        if self.fail_opens > 0:
            self.fail_opens -= 1
            raise TransportError("fake open failure")
        pty = FakePty()
        pty.sizes.append((cols, rows))
        self.ptys.append(pty)
        self.open_event.set()
        return pty

    async def run(
        self, cmd: str, *, user: str, timeout: float, stdin: Optional[str] = None
    ) -> tuple[int, str]:
        self.calls.append((cmd, user, stdin))
        return self.handler(cmd, user, stdin)

    async def can_connect(self) -> bool:
        return self.connectable

    async def close(self) -> None:
        self.closed = True


class FakeVmrun:
    """vmrun 호출을 기록하고 동사별로 정해 둔 결과를 돌려준다. 실제 vmrun은 부르지 않는다."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.results: dict[str, tuple[int, str]] = {}

    async def __call__(self, args: Sequence[str], timeout: float) -> tuple[int, str]:
        self.calls.append(list(args))
        verb = args[3] if len(args) > 3 else ""
        return self.results.get(verb, (0, ""))
