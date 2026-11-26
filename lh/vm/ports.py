"""vm의 바깥 세계와 만나는 경계(포트). 구현은 어댑터가 맡고 테스트는 가짜를 쓴다."""
from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Optional, Protocol, Sequence, runtime_checkable


class TransportError(Exception):
    """연결을 만들지 못했거나 끊겼을 때 던진다."""


@runtime_checkable
class PtySession(Protocol):
    """학습자 PTY 세션 하나."""

    async def send(self, data: str) -> None:
        """터미널 입력을 그대로 넘긴다."""

    async def resize(self, cols: int, rows: int) -> None:
        """터미널 크기를 바꾼다."""

    def output(self) -> AsyncIterator[bytes]:
        """출력 바이트 조각을 차례로 내놓는다. 세션이 끝나면 반복이 끝나거나 TransportError를 던진다."""

    async def close(self) -> None:
        """세션을 닫는다. 두 번 불러도 안전하다."""


@runtime_checkable
class Transport(Protocol):
    """SSH 같은 원격 접속 수단. PTY 열기와 비대화 명령 실행을 나눠 맡는다."""

    async def open_pty(self, cols: int, rows: int) -> PtySession:
        """학습자 계정으로 PTY 세션을 연다. 못 열면 TransportError."""

    async def run(
        self,
        cmd: str,
        *,
        user: str,
        timeout: float,
        stdin: Optional[str] = None,
    ) -> tuple[int, str]:
        """비대화 채널로 명령 하나를 실행해 (종료 코드, 표준 출력)을 돌려준다.

        표준 오류는 표준 출력에 합치지 않는다. 시간이 넘으면 TransportError.
        """

    async def can_connect(self) -> bool:
        """SSH가 지금 열리는지 가볍게 확인한다."""

    async def close(self) -> None:
        """모든 연결을 닫는다."""


@runtime_checkable
class VmrunRunner(Protocol):
    """vmrun 호출 포트. 운영에서는 하위 프로세스, 테스트에서는 가짜다."""

    async def __call__(self, args: Sequence[str], timeout: float) -> tuple[int, str]:
        """(종료 코드, 합친 출력)을 돌려준다."""


@dataclass(frozen=True)
class SshTarget:
    """접속 대상. 비밀값은 환경에서 읽어 넣는다(IF-25)."""

    host: str
    port: int
    user: str
    probe_user: str
    key_path: Optional[str] = None
    password: Optional[str] = None
