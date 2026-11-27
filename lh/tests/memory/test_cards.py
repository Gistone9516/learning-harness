"""ME-4 .. ME-7 카드 머리 필드 계산과 파일."""
from __future__ import annotations

from pathlib import Path

from lh.core.types import Card, CardKind, CardStatus, combo_key
from lh.memory.cards import (
    CardStore,
    derive_cards,
    parse,
    render,
)
from lh.memory.paths import StatePaths
from lh.memory.turnlog import TurnLog
from lh.memory.writer import Writer

from .helpers import combo_ch, rec, unit_ch


def status_of(records, key="u1"):  # type: ignore[no-untyped-def]
    return derive_cards(records)[key].status


def test_ME_5_presented_without_submit() -> None:
    assert status_of([rec(1, "next", unit_ch())]) is CardStatus.PRESENTED


def test_ME_5_correct_is_verified_and_sets_last_verified() -> None:
    cards = derive_cards([rec(1, "next", unit_ch()), rec(2, "submit", unit_ch(), "correct")])
    c = cards["u1"]
    assert c.status is CardStatus.VERIFIED
    assert c.last_verified == c.last_seen
    assert c.fails == 0 and c.first_seen != c.last_seen


def test_ME_5_partial_is_partial() -> None:
    assert status_of([rec(1, "submit", unit_ch(), "partial")]) is CardStatus.PARTIAL


def test_ME_5_hold_is_held() -> None:
    assert status_of([rec(1, "submit", unit_ch(), "hold")]) is CardStatus.HELD


def test_ME_5_first_wrong_is_explained_second_wrong_is_failed() -> None:
    one = derive_cards([rec(1, "submit", unit_ch(), "wrong")])["u1"]
    assert (one.status, one.fails) == (CardStatus.EXPLAINED, 1)
    two = derive_cards([rec(1, "submit", unit_ch(), "wrong"), rec(2, "submit", unit_ch(), "wrong")])["u1"]
    assert (two.status, two.fails) == (CardStatus.FAILED, 2)


def test_ME_5_wrong_accumulates_across_presentations() -> None:
    cards = derive_cards(
        [
            rec(1, "submit", unit_ch(), "wrong"),
            rec(2, "next", unit_ch("u2")),
            rec(3, "submit", unit_ch(), "partial"),
            rec(4, "submit", unit_ch(), "wrong"),
        ]
    )
    assert cards["u1"].status is CardStatus.FAILED and cards["u1"].fails == 2


def test_ME_5_reveal_counts_once_and_is_failed_the_following_next_does_not_count() -> None:
    cards = derive_cards(
        [
            rec(1, "next", unit_ch()),
            rec(2, "hint", unit_ch(), hint_rung=1),
            rec(3, "hint", unit_ch(), hint_rung=2),
            rec(4, "reveal_confirm", unit_ch(), hint_rung=3),
            rec(5, "next", unit_ch("u2"), hint_rung=0),
        ]
    )
    assert (cards["u1"].status, cards["u1"].fails) == (CardStatus.FAILED, 1)
    assert cards["u2"].status is CardStatus.PRESENTED


def test_ME_5_fails_adds_reveal_and_wrong() -> None:
    c = derive_cards([rec(1, "submit", unit_ch(), "wrong"), rec(2, "reveal_confirm", unit_ch(), hint_rung=3)])["u1"]
    assert c.fails == 2 and c.status is CardStatus.FAILED


def test_ME_5_dispute_replaces_the_original_verdict() -> None:
    c = derive_cards(
        [
            rec(1, "submit", unit_ch(), "wrong"),
            rec(2, "dispute", unit_ch(), "correct", verdict_before="wrong"),
        ]
    )["u1"]
    assert (c.status, c.fails) == (CardStatus.VERIFIED, 0)
    d = derive_cards(
        [
            rec(1, "submit", unit_ch(), "correct"),
            rec(2, "dispute", unit_ch(), "wrong", verdict_before="correct"),
        ]
    )["u1"]
    assert (d.status, d.fails, d.last_verified) == (CardStatus.EXPLAINED, 1, None)


def test_ME_5_warmup_verdict_applies_to_the_unit_card_like_a_normal_one() -> None:
    warm = unit_ch("u1", kind="warmup")
    cards = derive_cards([rec(1, "submit", unit_ch(), "correct"), rec(2, "submit", warm, "wrong")])
    assert cards["u1"].kind is CardKind.UNIT
    assert (cards["u1"].status, cards["u1"].fails) == (CardStatus.EXPLAINED, 1)


def test_ME_5_combo_status_comes_from_combo_verdicts() -> None:
    key = combo_key(("u1", "u2"))
    c = derive_cards([rec(1, "submit", combo_ch(), "correct")])[key]
    assert c.kind is CardKind.COMBO and c.status is CardStatus.VERIFIED


def test_ME_5_why_answer_wrong_does_not_change_combo_status_but_moves_last_seen() -> None:
    key = combo_key(("u1", "u2"))
    cards = derive_cards(
        [
            rec(1, "submit", combo_ch(), "correct", minute=1),
            rec(2, "submit", combo_ch(kind="why"), "wrong", minute=9),
            rec(3, "reveal_confirm", combo_ch(kind="why"), hint_rung=3, minute=10),
        ]
    )
    c = cards[key]
    assert (c.status, c.fails) == (CardStatus.VERIFIED, 0)
    assert c.last_seen.endswith("12:10:00+00:00")


