"""ME-1, ME-2, ME-3, ME-3a 와 atomic."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from lh.core.defaults import load_config
from lh.core.machine import new_state
from lh.core.types import CardStatus, Phase
from lh.memory import atomic
from lh.memory.cycle import load_or_recover, read_cycle, write_cycle
from lh.memory.paths import StatePaths
from lh.memory.turnlog import TurnLog

from .helpers import combo_ch, rec, unit_ch

CFG = load_config(
    {
        "areas": [{"id": "a1", "label": "Area One"}, {"id": "a2", "label": "Area Two"}],
        "prompts": {"fallback": "x"},
    }
)


def paths(tmp_path: Path) -> StatePaths:
    return StatePaths(tmp_path / "_state")


def test_atomic_write_replaces_without_leftover(tmp_path: Path) -> None:
    p = tmp_path / "d" / "f.txt"
    atomic.write(p, "one")
    atomic.write(p, "two")
    assert p.read_text(encoding="utf-8") == "two"
    assert [x.name for x in p.parent.iterdir()] == ["f.txt"]


def test_atomic_write_failure_keeps_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "f.txt"
    atomic.write(p, "keep")

    def boom(*_a: object) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic.write(p, "new")
    monkeypatch.undo()
    assert p.read_text(encoding="utf-8") == "keep"
    assert [x.name for x in tmp_path.iterdir()] == ["f.txt"]


def test_ME_1_append_fsyncs_and_never_rewrites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (calls.append(fd), real(fd))[1])
    log = TurnLog(paths(tmp_path).turns)
    log.append(rec(1, challenge=unit_ch()))
    first = log.path.read_bytes()
    log.append(rec(2, challenge=unit_ch()))
    assert calls, "append must fsync"
    assert log.path.read_bytes().startswith(first)
    assert [r.seq for r in log.read()] == [1, 2]
    assert log.path.read_bytes().count(b"\n") == 2


def test_ME_2_torn_last_line_is_skipped_with_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    log = TurnLog(paths(tmp_path).turns)
    log.append(rec(1, challenge=unit_ch()))
    log.append(rec(2, challenge=unit_ch()))
    raw = log.path.read_bytes()
    log.path.write_bytes(raw + b'{"schema":1,"seq":3,"ts":"2026')  # 전원 차단 흉내
    with caplog.at_level(logging.WARNING, logger="lh.memory.turnlog"):
        recs = log.read()
    assert [r.seq for r in recs] == [1, 2]
    assert any("마지막 줄" in m for m in caplog.messages)


def test_ME_2_append_after_torn_line_does_not_merge(tmp_path: Path) -> None:
    log = TurnLog(paths(tmp_path).turns)
    log.append(rec(1, challenge=unit_ch()))
    log.path.write_bytes(log.path.read_bytes() + b'{"seq":2,')
    log.append(rec(3, challenge=unit_ch()))
    assert [r.seq for r in log.read()] == [1, 3]


def test_ME_3_cycle_json_stores_no_busy_or_vm(tmp_path: Path) -> None:
    p = paths(tmp_path)
    st = new_state("subj", CFG)
    write_cycle(p, st)
    data = json.loads(p.cycle.read_text(encoding="utf-8"))
    assert "busy" not in data and "vm" not in data
    assert read_cycle(p) == st


def test_ME_3a_missing_cycle_json_is_rebuilt_from_last_record(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    log.append(rec(1, "system", unit_ch("u1"), phase_before=Phase.IDLE, phase_after=Phase.UNIT_RUN))
    log.append(rec(2, "submit", unit_ch("u1"), verdict="wrong", learner="my words"))
    st = load_or_recover(p, CFG, "subj", ())
    assert (st.seq, st.phase) == (2, Phase.UNIT_EXPLAIN)
    assert st.challenge == unit_ch("u1")
    assert st.last_verdict is not None and st.last_verdict.verdict.value == "wrong"
    assert st.runs == () and st.busy is False
    assert read_cycle(p) == st, "복구한 상태는 cycle.json에 다시 써야 한다"


def test_ME_3a_corrupt_cycle_json_is_rebuilt(tmp_path: Path) -> None:
    p = paths(tmp_path)
    TurnLog(p.turns).append(rec(1, "system", unit_ch(), phase_after=Phase.UNIT_RUN))
    p.cycle.parent.mkdir(parents=True, exist_ok=True)
    p.cycle.write_text("{not json", encoding="utf-8")
    assert load_or_recover(p, CFG, "subj", ()).seq == 1


def test_ME_3a_lower_seq_cycle_json_is_rebuilt(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    for i in (1, 2, 3):
        log.append(rec(i, challenge=unit_ch(), phase_after=Phase.UNIT_EXPLAIN))
    from dataclasses import replace

    write_cycle(p, replace(new_state("subj", CFG), seq=1))
    st = load_or_recover(p, CFG, "subj", ())
    assert st.seq == 3 and st.phase is Phase.UNIT_EXPLAIN


def test_ME_3a_current_cycle_json_is_kept(tmp_path: Path) -> None:
    p = paths(tmp_path)
    TurnLog(p.turns).append(rec(1, challenge=unit_ch()))
    from dataclasses import replace

    mine = replace(new_state("subj", CFG), seq=1, notice="keep me")
    write_cycle(p, mine)
    assert load_or_recover(p, CFG, "subj", ()).notice == "keep me"


def test_ME_3a_empty_log_and_no_cycle_gives_new_state(tmp_path: Path) -> None:
    st = load_or_recover(paths(tmp_path), CFG, "subj", ())
    assert st == new_state("subj", CFG)


def test_ME_3a_verdict_survives_hint_record_but_not_a_new_challenge(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    log.append(rec(1, "submit", unit_ch("u1"), verdict="partial"))
    log.append(rec(2, "hint", unit_ch("u1"), hint_rung=1))
    st = load_or_recover(p, CFG, "subj", ())
    assert st.last_verdict is not None and st.last_verdict.verdict.value == "partial"
    assert st.hint_rung == 1
    p2 = paths(tmp_path / "other")
    log2 = TurnLog(p2.turns)
    log2.append(rec(1, "submit", unit_ch("u1"), verdict="correct"))
    log2.append(rec(2, "next", unit_ch("u2"), phase_after=Phase.UNIT_RUN))
    assert load_or_recover(p2, CFG, "subj", ()).last_verdict is None


def test_ME_3a_area_current_ignores_warmup_challenge(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    log.append(rec(1, "next", unit_ch("u9", area="a2")))
    log.append(rec(2, "system", unit_ch("u1", "warmup", area="a1"), phase_after=Phase.WARMUP_PREDICT))
    assert load_or_recover(p, CFG, "subj", ()).area_current == "a2"


def test_ME_3a_areas_done_is_derived_from_cards(tmp_path: Path) -> None:
    from lh.core.types import Card, CardKind

    def combo(key: str) -> Card:
        return Card(key, CardKind.COMBO, "a1", CardStatus.VERIFIED, "t", "t", "t", 0, (), None, ())

    p = paths(tmp_path)
    TurnLog(p.turns).append(rec(1, challenge=combo_ch()))
    st = load_or_recover(p, CFG, "subj", (combo("c1"), combo("c2")))
    assert [a.done for a in st.areas] == [True, False]
