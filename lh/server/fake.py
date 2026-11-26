"""시험과 가짜 모드(LH_AI_FAKE, LH_VM_FAKE)용 가짜 AI와 가짜 VM. 실제 호출은 하지 않는다 (server.md 10절)."""
from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from lh.vm.fake import FakePty, FakeTransport
from lh.vm.ports import PtySession

from .ai import AiReply

# 응답 파일에서 이 줄이 나오면 AI 호출 실패로 돌려준다
FAIL_LINE = "!error"
ESC = "\x1b"
BEL = "\x07"


@dataclass(frozen=True)
class AiCall:
    role: str
    prompt: str
    model: str
    effort: str
    timeout_s: float


class ScriptedAi:
    """역할별 응답을 차례로 돌려준다. 다 쓰면 마지막 응답을 되풀이한다.

    응답 한 줄은 AI가 내놓을 원문 그대로다. 형식 위반 응답을 섞어 재시도를 시험할 수 있다.
    """

    def __init__(self, scripts: Mapping[str, Sequence[str]], cache: tuple[int, int] = (0, 0)) -> None:
        self._scripts = {k: list(v) for k, v in scripts.items()}
        self._pos: dict[str, int] = {}
        self._lock = threading.Lock()
        self._cache = cache
        self.calls: list[AiCall] = []
        # 역할 이름으로 Event를 넣어 두면 그 역할의 호출이 Event가 켜질 때까지 멈춘다
        self.gates: dict[str, asyncio.Event] = {}

    @classmethod
    def from_dir(cls, folder: Path) -> "ScriptedAi":
        """<역할>.txt 한 파일이 역할 하나의 응답 목록이다. 한 줄에 응답 하나이고 빈 줄은 건너뛴다."""
        scripts: dict[str, list[str]] = {}
        for p in sorted(Path(folder).glob("*.txt")):
            lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            scripts[p.stem] = lines
        return cls(scripts)

    def count(self, role: str) -> int:
        with self._lock:
            return sum(1 for c in self.calls if c.role == role)

    async def call(
        self, role: str, prompt: str, *, model: str, effort: str, timeout_s: float
    ) -> AiReply:
        with self._lock:
            self.calls.append(AiCall(role, prompt, model, effort, timeout_s))
            lines = self._scripts.get(role)
            if not lines:
                return AiReply(False, error=f"no fixture for role {role}")
            i = self._pos.get(role, 0)
            self._pos[role] = i + 1
            line = lines[min(i, len(lines) - 1)]
        gate = self.gates.get(role)
        if gate is not None:
            await gate.wait()
        if line == FAIL_LINE:
            return AiReply(False, error="fake failure")
        return AiReply(True, text=line, cache_read=self._cache[0], cache_write=self._cache[1])


def _escape_command(cmd: str) -> str:
    """VM-4 명령 문자열의 세미콜론, 역슬래시, 제어 문자를 16진 이스케이프로 쓴다."""
    out = []
    for ch in cmd:
        if ch in ";\\" or ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\x{ord(ch):02x}")
        else:
            out.append(ch)
    return "".join(out)


def _signal(kind: str, rest: str = "") -> bytes:
    body = f"633;{kind}" + (f";{rest}" if rest else "")
    return f"{ESC}]{body}{BEL}".encode("utf-8")


class EchoPty(FakePty):
    """입력 줄을 받으면 셸 통합 신호가 붙은 출력을 내놓는 가짜 PTY. 실행 기록 수집을 끝까지 돌려 본다."""

    def __init__(self, outputs: Mapping[str, str], default: str) -> None:
        super().__init__()
        self._outputs = dict(outputs)
        self._default = default
        self._line = ""
        # 실제 셸처럼 열리자마자 프롬프트를 보인다. 없으면 브라우저 점검 때 터미널이 비어 보인다.
        self.push(_signal("A") + b"learner@vm:~$ ")

    async def send(self, data: str) -> None:
        await super().send(data)
        for ch in data:
            if ch in "\r\n":
                self.push(b"\r\n")
                cmd, self._line = self._line, ""
                if cmd.strip():
                    self._run(cmd.strip())
            else:
                self._line += ch
                self.push(ch.encode("utf-8"))

    def _run(self, cmd: str) -> None:
        out = self._outputs.get(cmd, self._default.format(cmd=cmd))
        self.push(_signal("E", _escape_command(cmd)))
        self.push(_signal("C"))
        self.push((out + "\r\n").encode("utf-8"))
        self.push(_signal("D", "0"))
        self.push(_signal("A") + b"learner@vm:~$ ")


class FakeVmTransport(FakeTransport):
    """open_pty가 EchoPty를 여는 가짜 전송. 비대화 명령은 기본으로 성공(종료 코드 0)한다."""

    def __init__(
        self,
        outputs: Optional[Mapping[str, str]] = None,
        default_output: str = "fake output of {cmd}",
        handler=None,  # type: ignore[no-untyped-def]
    ) -> None:
        super().__init__(handler=handler or self._default_handler)
        self._outputs = dict(outputs or {})
        self._default_output = default_output

    @staticmethod
    def _default_handler(cmd: str, user: str, stdin: Optional[str]) -> tuple[int, str]:
        return 0, "NAME\n  fake reference\n"

    async def open_pty(self, cols: int, rows: int) -> PtySession:
        if self.fail_opens > 0:
            return await super().open_pty(cols, rows)
        pty = EchoPty(self._outputs, self._default_output)
        pty.sizes.append((cols, rows))
        self.ptys.append(pty)
        self.open_event.set()
        return pty
