"""select 테스트 (CO-6, CO-7, CO-19..CO-21)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from lh.core import select as sel
from lh.core.types import CardKind, CardStatus
from lh.tests.core.helpers import NOW, card, make_cfg

CFG = make_cfg()


def ago(days: float) -> str:
    return (datetime.fromisoformat(NOW) - timedelta(days=days)).isoformat()


@pytest.mark.parametrize(
    "status,base",
    [
        (CardStatus.FAILED, 3.0),
        (CardStatus.HELD, 2.5),
        (CardStatus.PARTIAL, 2.0),
        (CardStatus.EXPLAINED, 1.5),
    ],
)
def test_CO_19_base_values_at_day_zero(status, base):
    assert sel.review_score(card("k", status, last_seen=NOW), NOW, CFG) == base


def test_CO_19_presented_is_zero():
    assert sel.review_score(card("k", CardStatus.PRESENTED, last_seen=NOW), NOW, CFG) == 0


def test_CO_19_elapsed_day_boundaries():
    c0 = card("k", CardStatus.FAILED, last_seen=NOW)
    c30 = card("k", CardStatus.FAILED, last_seen=ago(30))
    c31 = card("k", CardStatus.FAILED, last_seen=ago(31))
    assert sel.review_score(c0, NOW, CFG) == 3.0
    assert sel.review_score(c30, NOW, CFG) == 6.0
    assert sel.review_score(c31, NOW, CFG) == 6.0  # 경과일은 30에서 멈춘다


def test_CO_19_fails_term_capped_at_four():
    f0 = card("k", CardStatus.FAILED, last_seen=NOW, fails=0)
    f4 = card("k", CardStatus.FAILED, last_seen=NOW, fails=4)
    f5 = card("k", CardStatus.FAILED, last_seen=NOW, fails=5)
    assert sel.review_score(f0, NOW, CFG) == 3.0
    assert sel.review_score(f4, NOW, CFG) == 5.0
    assert sel.review_score(f5, NOW, CFG) == 5.0


def test_CO_19_verified_scores_only_when_older_than_review_age():
    fresh = card("k", last_seen=ago(1), last_verified=ago(7))
    old = card("k", last_seen=ago(1), last_verified=ago(7.01))
    assert sel.review_score(fresh, NOW, CFG) == 0
    assert sel.review_score(old, NOW, CFG) > 0


def test_CO_19_midday_elapsed_counts_whole_days():
    c = card("k", CardStatus.FAILED, last_seen=ago(1.9))
    assert sel.review_score(c, NOW, CFG) == pytest.approx(3.0 * (1 + 1 / 30))


def test_CO_19_uses_utc_for_elapsed_days():
    same_day = card("k", CardStatus.FAILED, last_seen="2026-11-25T21:00:00-03:00")  # 11-26 00:00 UTC
    assert sel.review_score(same_day, NOW, CFG) == pytest.approx(3.0)
    prev_day = card("k", CardStatus.FAILED, last_seen="2026-11-25T12:00:00+00:00")
    assert sel.review_score(prev_day, NOW, CFG) == pytest.approx(3.0 * (1 + 1 / 30))


def test_CO_20_warmup_target_highest_score():
    cards = (
        card("a", CardStatus.PARTIAL, last_seen=ago(2)),
        card("b", CardStatus.FAILED, last_seen=NOW),
    )
    assert sel.warmup_target(cards, NOW, CFG).key == "b"


def test_CO_20_tie_prefers_older_last_seen_then_key():
    a = card("a", CardStatus.FAILED, last_seen=ago(3))
    b = card("b", CardStatus.FAILED, last_seen=ago(3))
    assert sel.warmup_target((b, a), NOW, CFG).key == "a"
    older = card("z", CardStatus.FAILED, last_seen=ago(3))
    # 점수는 같고 last_seen만 더 오래된 쪽이 이긴다 (경과 일수가 같은 구간)
    older = card("z", CardStatus.FAILED, last_seen=ago(3.5))
    newer = card("a", CardStatus.FAILED, last_seen=ago(3.1))
    assert sel.review_score(older, NOW, CFG) == sel.review_score(newer, NOW, CFG)
    assert sel.warmup_target((newer, older), NOW, CFG).key == "z"


def test_CO_20_ignores_combo_cards_and_zero_scores():
    cards = (
        card("combo:a+b", CardStatus.FAILED, kind=CardKind.COMBO),
        card("fresh", last_seen=ago(1), last_verified=ago(1)),
    )
    assert sel.warmup_target(cards, NOW, CFG) is None


def test_CO_6_unconsumed_units_exclude_other_areas_and_used_neighbors():
    cards = (
        card("u1"),
        card("u2"),
        card("u3", area="a2"),
        card("u4", CardStatus.PARTIAL),
        card("combo:u1+x", kind=CardKind.COMBO, neighbors=("u1", "x")),
    )
    assert [c.key for c in sel.unconsumed_units(cards, "a1")] == ["u2"]


def test_CO_6_only_verified_combo_consumes():
    cards = (
        card("u1"),
        card("u2"),
        card("combo:u1+u2", CardStatus.HELD, kind=CardKind.COMBO, neighbors=("u1", "u2")),
    )
    assert sel.combo_ready(cards, "a1", CFG)


def test_CO_6_threshold_follows_units_per_combo():
    cfg = make_cfg(units_per_combo=3)
    assert not sel.combo_ready((card("u1"), card("u2")), "a1", cfg)
    assert sel.combo_ready((card("u1"), card("u2"), card("u3")), "a1", cfg)


def test_CO_7_area_done_counts_verified_combos_in_area():
    def combo(k, st=CardStatus.VERIFIED, area="a1"):
        return card(k, st, kind=CardKind.COMBO, area=area)

    assert not sel.area_done((combo("c1"), combo("c2", CardStatus.FAILED)), "a1", CFG)
    assert not sel.area_done((combo("c1"), combo("c2", area="a2")), "a1", CFG)
    assert sel.area_done((combo("c1"), combo("c2")), "a1", CFG)


def test_CO_21_review_pick_failed_card_is_allowed_key():
    cards = (card("u1"), card("u2"), card("old", CardStatus.FAILED, last_seen=ago(2)))
    keys = sel.allowed_keys(cards, NOW, CFG, "a1")
    assert set(keys) == {"u1", "u2", "old"}
    assert sel.review_pick_key(cards, NOW, CFG, "a1") == "old"


def test_CO_21_review_pick_from_past_area_but_not_future_area():
    cards = (
        card("past", CardStatus.FAILED, area="a1", last_seen=ago(1)),
        card("future", CardStatus.FAILED, area="a2", last_seen=ago(1)),
    )
    assert sel.review_pick_key(cards, NOW, CFG, "a1") == "past"
    only_future = (card("future", CardStatus.FAILED, area="a2", last_seen=ago(1)),)
    assert sel.review_pick_key(only_future, NOW, CFG, "a1") is None
    assert sel.review_pick_key(only_future, NOW, CFG, "a2") == "future"


def test_CO_21_no_candidate_gives_none_and_no_duplicates():
    assert sel.review_pick_key((), NOW, CFG, "a1") is None
    assert sel.allowed_keys((), NOW, CFG, "a1") == ()
    # 미조합 검증 단위가 오래되어 pick과 겹쳐도 한 번만 나온다
    cards = (card("u1", last_seen=ago(20), last_verified=ago(20)), card("u2"))
    keys = sel.allowed_keys(cards, NOW, CFG, "a1")
    assert keys.count("u1") == 1 and set(keys) == {"u1", "u2"}