def test_ME_5_neighbors_are_the_other_keys_of_combos_containing_the_card() -> None:
    cards = derive_cards(
        [
            rec(1, "submit", unit_ch("u1"), "correct"),
            rec(2, "submit", unit_ch("u2"), "correct"),
            rec(3, "submit", unit_ch("u3"), "correct"),
            rec(4, "next", combo_ch(("u2", "u1"))),
            rec(5, "next", combo_ch(("u2", "u3"))),
        ]
    )
    assert cards["u1"].neighbors == ("u2",)
    assert cards["u2"].neighbors == ("u1", "u3")
    assert cards[combo_key(("u1", "u2"))].neighbors == ("u1", "u2")


def test_ME_5_is_pure_over_records() -> None:
    recs = [rec(1, "submit", unit_ch(), "wrong"), rec(2, "submit", unit_ch(), "correct")]
    assert derive_cards(recs) == derive_cards(list(recs))


def sample_card(**over) -> Card:  # type: ignore[no-untyped-def]
    base = dict(
        key="ip route",
        kind=CardKind.UNIT,
        area="a1",
        status=CardStatus.VERIFIED,
        first_seen="2026-11-26T14:03:00+09:00",
        last_seen="2026-11-26T14:10:00+09:00",
        last_verified="2026-11-26T14:10:00+09:00",
        fails=0,
        neighbors=("ip addr",),
        gist="gist line",
        missing=("[2026-11-26] a gap",),
    )
    base.update(over)
    return Card(**base)  # type: ignore[arg-type]


def test_ME_4_file_format_matches_the_spec_layout() -> None:
    text = render(sample_card())
    assert text.splitlines()[:3] == ["---", "schema: 1", "key: ip route"]
    assert "neighbors: [ip addr]" in text
    assert text.endswith("gist: gist line\nmissing:\n- [2026-11-26] a gap\n")


def test_ME_4_roundtrip_including_awkward_keys() -> None:
    c = sample_card(key="grep -E 'a,b' | wc", neighbors=("ls [x]", "echo a, b"), gist=None, missing=(), last_verified=None)
    cf = parse(render(c))
    assert cf.card == c and cf.schema == 1


def test_ME_6_higher_schema_is_read_only_and_never_written(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    TurnLog(paths.turns).append(rec(1, "submit", unit_ch(), "correct"))
    paths.cards.mkdir(parents=True)
    future = render(sample_card(key="u1", gist="future")).replace("schema: 1", "schema: 2")
    paths.card("u1").write_text(future, encoding="utf-8")
    res = store.refresh("u1", TurnLog(paths.turns).read())
    assert res is not None and res.read_only
    assert paths.card("u1").read_text(encoding="utf-8") == future
    assert store.update_text("u1", "new", "gap", "2026-11-26") is False
    assert paths.card("u1").read_text(encoding="utf-8") == future


def test_ME_7_deleted_card_is_rebuilt_with_same_headers_and_gist_is_queued(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    log = TurnLog(paths.turns)
    log.append(rec(1, "next", unit_ch("u1")))
    log.append(rec(2, "submit", unit_ch("u1"), "wrong", learner="my words"))
    records = log.read()
    store.refresh_all(records)
    store.update_text("u1", "gist", "gap", "2026-11-26")
    before = store.read("u1").card  # type: ignore[union-attr]
    paths.card("u1").unlink()

    rebuilt = store.refresh_all(records)
    assert rebuilt == ["u1"]
    after = store.read("u1").card  # type: ignore[union-attr]
    from dataclasses import replace

    assert replace(before, gist=None, missing=()) == after

    queued: list = []  # type: ignore[type-arg]
    w = Writer(lambda r, p: "", lambda s: (_ for _ in ()).throw(KeyError(s)))
    w.enqueue = lambda s, k, q, m="practice": queued.append((s, k, q))  # type: ignore[method-assign]
    w.enqueue_rebuilt("subj", rebuilt, records)
    assert queued == [("subj", "u1", 2)]


def test_ME_7_corrupt_card_is_rebuilt(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    records = [rec(1, "submit", unit_ch("u1"), "correct")]
    store.refresh_all(records)
    paths.card("u1").write_text("garbage", encoding="utf-8")
    assert store.refresh_all(records) == ["u1"]
    assert store.read("u1").card.status is CardStatus.VERIFIED  # type: ignore[union-attr]


def test_ME_4_refresh_keeps_gist_and_missing_written_by_the_writer(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    recs = [rec(1, "submit", unit_ch("u1"), "partial")]
    store.refresh_all(recs)
    store.update_text("u1", "my gist", "my gap", "2026-11-26")
    recs.append(rec(2, "submit", unit_ch("u1"), "correct"))
    store.refresh("u1", recs)
    c = store.read("u1").card  # type: ignore[union-attr]
    assert (c.status, c.gist, c.missing) == (CardStatus.VERIFIED, "my gist", ("[2026-11-26] my gap",))
