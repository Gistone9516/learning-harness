"""PTY 출력 바이트에서 셸 통합 신호를 걸러내고 RunRecord를 만든다 (VM-5, VM-6, VM-7).

입력은 바이트 조각이다. 조각 경계가 글자 한가운데나 신호 한가운데에 걸려도 깨지지 않는다.
출력은 화면으로 보낼 문자열(신호 제거됨)과 완성된 실행 기록이다.
"""
from __future__ import annotations

import codecs
import re
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Deque, Optional

from lh.core.truncate import truncate_output
from lh.core.types import RunRecord, RunsConfig

ESC = "\x1b"
BEL = "\x07"
ST = ESC + "\\"

# 끝나지 않는 신호를 붙잡아 두는 상한. 넘으면 일반 글자로 흘려보낸다.
_OSC_MAX = 65536
_CSI_MAX = 256

_UNESCAPE = re.compile(r"\\x([0-9a-fA-F]{2})")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def unescape_command(s: str) -> str:
    """셸 통합 스크립트가 만든 \\xHH 이스케이프를 되돌린다 (VM-4)."""
    return _UNESCAPE.sub(lambda m: chr(int(m.group(1), 16)), s)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class CaptureResult:
    """feed 한 번의 결과."""

    # 화면으로 보낼 문자열. 셸 통합 신호는 없다.
    screen: str
    # 이번 조각에서 끝난 실행 기록
    runs: tuple[RunRecord, ...]
    # 신호 없이 출력이 온 것을 이번에 처음 알아챘는가 (VM-6)
    no_integration: bool


