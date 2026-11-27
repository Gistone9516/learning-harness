"""provision 테스트 (VM-4, 8절). bash가 없으면 구문 검사류는 건너뛴다."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from lh.vm.capture import unescape_command

PROV = Path(__file__).resolve().parents[2] / "vm" / "provision"
SH = PROV / "lh-shell.sh"
BASH = shutil.which("bash")

needs_bash = pytest.mark.skipif(BASH is None, reason="bash 없음")


def test_VM_4_script_emits_the_three_signals_and_prompt_marker():
    s = SH.read_text(encoding="utf-8")
    for needle in (r"\033]633;E;%s\007", r"\033]633;C\007", r"\033]633;D;%s\007", r"\033]633;A\007"):
        assert needle in s, needle
    assert "\r\n" not in s


@needs_bash
def test_VM_4_script_has_valid_bash_syntax():
    r = subprocess.run([BASH, "-n", str(SH)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@needs_bash
def test_VM_4_escape_function_escapes_semicolon_backslash_and_control_keeps_utf8():
    script = (
        f'source "{SH.as_posix()}"; trap - DEBUG; '
        "__lh_escape $'a;b\\\\c\\nd\\te 한글'; printf '<%s>' \"$__LH_ESCAPED\""
    )
    # 윈도우 명령줄 인용이 역슬래시를 망가뜨리지 않게 스크립트는 환경 변수로 넘긴다
    env = {**os.environ, "LH_T": script, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run(
        [BASH, "--norc", "-ic", 'eval "$LH_T"'],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    out = r.stdout
    assert "<a\\x3bb\\x5cc\\x0ad\\x09e 한글>" in out, (out, r.stderr)
    assert unescape_command("a\\x3bb\\x5cc\\x0ad\\x09e 한글") == "a;b\\c\nd\te 한글"


@needs_bash
def test_VM_4_script_does_nothing_in_non_interactive_shell():
    script = f'source "{SH.as_posix()}"; declare -F __lh_escape >/dev/null && echo defined || echo none'
    r = subprocess.run([BASH, "--norc", "-c", script], capture_output=True, text=True)
    assert r.stdout.strip() == "none"


def test_VM_8_readme_lists_the_four_steps_in_order():
    s = (PROV / "README.md").read_text(encoding="utf-8")
    heads = [ln for ln in s.splitlines() if ln.startswith("## ")]
    assert [h.split(".")[0] for h in heads] == ["## 1", "## 2", "## 3", "## 4"]
    for word in ("learner", "probe", "lh-shell.sh", ".bashrc", "호스트 전용", "clean"):
        assert word in s


@needs_bash
def test_VM_4_real_bash_signals_are_parsed_by_capture():
    """실제 bash가 낸 신호를 capture가 읽어 명령, 출력, 종료 코드를 되찾는다."""
    from lh.vm.capture import Capture

    from .helpers import make_runs

    inp = f'source "{SH.as_posix()}"\necho \'a;b\' 한글\nfalse\n\nexit\n'
    r = subprocess.run([BASH, "--norc", "-i"], input=inp.encode("utf-8"), capture_output=True)
    # 파이프로 돌린 bash는 프롬프트를 stderr로 낸다. 실제 PTY에서는 한 흐름이라 첫 프롬프트 신호를 앞에 둔다(VM-5a).
    runs = list(Capture(make_runs()).feed(b"\x1b]633;A\x07" + r.stdout).runs)
    assert [(x.cmd, x.output, x.exit) for x in runs[:2]] == [
        ("echo 'a;b' 한글", "a;b 한글", 0),
        ("false", "", 1),
    ]


SQL_WRAPPER = PROV / "sql"
DB_DIR = PROV / "db"


def test_VM_17_sql_wrapper_runs_mysql_table_mode_as_config_file_user():
    s = SQL_WRAPPER.read_text(encoding="utf-8")
    assert "mysql" in s and "-t" in s and '-e "$*"' in s and "--defaults-extra-file" in s
    assert "\r\n" not in s and s.startswith("#!")


@needs_bash
def test_VM_17_sql_wrapper_has_valid_syntax_and_usage_exit(tmp_path):
    r = subprocess.run([BASH, "-n", str(SQL_WRAPPER)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([BASH, str(SQL_WRAPPER)], capture_output=True, text=True)
    assert r.returncode == 2


@needs_bash
def test_VM_17_sql_wrapper_passes_mysql_exit_code_through(tmp_path):
    fake = tmp_path / "mysql"
    fake.write_text('#!/usr/bin/env bash\necho "$@" > "$OUT"\nexit 7\n', encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    cnf = tmp_path / "c.cnf"
    cnf.write_text("[client]\n", encoding="utf-8")
    out = tmp_path / "out.txt"
    env = {**os.environ, "PATH": f"{tmp_path.as_posix()}:{os.environ['PATH']}", "LH_SQL_CNF": cnf.as_posix(),
           "OUT": out.as_posix()}
    r = subprocess.run([BASH, str(SQL_WRAPPER), "SELECT 1", "FROM x"], capture_output=True, text=True, env=env)
    assert r.returncode == 7, r.stderr
    got = out.read_text(encoding="utf-8")
    assert "-t lab -e SELECT 1 FROM x" in got and "--defaults-extra-file=" in got


def test_VM_20_sample_db_has_three_tables_with_few_rows_and_is_lab_only():
    s = (DB_DIR / "lab-db.sql").read_text(encoding="utf-8")
    for t in ("students", "courses", "enrollments"):
        assert f"CREATE TABLE {t}" in s
    assert "CREATE DATABASE lab" in s
    assert s.count("INSERT INTO") == 3


def test_VM_20_db_readme_covers_required_steps():
    s = (PROV / "README-db.md").read_text(encoding="utf-8")
    for word in ("lh-lab", "mysql-server", "python3", "lab-db.sql", "lab.*", "/usr/local/bin/sql",
                 "lab-scripts", "호스트 전용", "clean"):
        assert word in s, word


def test_VM_20_lab_scripts_compile():


    for f in (DB_DIR / "scripts").glob("*.py"):
        compile(f.read_text(encoding="utf-8"), str(f), "exec")
    assert len(list((DB_DIR / "scripts").glob("*.py"))) == 2
