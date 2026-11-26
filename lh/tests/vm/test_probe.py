"""probe 테스트 (VM-8..VM-11)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from lh.core.types import VmState
from lh.core.defaults import REFERENCE_MAX_CHARS
from lh.vm.fake import FakeTransport
from lh.vm.probe import Prober, fill_template, trim_sections, valid_token

from .helpers import VM_CFG, run


def prober(handler, state=VmState.READY, refs: Optional[Path] = None, **kw):
    t = FakeTransport(handler)
    return Prober(t, VM_CFG, lambda: state, refs, **kw), t


def test_VM_9_token_format():
    for ok in ("ls", "git", "a.b", "x+y", "a-b_c9"[:3], "A1"):
        assert valid_token(ok), ok
    for bad in ("", "a b", "a;b", "$(x)", "a/b", "a`b`", "한글", "a\n", "-- x"):
        assert not valid_token(bad), bad


def test_VM_9_invalid_token_is_false_and_never_reaches_vm():
    p, t = prober(lambda c, u, s: (0, ""))
    assert run(p.unit_exists("a;rm -rf /")) is False
    assert t.calls == []


def test_VM_9_exit_code_decides_and_uses_probe_user_channel():
    p, t = prober(lambda c, u, s: (0, "") if c == "check -- ls" else (1, ""))
    assert run(p.unit_exists("ls")) is True
    assert run(p.unit_exists("nope")) is False
    assert t.calls[0][:2] == ("check -- ls", "probe")


def test_VM_9_not_ready_is_none():
    for st in (VmState.CONNECTING, VmState.DISCONNECTED, VmState.RESETTING, VmState.ABSENT):
        p, t = prober(lambda c, u, s: (0, ""), state=st)
        assert run(p.unit_exists("ls")) is None
        assert t.calls == []


def test_VM_9_transport_failure_is_none():
    def boom(c, u, s):
        from lh.vm.ports import TransportError

        raise TransportError("x")

    p, _ = prober(boom)
    assert run(p.unit_exists("ls")) is None


def test_VM_10_templates_fill_token_and_sub():
    assert fill_template("m {token}-{sub}", "git", "log") == "m git-log"
    assert fill_template("m {token}-{sub}", "ls", None) is None
    assert fill_template("{token} --help", "ls", None) == "ls --help"


def test_VM_10_first_non_empty_result_wins_and_sub_templates_skip_without_sub():
    seen: list[str] = []

    def h(c, u, s):
        seen.append(c)
        return (0, "  \n") if c == "ref ls" else (0, "usage: ls")

    p, _ = prober(h)
    assert run(p.reference("ls")) == "usage: ls"
    # sub가 없으니 첫 틀은 건너뛰고, 빈 출력인 둘째 다음 셋째를 부른다
    assert seen == ["ref ls", "ls --help"]


def test_VM_10_sub_template_used_when_unit_has_second_token():
    p, t = prober(lambda c, u, s: (0, "page") if c == "ref git-log" else (0, ""))
    assert run(p.reference("git  log --oneline")) == "page"
    assert [c[0] for c in t.calls] == ["ref git-log"]


def test_VM_10_invalid_sub_is_treated_as_missing():
    p, t = prober(lambda c, u, s: (0, "x"))
    run(p.reference("git $(x)"))
    assert [c[0] for c in t.calls] == ["ref git"]


def test_VM_10_all_empty_is_none_and_invalid_first_token_is_none():
    p, t = prober(lambda c, u, s: (0, ""))
    assert run(p.reference("ls")) is None
    p2, t2 = prober(lambda c, u, s: (0, "x"))
    assert run(p2.reference("a;b")) is None and t2.calls == []


def test_VM_10_not_ready_is_none():
    p, t = prober(lambda c, u, s: (0, "x"), state=VmState.DISCONNECTED)
    assert run(p.reference("ls")) is None and t.calls == []


def test_VM_10_combo_gets_each_unit_and_splits_budget_equally():
    big = "NAME\n" + "x" * 5000

    def h(c, u, s):
        return (0, big if "alpha" in c else "B" * 5000 if "beta" in c else "C" * 5000)

    p, _ = prober(h)
    out = run(p.reference_for_uses(["alpha", "beta", "gamma"]))
    assert out is not None and len(out) <= REFERENCE_MAX_CHARS
    parts = out.split("\n\n")
    assert len(parts) == 3
    assert parts[0].startswith("NAME")
    assert abs(len(parts[1]) - len(parts[2])) <= 1
    assert len(parts[1]) > 700


def test_VM_10_combo_skips_units_without_reference():
    p, _ = prober(lambda c, u, s: (0, "doc") if "beta" in c else (0, ""))
    assert run(p.reference_for_uses(["alpha", "beta"])) == "doc"
    p2, _ = prober(lambda c, u, s: (0, ""))
    assert run(p2.reference_for_uses(["alpha", "beta"])) is None


def test_VM_11_sections_keep_first_three_and_drop_preamble():
    text = (
        "LS(1)   User Commands   LS(1)\n\nNAME\n  ls - list\n\nSYNOPSIS\n  ls [OPTION]\n\n"
        "DESCRIPTION\n  lists things\n\nAUTHOR\n  someone\n"
    )
    out = trim_sections(text)
    assert out.startswith("NAME") and "DESCRIPTION" in out
    assert "AUTHOR" not in out and "User Commands" not in out


def test_VM_11_indented_or_mixed_case_lines_are_not_headings():
    text = "Intro\n  NAME\nmore\nSee Also\n"
    assert trim_sections(text) == text.rstrip()


def test_VM_11_no_heading_means_first_2500_chars():
    assert trim_sections("a" * 4000) == "a" * 2500


def test_VM_11_man_style_output_capped_at_2500():
    text = "NAME\n" + "n" * 4000 + "\nSYNOPSIS\nS\nDESCRIPTION\nD\n"
    out = trim_sections(text)
    assert len(out) == 2500


def test_VM_11_result_is_cached_in_state_refs(tmp_path: Path):
    refs = tmp_path / "_state" / "refs"
    p, t = prober(lambda c, u, s: (0, "NAME\nbody"), refs=refs)
    assert run(p.reference("ls")) == "NAME\nbody"
    assert len(list(refs.glob("*.txt"))) == 1
    n = len(t.calls)
    assert run(p.reference("ls")) == "NAME\nbody"
    assert len(t.calls) == n
    # 공백만 다른 같은 단위도 같은 캐시를 쓴다
    assert run(p.reference(" ls ")) == "NAME\nbody"
    assert len(t.calls) == n


def test_VM_11_cache_works_even_when_vm_is_gone_after_first_fetch(tmp_path: Path):
    refs = tmp_path / "refs"
    p, _ = prober(lambda c, u, s: (0, "doc"), refs=refs)
    run(p.reference("ls"))
    p2 = Prober(FakeTransport(lambda c, u, s: (_ for _ in ()).throw(AssertionError)), VM_CFG,
                lambda: VmState.READY, refs)
    assert run(p2.reference("ls")) == "doc"


def test_VM_11_none_result_is_not_cached(tmp_path: Path):
    refs = tmp_path / "refs"
    p, _ = prober(lambda c, u, s: (0, ""), refs=refs)
    assert run(p.reference("ls")) is None
    assert not refs.exists() or not list(refs.glob("*"))


def test_VM_11_time_limit_returns_none():
    class Slow(FakeTransport):
        async def run(self, cmd, *, user, timeout, stdin=None):
            await asyncio.sleep(1)
            return 0, "late"

    p = Prober(Slow(), VM_CFG, lambda: VmState.READY, None, timeout_s=0.05)
    assert run(p.reference("ls")) is None
