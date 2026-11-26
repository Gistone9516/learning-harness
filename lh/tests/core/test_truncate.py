"""truncate 테스트 (CO-22)."""
from __future__ import annotations

import time

from lh.core.truncate import truncate_output
from lh.tests.core.helpers import make_cfg

R = make_cfg().runs


def test_CO_22_short_output_is_untouched():
    text = "a\nb\nc\n"
    assert truncate_output(text, R) == (text, False)


def test_CO_22_long_line_is_cut_with_ellipsis():
    out, cut = truncate_output("x" * 501 + "\nshort", R)
    assert cut and out.split("\n")[0] == "x" * 500 + "…" and out.endswith("short")
    out, cut = truncate_output("x" * 500, R)
    assert not cut


def test_CO_22_line_count_keeps_head_and_tail():
    lines = [f"L{i}" for i in range(100)]
    out, cut = truncate_output("\n".join(lines), R)
    got = out.split("\n")
    assert cut
    assert got[:40] == lines[:40] and got[-20:] == lines[-20:]
    assert got[40] == "… (40줄 생략) …"
    assert len(got) == 61


def test_CO_22_exactly_head_plus_tail_lines_is_not_cut():
    text = "\n".join(f"L{i}" for i in range(60))
    assert truncate_output(text, R) == (text, False)


def test_CO_22_total_chars_cap_cuts_from_the_front():
    text = "\n".join("y" * 100 for _ in range(55))  # 줄 수는 한도 안, 글자는 5499
    cfg = make_cfg(runs={"max_chars": 1000})
    out, cut = truncate_output(text, cfg.runs)
    assert cut and len(out) == 1000 and out == text[:1000]


def test_CO_22_five_megabyte_single_line():
    text = "z" * (5 * 1024 * 1024)
    t0 = time.perf_counter()
    out, cut = truncate_output(text, R)
    assert cut and len(out) <= R.max_chars
    assert out == "z" * 500 + "…"
    assert time.perf_counter() - t0 < 2.0


def test_CO_22_config_values_are_used():
    cfg = make_cfg(runs={"head_lines": 1, "tail_lines": 1, "line_chars": 3})
    out, cut = truncate_output("abcdef\n2\n3\n4\nend", cfg.runs)
    assert out.split("\n") == ["abc…", "… (3줄 생략) …", "end"] and cut
