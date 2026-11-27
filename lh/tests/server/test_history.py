"""SV-24 사용한 명령 기록. 실행 기록이 잡힐 때 쌓이고 history 엔드포인트가 묶어 돌려준다."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Optional

from lh.core.types import Challenge, Mode, RunRecord

from .harness import Harness


def run_rec(n: int, cmd: str, exit_: Optional[int] = 0) -> RunRecord:
    return RunRecord(id=f"r-1-{n}", cmd=cmd, output="secret out", truncated=False, exit=exit_, ts=f"2026-11-27T10:00:{n:02d}+00:00")


def test_sv24_only_exit_zero_and_nonempty_are_logged(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            sub = h.sub()
            sub.on_run(run_rec(1, "ls -l", 0))
            sub.on_run(run_rec(2, "cat nope", 1))
            sub.on_run(run_rec(3, "sleep 9", None))
            sub.on_run(run_rec(4, "   ", 0))
            code, b = await h.get("/api/s/subj/history")
            assert code == 200
            assert [g["key"] for g in b["groups"]] == ["ls"]
            assert "output" not in (sub.paths.commands.read_text(encoding="utf-8"))

    from .harness import run

    run(body())


def test_sv24_sql_form_stores_unwrapped_statement(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            sub = h.sub()
            ch = Challenge("unit", "select 1", "sql:select 1", "a1", form="sql")
            sub.slot(Mode.PRACTICE).state = replace(sub.slot(Mode.PRACTICE).state, challenge=ch)
            sub.on_run(run_rec(1, 'sql "select * from t where a = \\"x\\""'))
            _, b = await h.get("/api/s/subj/history")
            assert b["groups"][0]["key"] == "SELECT"
            assert b["groups"][0]["items"][0]["cmd"] == 'select * from t where a = "x"'

    from .harness import run

    run(body())


def test_sv24_mode_filter_and_no_state_change(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            sub = h.sub()
            sub.input_mode = Mode.PRACTICE
            sub.on_run(run_rec(1, "ls"))
            sub.input_mode = Mode.SANDBOX
            sub.on_run(run_rec(2, "pwd"))
            before = {m: (sub.slot(m).state.seq, sub.slot(m).rev) for m in Mode}
            _, both = await h.get("/api/s/subj/history")
            _, p = await h.get("/api/s/subj/history?mode=practice")
            _, s = await h.get("/api/s/subj/history?mode=sandbox")
            assert [g["key"] for g in both["groups"]] == ["pwd", "ls"]
            assert [g["key"] for g in p["groups"]] == ["ls"] and [g["key"] for g in s["groups"]] == ["pwd"]
            assert before == {m: (sub.slot(m).state.seq, sub.slot(m).rev) for m in Mode}
            code, _ = await h.get("/api/s/subj/history?mode=bogus")
            assert code == 422

    from .harness import run

    run(body())


def test_sv24_history_requires_token_and_known_subject(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            code, b = await h.get("/api/s/subj/history", token=None)
            assert code == 401 and b["error"] == "E_AUTH"
            code, _ = await h.get("/api/s/nope/history")
            assert code == 404 or code == 400

    from .harness import run

    run(body())


def test_SV_24_sql_wrapper_is_sql_whatever_the_challenge_form():
    # 과제 form이 cmd여도 학습자가 sql 감싸개를 쳤으면 SQL 묶음으로 남는다(2026-11-27)
    from lh.core.sqlwrap import unwrap_sql

    assert unwrap_sql('sql "SELECT 1"') == "SELECT 1"
    assert unwrap_sql("ls -l") is None
