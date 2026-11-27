"""사용한 명령 기록 (ME-29, IF-38). 오류 없이 끝난 명령만 한 줄씩 덧붙이고 출력은 담지 않는다."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from lh.core.types import FORM_DEFAULT, UNIT_FORMS, Mode, parse_ts

from . import atomic

log = logging.getLogger("lh.memory.commandlog")


@dataclass(frozen=True)
class CommandEntry:
    """IF-38 CommandEntry. cmd는 form이 sql이면 감싸개를 벗긴 문장이다."""

    cmd: str
    form: str
    mode: Mode
    ts: str

    def to_dict(self) -> dict[str, Any]:
        return {"cmd": self.cmd, "form": self.form, "mode": self.mode.value, "ts": self.ts}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CommandEntry":
        cmd, ts = d["cmd"], d["ts"]
        if not isinstance(cmd, str) or not isinstance(ts, str) or not cmd.strip():
            raise ValueError("bad command entry")
        parse_ts(ts)
        form = d.get("form") or FORM_DEFAULT
        if form not in UNIT_FORMS:
            raise ValueError("bad form")
        return cls(cmd=cmd, form=form, mode=Mode(d.get("mode") or Mode.PRACTICE.value), ts=ts)


def group_key(entry: CommandEntry) -> str:
    """묶음 이름. sql은 문장의 첫 키워드를 대문자로, 그 밖에는 명령의 첫 낱말이다."""
    words = entry.cmd.split()
    if not words:
        return ""
    return words[0].upper() if entry.form == "sql" else words[0]


def _later(a: str, b: str) -> str:
    return b if parse_ts(b) >= parse_ts(a) else a


class CommandLog:
    """_state/commands.jsonl 하나. 추가 전용이고 묶음은 읽을 때 만든다."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def append(self, entry: CommandEntry) -> None:
        """ME-29 JSON 한 줄을 쓰고 fsync까지 마친 뒤 돌아온다."""
        line = json.dumps(entry.to_dict(), ensure_ascii=False, separators=(",", ":"))
        atomic.append_line(self.path, line)

    def read(self) -> list[CommandEntry]:
        """깨진 줄은 건너뛰고 경고를 남긴다 (ME-2와 같은 규칙)."""
        if not self.path.exists():
            return []
        lines = self.path.read_bytes().decode("utf-8", errors="replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        out: list[CommandEntry] = []
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                out.append(CommandEntry.from_dict(json.loads(line)))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                where = "마지막 줄" if i == len(lines) else f"{i}번째 줄"
                log.warning("명령 기록 %s이 깨져 건너뜀: %s (%s)", where, self.path, type(e).__name__)
        return out

    def history(self, mode: Optional[Mode] = None) -> list[dict[str, Any]]:
        """IF-38 HistoryReply의 groups. mode가 없으면 두 모드를 합친다. groups와 items는 last 내림차순이다."""
        groups: dict[str, dict[str, Any]] = {}
        for e in self.read():
            if mode is not None and e.mode is not mode:
                continue
            g = groups.setdefault(group_key(e), {"key": group_key(e), "form": e.form, "count": 0, "last": e.ts, "items": {}})
            g["count"] += 1
            if parse_ts(e.ts) >= parse_ts(g["last"]):
                g["form"] = e.form  # 묶음의 form은 가장 최근 항목의 form이다
            g["last"] = _later(g["last"], e.ts)
            it = g["items"].setdefault(e.cmd, {"cmd": e.cmd, "count": 0, "last": e.ts})
            it["count"] += 1
            it["last"] = _later(it["last"], e.ts)
        out = []
        for g in groups.values():
            g["items"] = sorted(g["items"].values(), key=lambda x: parse_ts(x["last"]), reverse=True)
            out.append(g)
        out.sort(key=lambda x: parse_ts(x["last"]), reverse=True)
        return out
