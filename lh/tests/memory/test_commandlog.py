"""IF-38 CommandEntry와 HistoryReply, ME-29 명령 기록 파일."""
from __future__ import annotations

from pathlib import Path

from lh.core.sqlwrap import unwrap_sql
from lh.core.types import Mode
from lh.memory.commandlog import CommandEntry, CommandLog


def e(cmd: str, t: int, form: str = "cmd", mode: Mode = Mode.PRACTICE) -> CommandEntry:
    return CommandEntry(cmd=cmd, form=form, mode=mode, ts=f"2026-11-27T10:00:{t:02d}+00:00")


def test_me29_append_and_read_roundtrip(tmp_path: Path) -> None:
    log = CommandLog(tmp_path / "_state" / "commands.jsonl")
    assert log.read() == []
    log.append(e("ls -l", 1))
    log.append(e("SELECT 1", 2, form="sql", mode=Mode.SANDBOX))
    assert log.read() == [e("ls -l", 1), e("SELECT 1", 2, form="sql", mode=Mode.SANDBOX)]
    raw = (tmp_path / "_state" / "commands.jsonl").read_text(encoding="utf-8")
    assert "output" not in raw and raw.count("\n") == 2


def test_me29_torn_and_broken_lines_are_skipped(tmp_path: Path) -> None:
    f = tmp_path / "commands.jsonl"
    log = CommandLog(f)
    log.append(e("ls", 1))
    with open(f, "ab") as fh:
        fh.write(b'{"cmd":"cat","form":"cmd","mo')  # 끊긴 마지막 줄
    assert [x.cmd for x in log.read()] == ["ls"]
    log.append(e("pwd", 2))  # 끊긴 줄 뒤에도 새 줄이 따로 붙는다
    assert [x.cmd for x in log.read()] == ["ls", "pwd"]
    f.write_bytes(f.read_bytes() + b'{"cmd":"","form":"cmd","mode":"practice","ts":"x"}\nnot json\n')
    assert [x.cmd for x in log.read()] == ["ls", "pwd"]


def test_if38_grouping_key_count_and_order(tmp_path: Path) -> None:
    log = CommandLog(tmp_path / "c.jsonl")
    for x in (e("ls -l", 1), e("grep a f", 2), e("ls -l", 3), e("ls /etc", 4), e("grep a f", 5), e("ls -l", 6)):
        log.append(x)
    g = log.history()
    assert [x["key"] for x in g] == ["ls", "grep"]
    ls = g[0]
    assert ls["count"] == 4 and ls["last"].endswith(":06+00:00")
    assert [(i["cmd"], i["count"]) for i in ls["items"]] == [("ls -l", 3), ("ls /etc", 1)]
    assert set(ls) == {"key", "form", "count", "last", "items"} and set(ls["items"][0]) == {"cmd", "count", "last"}


def test_if38_sql_group_key_is_first_keyword_uppercased(tmp_path: Path) -> None:
    log = CommandLog(tmp_path / "c.jsonl")
    log.append(e("select * from t", 1, form="sql"))
    log.append(e("SELECT 2", 2, form="sql"))
    log.append(e("insert into t values (1)", 3, form="sql"))
    log.append(e("select this", 4))  # form이 cmd이면 첫 낱말 그대로
    g = {x["key"]: x for x in log.history()}
    assert set(g) == {"SELECT", "INSERT", "select"}
    assert g["SELECT"]["count"] == 2 and g["SELECT"]["form"] == "sql" and g["select"]["form"] == "cmd"


def test_if38_history_mode_filter_and_empty(tmp_path: Path) -> None:
    log = CommandLog(tmp_path / "c.jsonl")
    assert log.history() == []
    log.append(e("ls", 1, mode=Mode.PRACTICE))
    log.append(e("pwd", 2, mode=Mode.SANDBOX))
    assert [x["key"] for x in log.history(Mode.PRACTICE)] == ["ls"]
    assert [x["key"] for x in log.history(Mode.SANDBOX)] == ["pwd"]
    assert [x["key"] for x in log.history()] == ["pwd", "ls"]


def test_if38_unwrap_sql_single_rule() -> None:
    assert unwrap_sql('sql "SELECT 1"') == "SELECT 1"
    assert unwrap_sql('sql "SELECT \\"a\\" FROM t"') == 'SELECT "a" FROM t'
    assert unwrap_sql("ls") is None and unwrap_sql('sql "a" extra') is None
