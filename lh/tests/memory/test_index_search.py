"""ME-12 .. ME-21 색인, 검색, 보호."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional

import numpy as np
import pytest

from lh.core.defaults import load_config
from lh.core.machine import new_state
from lh.core.types import AiRole, Card, CardKind, CardStatus, Challenge
from lh.memory import lexical
from lh.memory.backup import daily_backup
from lh.memory.cards import CardStore
from lh.memory.embed import SharedEmbedder, VectorCache, text_key
from lh.memory.index import IndexScheduler, SubjectIndex, doc_text
from lh.memory.paths import StatePaths
from lh.memory.search import (
    Hit,
    SubjectSearch,
    format_for_prompt,
    query_for,
    register,
    search,
    unregister,
)

from .helpers import FakeEmbedder

NOW = "2026-11-26T12:00:00+00:00"
CFG = load_config(
    {"areas": [{"id": "a1", "label": "Area One"}], "prompts": {"fallback": "x"}}
)
AXES = {"alpha": [1, 0, 0, 0], "beta": [0, 1, 0, 0], "gamma": [0, 0, 1, 0]}


def mk(key: str, gist: Optional[str] = None, status: CardStatus = CardStatus.VERIFIED,
       last_seen: str = "2026-11-26T11:00:00+00:00", **over) -> Card:  # type: ignore[no-untyped-def]
    base = dict(
        key=key, kind=CardKind.UNIT, area="a1", status=status, first_seen=last_seen,
        last_seen=last_seen, last_verified=last_seen, fails=0, neighbors=(), gist=gist, missing=(),
    )
    base.update(over)
    return Card(**base)  # type: ignore[arg-type]


class Env:
    def __init__(self, tmp_path: Path, emb: Optional[FakeEmbedder] = None, cfg=CFG, model="fake-1") -> None:  # type: ignore[no-untyped-def]
        self.paths = StatePaths(tmp_path)
        self.store = CardStore(self.paths)
        self.emb = emb
        self.shared = SharedEmbedder(lambda: emb) if emb is not None else None  # type: ignore[arg-type,return-value]
        if self.shared is not None:
            self.shared.wait(5)
        self.index = SubjectIndex(self.paths, self.store, self.shared, model_name=model)
        self.searcher = SubjectSearch(self.store, self.index, self.shared, cfg, clock=lambda: NOW)

    def put(self, *cards: Card) -> None:
        for c in cards:
            self.store.write(c)


# ---------------------------------------------------------------- ME-12 지연 적재


def test_ME_12_get_loads_in_a_separate_thread_and_returns_none_while_loading() -> None:
    gate = threading.Event()
    seen_threads: list[str] = []

    def factory() -> FakeEmbedder:
        seen_threads.append(threading.current_thread().name)
        gate.wait(5)
        return FakeEmbedder(AXES)

    shared = SharedEmbedder(factory)  # type: ignore[arg-type]
    assert shared.get() is None  # 적재 중이면 None
    assert shared.get() is None
    gate.set()
    emb = shared.wait(5)
    assert emb is not None and shared.get() is emb
    assert seen_threads == ["embed-load"]  # 한 번, 별도 스레드


def test_ME_12_model_load_failure_is_logged_once_and_stays_none(caplog: pytest.LogCaptureFixture) -> None:
    def boom() -> FakeEmbedder:
        raise ImportError("no sentence_transformers")

    shared = SharedEmbedder(boom)  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING, logger="lh.memory.embed"):
        shared.wait(5)
        assert shared.get() is None and shared.get() is None
    assert len([m for m in caplog.messages if "적재하지 못함" in m]) == 1


def test_ME_12_default_embedder_import_is_lazy() -> None:
    import sys

    import lh.memory.embed  # noqa: F401

    assert "sentence_transformers" not in sys.modules and "torch" not in sys.modules


def test_ME_17_kiwi_missing_falls_back_to_regex_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    lexical.reset_for_tests()
    try:
        import kiwipiepy  # noqa: F401

        pytest.skip("kiwipiepy is installed")
    except ImportError:
        pass
    with caplog.at_level(logging.WARNING, logger="lh.memory.lexical"):
        assert lexical.tokens("Route ip addr, 경로 확인") == {"route", "ip", "addr", "경로", "확인"}
        lexical.tokens("again")
    assert len([m for m in caplog.messages if "kiwipiepy" in m]) == 1
    lexical.reset_for_tests()


# ---------------------------------------------------------------- ME-13 벡터 캐시


def test_ME_13_prefixes_and_only_new_texts_are_embedded(tmp_path: Path) -> None:
    emb = FakeEmbedder(AXES)
    cache = VectorCache(tmp_path / "v.npz", "fake-1")
    cache.vectors_for(["alpha one", "beta two"], emb)
    assert emb.calls == ["passage: alpha one", "passage: beta two"]
    emb.calls.clear()
    cache.vectors_for(["alpha one", "beta two", "gamma three"], emb)
    assert emb.calls == ["passage: gamma three"]
    cache.save()
    again = VectorCache(tmp_path / "v.npz", "fake-1")
    emb.calls.clear()
    again.vectors_for(["gamma three"], emb)
    assert emb.calls == [] and "alpha one" in again


def test_ME_13_cache_is_keyed_by_sha1_and_vanished_texts_are_pruned(tmp_path: Path) -> None:
    emb = FakeEmbedder(AXES)
    cache = VectorCache(tmp_path / "v.npz", "fake-1")
    cache.vectors_for(["alpha", "beta"], emb)
    assert cache.keys() == {text_key("alpha"), text_key("beta")}
    assert len(text_key("alpha")) == 40
    assert cache.prune(["alpha"]) == 1 and cache.keys() == {text_key("alpha")}


def test_ME_13_build_prunes_vectors_of_deleted_cards(tmp_path: Path) -> None:
    env = Env(tmp_path, FakeEmbedder(AXES))
    env.put(mk("alpha cmd", "x"), mk("beta cmd", "y"))
    env.index.build()
    assert len(VectorCache(env.paths.vectors, "fake-1")) == 2
    env.paths.card("beta cmd").unlink()
    env.index.build()
    assert VectorCache(env.paths.vectors, "fake-1").keys() == {text_key(doc_text(mk("alpha cmd", "x")))}


# ---------------------------------------------------------------- ME-14, ME-15 색인과 서명


def test_ME_14_one_doc_per_card_joining_key_area_status_gist_missing_in_one_line() -> None:
    c = mk("ip route", "shows\nroutes", missing=("[2026-11-26] gap a", "[2026-11-26] gap b"))
    assert doc_text(c) == "ip route a1 verified shows routes [2026-11-26] gap a [2026-11-26] gap b"


def test_ME_15_signature_changes_when_one_card_is_edited(tmp_path: Path) -> None:
    env = Env(tmp_path, FakeEmbedder(AXES))
    env.put(mk("alpha cmd"), mk("beta cmd"))
    env.index.build()
    assert env.index.is_current()
    before = env.index.card_signature()
    env.store.update_text("alpha cmd", "new gist text", None, "2026-11-26")
    assert env.index.card_signature() != before
    assert not env.index.is_current()
    assert env.index.build().built and env.index.is_current()


def test_ME_15_unchanged_signature_skips_the_build(tmp_path: Path) -> None:
    env = Env(tmp_path, FakeEmbedder(AXES))
    env.put(mk("alpha cmd"))
    assert env.index.build().built is True
    assert env.index.build().built is False


def test_ME_15_model_name_change_empties_the_vector_cache(tmp_path: Path) -> None:
    emb = FakeEmbedder(AXES)
    env = Env(tmp_path, emb)
    env.put(mk("alpha cmd"))
    env.index.build()
    assert len(VectorCache(env.paths.vectors, "fake-1")) == 1
    other = SubjectIndex(env.paths, env.store, None, model_name="fake-2")  # 모델이 없어도 캐시는 버려진다
    other.build()
    assert not env.paths.vectors.exists()
    assert len(VectorCache(env.paths.vectors, "fake-2")) == 0
    # 새 모델로 다시 만들면 전부 다시 임베딩한다
    emb2 = FakeEmbedder(AXES, name="fake-2")
    env2 = Env(tmp_path, emb2, model="fake-2")
    env2.index.build()
    assert emb2.calls == ["passage: " + doc_text(mk("alpha cmd"))]


def test_ME_15_vectors_are_added_once_the_model_finishes_loading(tmp_path: Path) -> None:
    gate = threading.Event()
    emb = FakeEmbedder(AXES)
    shared = SharedEmbedder(lambda: (gate.wait(5), emb)[1])  # type: ignore[arg-type,return-value]
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    store.write(mk("alpha cmd"))
    index = SubjectIndex(paths, store, shared, model_name="fake-1")
    r1 = index.build()
    assert r1.built and not r1.vectors and index.is_current()
    gate.set()
    shared.wait(5)
    assert not index.is_current()  # 모델이 생겼으니 벡터를 채워야 한다
    assert index.build().vectors


# ---------------------------------------------------------------- ME-16 지연 빌드


def test_ME_16_one_build_after_two_quiet_seconds_of_marks(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.put(mk("alpha cmd"))
    builds: list[int] = []
    real = env.index.build
    env.index.build = lambda force=False: (builds.append(1), real(force))[1]  # type: ignore[method-assign]
    sched = IndexScheduler(env.index, delay=0.15)
    for _ in range(5):
        sched.mark()
        time.sleep(0.03)  # 기다림 안에 표시가 계속 오면 미뤄진다
    assert builds == [] and sched.pending
    time.sleep(0.4)
    assert builds == [1] and not sched.pending
    assert env.paths.fts.exists()


def test_ME_16_default_delay_is_two_seconds() -> None:
    from lh.memory.index import DEBOUNCE_SECONDS

    assert DEBOUNCE_SECONDS == 2.0


def test_ME_16_flush_builds_immediately(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.put(mk("alpha cmd"))
    sched = IndexScheduler(env.index, delay=60)
    sched.mark()
    sched.flush()
    assert env.paths.fts.exists() and not sched.pending


# ---------------------------------------------------------------- FTS5 대체


def test_ME_16_fts_trigram_fallback_finds_substrings_and_short_terms(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.put(mk("ip route", "shows routing table"), mk("ls -l", "lists files"))
    env.index.build()
    keys = [k for k, _ in env.index.fts_search("routing")]
    assert keys == ["ip route"]
    assert [k for k, _ in env.index.fts_search("ls")][0] == "ls -l"  # 두 글자는 LIKE
    assert env.index.fts_search("nothing matches this") == []


def test_ME_12_search_answers_from_fts_while_the_model_is_loading(tmp_path: Path) -> None:
    gate = threading.Event()
    shared = SharedEmbedder(lambda: (gate.wait(5), FakeEmbedder(AXES))[1])  # type: ignore[arg-type,return-value]
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    store.write(mk("ip route", "shows routing table"))
    store.write(mk("ls -l", "lists files"))
    index = SubjectIndex(paths, store, shared, model_name="fake-1")
    s = SubjectSearch(store, index, shared, CFG, clock=lambda: NOW)
    hits = s.search("routing table")
    assert [h.key for h in hits] == ["ip route"]
    gate.set()
    shared.wait(5)


# ---------------------------------------------------------------- ME-17, ME-18 점수와 하한, 폭


def vec_env(tmp_path: Path, cfg=CFG) -> Env:  # type: ignore[no-untyped-def]
    return Env(tmp_path, FakeEmbedder(AXES), cfg=cfg)


def test_ME_17_score_is_cosine_plus_lexical_plus_review(tmp_path: Path) -> None:
    from lh.core.select import review_score

    env = vec_env(tmp_path, load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 5.0}}))
    c = mk("alpha cmd", "alpha thing", status=CardStatus.FAILED, fails=2)
    env.put(c, mk("beta cmd", "beta thing", status=CardStatus.VERIFIED))
    hits = {h.key: h for h in env.searcher.search("alpha")}
    emb = env.emb
    assert emb is not None
    cos = float(np.dot(emb.encode([doc_text(c)])[0], emb.encode(["alpha"])[0]))
    # 겹치는 낱말 alpha: df 1 이고 문서 2개
    lex = 0.03 * np.log(1 + 2 / 1)
    rev = 0.05 * min(review_score(c, NOW, env.searcher.cfg) / 8, 1.0)
    assert hits["alpha cmd"].score == pytest.approx(cos + lex + rev, abs=1e-5)
    assert rev > 0


def test_ME_17_review_weight_is_capped_at_one(tmp_path: Path) -> None:
    env = vec_env(tmp_path, load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 5.0}}))
    old = "2026-01-01T00:00:00+00:00"
    env.put(mk("alpha cmd", "alpha", status=CardStatus.FAILED, fails=4, last_seen=old, last_verified=None))
    h = env.searcher.search("alpha")[0]
    cos = 1.0
    assert h.score <= cos + 0.03 * np.log(2) + 0.05 + 1e-6


def test_ME_18_floor_and_band_cut_the_tail(tmp_path: Path) -> None:
    emb_table = {"alpha": [1, 0, 0, 0], "near": [1, 0.3, 0, 0]}
    env = Env(tmp_path, FakeEmbedder(emb_table))
    env.put(mk("alpha cmd", "alpha", status=CardStatus.PRESENTED), mk("near cmd", "near", status=CardStatus.PRESENTED),
            mk("far cmd", "zzz", status=CardStatus.PRESENTED))
    keys = [h.key for h in env.searcher.search("alpha query alpha")]
    assert keys[0] == "alpha cmd"
    assert "far cmd" not in keys  # floor 0.70 아래


def test_ME_18_floor_and_band_come_from_config(tmp_path: Path) -> None:
    cfg_open = load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 9.0}})
    env = Env(tmp_path, FakeEmbedder(AXES), cfg=cfg_open)
    env.put(mk("alpha cmd", "alpha", status=CardStatus.PRESENTED), mk("far cmd", "zzz", status=CardStatus.PRESENTED))
    assert {h.key for h in env.searcher.search("alpha")} == {"alpha cmd", "far cmd"}
    cfg_tight = load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 0.01}})
    env2 = Env(tmp_path / "b", FakeEmbedder(AXES), cfg=cfg_tight)
    env2.put(mk("alpha cmd", "alpha", status=CardStatus.PRESENTED), mk("far cmd", "zzz", status=CardStatus.PRESENTED))
    assert [h.key for h in env2.searcher.search("alpha")] == ["alpha cmd"]


def test_ME_18_k_limits_and_exclude_removes(tmp_path: Path) -> None:
    cfg_open = load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 9.0}})
    env = Env(tmp_path, FakeEmbedder(AXES), cfg=cfg_open)
    env.put(*(mk(f"alpha c{i}", "alpha") for i in range(5)))
    assert len(env.searcher.search("alpha", k=3)) == 3
    assert "alpha c0" not in [h.key for h in env.searcher.search("alpha", exclude=["alpha c0"])]


def test_search_registry_routes_by_subject(tmp_path: Path) -> None:
    env = vec_env(tmp_path)
    env.put(mk("alpha cmd", "alpha"))
    register("subj-x", env.searcher)
    try:
        assert [h.key for h in search("subj-x", "alpha")] == ["alpha cmd"]
        with pytest.raises(KeyError):
            search("subj-missing", "alpha")
    finally:
        unregister("subj-x")


# ---------------------------------------------------------------- ME-19 서식


def hit(key: str, gist: Optional[str], day_seen: str, status: CardStatus = CardStatus.VERIFIED, score: float = 1.0) -> Hit:
    c = mk(key, gist, status, last_seen=day_seen)
    return Hit(key, score, c, day_seen[5:10])


def test_ME_19_lines_are_sorted_by_date_ascending_in_the_fixed_format() -> None:
    hits = [
        hit("b cmd", "second", "2026-11-26T10:00:00+00:00"),
        hit("a cmd", "first", "2026-11-20T10:00:00+00:00", CardStatus.FAILED),
    ]
    assert format_for_prompt(hits) == "- [11-20 failed] a cmd: first\n- [11-26 verified] b cmd: second"


def test_ME_19_same_cards_same_query_gives_byte_identical_output(tmp_path: Path) -> None:
    cfg_open = load_config({"areas": [{"id": "a1", "label": "A"}], "memory": {"floor": 0.0, "band": 9.0}})
    env = Env(tmp_path, FakeEmbedder(AXES), cfg=cfg_open)
    env.put(
        mk("alpha one", "alpha", last_seen="2026-11-20T10:00:00+00:00"),
        mk("alpha two", "alpha", last_seen="2026-11-21T10:00:00+00:00"),
        mk("beta one", "beta", last_seen="2026-11-22T10:00:00+00:00"),
    )
    out1 = format_for_prompt(env.searcher.search("alpha beta"))
    out2 = format_for_prompt(env.searcher.search("alpha beta"))
    assert out1.encode("utf-8") == out2.encode("utf-8") and out1
    # 점수와 무관한 글자만 들어간다
    assert "0." not in out1.replace("11-", "")


def test_ME_19_line_is_cut_at_200_chars_and_total_at_budget() -> None:
    long = hit("k", "가" * 500, "2026-11-26T10:00:00+00:00")
    out = format_for_prompt([long])
    assert len(out) == 200 and out.endswith("…")
    many = [hit(f"cmd{i}", "g" * 50, f"2026-11-{10 + i:02d}T10:00:00+00:00", score=1 - i / 100) for i in range(20)]
    out = format_for_prompt(many, budget_chars=300)
    assert len(out) <= 300
    # 점수 순서대로 담기므로 점수가 높은 앞쪽 카드가 들어간다
    assert "cmd0" in out and "cmd19" not in out


def test_ME_19_card_without_gist_has_no_colon_tail() -> None:
    assert format_for_prompt([hit("k", None, "2026-11-26T10:00:00+00:00", CardStatus.PRESENTED)]) == "- [11-26 presented] k"


# ---------------------------------------------------------------- ME-20 질의 구성


def _state(area: str = "a1", challenge: Optional[Challenge] = None):  # type: ignore[no-untyped-def]
    return replace(new_state("subj", CFG), area_current=area, challenge=challenge)


def test_ME_20_unit_and_goal_query_is_area_label_plus_three_recent_verified_units() -> None:
    cards = [
        mk("u1", last_verified="2026-11-01T00:00:00+00:00"),
        mk("u2", last_verified="2026-11-02T00:00:00+00:00"),
        mk("u3", last_verified="2026-11-03T00:00:00+00:00"),
        mk("u4", last_verified="2026-11-04T00:00:00+00:00"),
        mk("u5", status=CardStatus.FAILED, last_verified="2026-11-05T00:00:00+00:00"),
    ]
    ch = Challenge("unit", "u5", "u5", "a1")
    for role in (AiRole.UNIT, AiRole.GOAL):
        q = query_for(role, _state(challenge=ch), CFG, cards)
        assert q.text == "Area One u4 u3 u2"
        assert q.exclude == ("u5",)


def test_ME_20_verdict_query_is_challenge_text_plus_learner_text() -> None:
    ch = Challenge("unit", "ip route", "ip route", "a1")
    q = query_for(AiRole.VERDICT, _state(challenge=ch), CFG, [], learner_text="it prints routes")
    assert q.text == "ip route it prints routes" and q.exclude == ("ip route",)


def test_ME_20_unit_role_without_a_challenge_has_empty_exclude() -> None:
    assert query_for(AiRole.UNIT, _state(), CFG, []).exclude == ()


# ---------------------------------------------------------------- ME-21 보호


def test_ME_21_first_turn_of_the_day_copies_cards_and_turns(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    CardStore(paths).write(mk("alpha cmd"))
    paths.turns.write_text("{}\n", encoding="utf-8")
    d = daily_backup(paths, "2026-11-26T01:00:00+00:00", "Asia/Seoul")
    assert d == paths.backup / "2026-11-26"
    assert (d / "turns.jsonl").read_text(encoding="utf-8") == "{}\n"
    assert len(list((d / "cards").glob("*.md"))) == 1
    assert daily_backup(paths, "2026-11-26T05:00:00+00:00", "Asia/Seoul") is None  # 같은 날은 한 번


def test_ME_21_date_follows_the_subject_timezone(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    paths.turns.write_text("x\n", encoding="utf-8")
    d = daily_backup(paths, "2026-11-26T20:00:00+00:00", "Asia/Seoul")  # 서울은 11-27
    assert d is not None and d.name == "2026-11-27"


def test_ME_21_only_the_latest_seven_copies_are_kept(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path)
    paths.turns.write_text("x\n", encoding="utf-8")
    for day in range(10, 20):
        daily_backup(paths, f"2026-11-{day}T03:00:00+00:00", "Asia/Seoul")
    names = sorted(p.name for p in paths.backup.iterdir())
    assert names == [f"2026-11-{d}" for d in range(13, 20)]


# ---------------------------------------------------------------- 실제 모델


@pytest.mark.real
def test_ME_12_real_e5_model_ranks_the_related_card_first(tmp_path: Path) -> None:
    from lh.memory.embed import E5Embedder

    shared = SharedEmbedder(E5Embedder)
    assert shared.wait(600) is not None
    paths = StatePaths(tmp_path)
    store = CardStore(paths)
    store.write(mk("ip route", "shows the routing table"))
    store.write(mk("ls -l", "lists files with details"))
    index = SubjectIndex(paths, store, shared)
    hits = SubjectSearch(store, index, shared, CFG, clock=lambda: NOW).search("routing table")
    assert hits and hits[0].key == "ip route"
