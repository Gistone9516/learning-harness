"""도착지 설명이 기억 쪽에 미치는 영향 (CO-4b 카드 불변, CO-4d giveup, ME-3a 되살리기)."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from lh.core.defaults import load_config
from lh.core.types import Arrival, ArrivalSection, CardStatus, Phase
from lh.memory.cards import derive_cards
from lh.memory.cycle import load_or_recover
from lh.memory.paths import StatePaths
from lh.memory.turnlog import TurnLog

from .helpers import rec, unit_ch

CFG = load_config({"areas": [{"id": "a1", "label": "A"}, {"id": "a2", "label": "B"}]})
ARR = Arrival("sum", (ArrivalSection("t", "line1\nline2"),), ("sum",))


def test_CO_4b_arrive_turn_does_not_change_card_status_or_fails():
    base = [rec(1, "submit", unit_ch(), "correct")]
    after = base + [replace(rec(2, "arrive", unit_ch(), phase_before=Phase.UNIT_EXPLAIN), arrival=ARR)]
    a = derive_cards(base)["u1"]
    b = derive_cards(after)["u1"]
    assert (b.status, b.fails, b.last_verified) == (a.status, a.fails, a.last_verified)
    assert b.status is CardStatus.VERIFIED and b.last_seen != a.last_seen  # 본 시각만 갱신된다


def test_CO_4b_arrive_turn_after_a_wrong_keeps_failed_state():
    recs = [
        rec(1, "submit", unit_ch(), "wrong"),
        rec(2, "submit", unit_ch(), "wrong"),
        rec(3, "reveal_confirm", unit_ch(), hint_rung=3),
        replace(rec(4, "arrive", unit_ch(), hint_rung=3), arrival=ARR),
    ]
    c = derive_cards(recs)["u1"]
    assert c.status is CardStatus.FAILED and c.fails == 3


def test_CO_4d_giveup_counts_like_a_reveal_and_fails_the_card():
    c = derive_cards([rec(1, "giveup", unit_ch(), hint_rung=3)])["u1"]
    assert c.status is CardStatus.FAILED and c.fails == 1


def test_ME_3a_recovery_restores_arrival_from_last_record(tmp_path: Path) -> None:
    p = StatePaths(tmp_path / "_state")
    log = TurnLog(p.turns)
    log.append(rec(1, "system", unit_ch("u1"), phase_before=Phase.IDLE, phase_after=Phase.UNIT_RUN))
    log.append(rec(2, "submit", unit_ch("u1"), verdict="correct", learner="words"))
    log.append(replace(rec(3, "arrive", unit_ch("u1")), arrival=ARR))
    st = load_or_recover(p, CFG, "subj", ())
    assert st.arrival == ARR and st.seq == 3 and st.phase is Phase.UNIT_EXPLAIN
    assert st.last_verdict is not None and st.last_verdict.verdict.value == "correct"


def test_ME_3a_recovery_after_new_challenge_has_no_arrival(tmp_path: Path) -> None:
    p = StatePaths(tmp_path / "_state")
    log = TurnLog(p.turns)
    log.append(replace(rec(1, "arrive", unit_ch("u1")), arrival=ARR))
    log.append(rec(2, "next", unit_ch("u2"), phase_after=Phase.UNIT_RUN))
    assert load_or_recover(p, CFG, "subj", ()).arrival is None


def test_ME_3a_old_records_without_arrival_still_load(tmp_path: Path) -> None:
    p = StatePaths(tmp_path / "_state")
    TurnLog(p.turns).append(rec(1, "submit", unit_ch(), "partial"))
    assert load_or_recover(p, CFG, "subj", ()).arrival is None