class Capture:
    """한 PTY 세션의 출력 해석기. 세션이 새로 열리면 reset을 부른다."""

    def __init__(
        self,
        runs_cfg: RunsConfig,
        clock: Callable[[], str] = _now_iso,
        id_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        self._cfg = runs_cfg
        self._clock = clock
        # 기록 id는 server가 턴 순번을 알아 만든다 (IF-11). 없으면 r-0-n을 쓴다.
        self.id_factory: Callable[[], str] = id_factory or self._default_id
        self._counter = 0
        self.reset()

    # ------------------------------------------------------------ 상태

    def reset(self) -> None:
        """세션이 새로 시작될 때 해석 상태를 버린다. 기록 번호는 이어간다."""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending = ""
        self._alt = False
        self._used_alt = False
        self._cmd: Optional[str] = None
        self._running = False
        self._ts = ""
        self._buf: list[str] = []
        self._len = 0
        self._overflow = False
        self._tail: Deque[str] = deque(maxlen=self._cfg.tail_lines)
        self._partial = ""
        # 셸 통합이 동작하는지 가늠하는 상태 (VM-6)
        self._awaiting = False
        self._warned = False
        self._no_integration_hit = False
        # VM-5a 첫 프롬프트(A 신호) 전에 실행되는 줄은 셸 시작 스크립트(.profile 등)의 것이다.
        # 학습자가 친 명령이 아니므로 기록하지 않는다(실제 VM 시험, 2026-11-27).
        self._prompted = False

    def _default_id(self) -> str:
        self._counter += 1
        return f"r-0-{self._counter}"

    @property
    def running(self) -> bool:
        return self._running

    # ------------------------------------------------------------ 입력

    def note_input(self, data: str) -> None:
        """학습자 입력을 알린다. 줄바꿈이 들어오면 곧 신호가 와야 하는 상태가 된다 (VM-6)."""
        if not self._running and ("\r" in data or "\n" in data):
            self._awaiting = True

    def feed(self, chunk: bytes) -> CaptureResult:
        """바이트 조각 하나를 해석한다."""
        text = self._decoder.decode(chunk).replace("\x00", "")
        text = self._pending + text
        self._pending = ""
        self._no_integration_hit = False
        screen: list[str] = []
        runs: list[RunRecord] = []
        self._scan(text, screen, runs)
        return CaptureResult("".join(screen), tuple(runs), self._no_integration_hit)

    # ------------------------------------------------------------ 글자 흐름 해석

    def _scan(self, text: str, screen: list[str], runs: list[RunRecord]) -> None:
        i = 0
        while i < len(text):
            j = text.find(ESC, i)
            if j < 0:
                self._plain(text[i:], screen)
                return
            self._plain(text[i:j], screen)
            parsed = self._parse_escape(text, j)
            if parsed is None:
                # 신호가 아직 덜 왔다. 다음 조각과 이어 읽는다.
                self._pending = text[j:]
                return
            end, kind, payload = parsed
            raw = text[j:end]
            if kind == "osc" and payload.startswith("633;"):
                self._signal(payload[4:], runs)
            else:
                # 화면에는 그대로 보낸다. 기록에는 제어 신호가 들어가지 않는다.
                screen.append(raw)
                if kind == "csi":
                    self._note_alt_screen(raw)
            i = end

    @staticmethod
    def _parse_escape(text: str, j: int) -> Optional[tuple[int, str, str]]:
        """ESC로 시작하는 신호 하나의 (끝 위치, 종류, OSC 내용)을 돌려준다. 덜 왔으면 None."""
        n = len(text)
        if j + 1 >= n:
            return None
        c = text[j + 1]
        if c == "]":
            bel = text.find(BEL, j + 2)
            st = text.find(ST, j + 2)
            ends = [(k, w) for k, w in ((bel, 1), (st, 2)) if k >= 0]
            if ends:
                k, w = min(ends)
                return k + w, "osc", text[j + 2 : k]
            if n - j > _OSC_MAX:
                return j + 2, "other", ""
            return None
        if c == "[":
            k = j + 2
            while k < n:
                o = ord(text[k])
                if 0x40 <= o <= 0x7E:
                    return k + 1, "csi", ""
                if not (0x20 <= o <= 0x3F):
                    return j + 2, "other", ""
                k += 1
            if n - j > _CSI_MAX:
                return j + 2, "other", ""
            return None
        if c in "()*+-./#% ":
            # 글자 집합 선택처럼 한 글자가 더 붙는 신호
            if j + 2 >= n:
                return None
            return j + 3, "other", ""
        return j + 2, "other", ""

    def _note_alt_screen(self, raw: str) -> None:
        """ESC [ ? 1049 h 와 l 을 본다 (VM-7)."""
        if not (raw.startswith(ESC + "[?") and raw[-1] in "hl"):
            return
        if "1049" in raw[3:-1].split(";"):
            self._alt = raw[-1] == "h"
            if self._alt and self._running:
                self._used_alt = True

    def _plain(self, seg: str, screen: list[str]) -> None:
        if not seg:
            return
        screen.append(seg)
        if self._awaiting and not self._running and seg.strip():
            # 줄바꿈을 보낸 뒤 신호 없이 출력이 왔다
            self._awaiting = False
            if not self._warned:
                self._warned = True
                self._no_integration_hit = True
        if self._running and not self._alt:
            self._collect(seg)

    # ------------------------------------------------------------ 신호

    def _signal(self, body: str, runs: list[RunRecord]) -> None:
        kind, _, rest = body.partition(";")
        if kind in ("E", "C", "A", "D"):
            self._awaiting = False
            self._warned = False
        if kind == "A":
            self._prompted = True
        if not self._prompted and kind in ("E", "C", "D"):
            return  # VM-5a
        if kind == "E":
            # 앞 명령의 끝 신호가 사라졌다면 종료 코드 없이 닫는다
            self._close_unfinished(runs)
            self._cmd = unescape_command(rest)
        elif kind == "C":
            if self._cmd is not None and not self._running:
                self._start_run()
        elif kind == "D":
            if self._running:
                runs.append(self._finish(self._parse_exit(rest)))
            self._cmd = None
            self._alt = False

    @staticmethod
    def _parse_exit(s: str) -> Optional[int]:
        s = s.strip()
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        return None

    def _close_unfinished(self, runs: list[RunRecord]) -> None:
        if self._running:
            runs.append(self._finish(None))
        self._cmd = None

    def _start_run(self) -> None:
        self._running = True
        self._ts = self._clock()
        self._buf = []
        self._len = 0
        self._overflow = False
        self._tail = deque(maxlen=self._cfg.tail_lines)
        self._partial = ""
        self._used_alt = self._alt

    # ------------------------------------------------------------ 수집과 마무리

    def _collect(self, seg: str) -> None:
        cap = self._cfg.buffer_chars
        if not self._overflow:
            room = cap - self._len
            if len(seg) <= room:
                self._buf.append(seg)
                self._len += len(seg)
                return
            self._buf.append(seg[:room])
            self._len = cap
            self._overflow = True
            seg = seg[room:]
        # 상한을 넘은 뒤로는 마지막 tail_lines줄만 굴려 남긴다 (VM-5)
        parts = (self._partial + seg).split("\n")
        for line in parts[:-1]:
            self._tail.append(line)
        self._partial = parts[-1][-self._cfg.buffer_chars :]

    def _finish(self, exit_code: Optional[int]) -> RunRecord:
        cmd = self._cmd or ""
        if self._used_alt:
            # 전체화면 프로그램은 명령과 종료 코드만 남긴다 (VM-7)
            output, truncated = "", False
        else:
            raw = "".join(self._buf)
            if self._overflow:
                rolled = list(self._tail) + [self._partial]
                raw = raw + "\n" + "\n".join(rolled)
            output, cut = truncate_output(self._clean(raw), self._cfg)
            truncated = cut or self._overflow
        record = RunRecord(
            id=self.id_factory(),
            cmd=cmd,
            output=output,
            truncated=truncated,
            exit=exit_code,
            ts=self._ts,
        )
        self._running = False
        self._buf = []
        self._len = 0
        self._tail = deque(maxlen=self._cfg.tail_lines)
        self._partial = ""
        self._used_alt = False
        return record

    @staticmethod
    def _clean(text: str) -> str:
        """기록용 정리. 같은 줄을 덮어쓴 부분은 마지막 것만 남기고 제어 문자를 지운다."""
        text = text.replace("\r\n", "\n")
        lines = []
        for line in text.split("\n"):
            pieces = [p for p in line.split("\r") if p]
            lines.append(pieces[-1] if pieces else "")
        return _CONTROL.sub("", "\n".join(lines)).rstrip("\n")
