"""ME-26, ME-27, ME-28 과목 확장 (SoT 9절)과 SV-21 후보 파일."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from lh.core.defaults import load_config
from lh.core.types import (
    Action,
    Card,
    CardKind,
    CardStatus,
    Challenge,
    ClassMark,
    FileNote,
    Mode,
    Phase,
    UnitMeta,
)
from lh.memory.candidates import append_candidate
from lh.memory.cards import CardStore, derive_cards, parse, render
from lh.memory.cycle import load_or_recover, read_cycle, recover_state, write_cycle
from lh.memory.dirs import DirsSeen
from lh.memory.paths import StatePaths
from lh.memory.turnlog import TurnLog
from lh.memory.writer import Job, Writer

from .helpers import rec, ts, unit_ch

CFG = load_config(
    {
        "areas": [{"id": "a1", "label": "Area One"}, {"id": "a2", "label": "Area Two"}],
        "prompts": {"fallback": "x"},
        "timezone": "UTC",
    }
)
OLD_CARD = """---
schema: 1
key: ip route
kind: unit
area: a1
status: verified
first_seen: 2026-11-26T14:03:00+09:00
last_seen: 2026-11-26T14:10:00+09:00
last_verified: 2026-11-26T14:10:00+09:00
fails: 0
neighbors: [ip addr]
---
gist: 요지
missing:
- [2026-11-26] 한 점
"""


def paths(tmp_path: Path) -> StatePaths:
    return StatePaths(tmp_path / "_state")


def topic_rec(seq: int, text: str, day: int = 26):  # type: ignore[no-untyped-def]
    """topic 행동 기록. 과제는 그대로 달고 있다."""
    return replace(
        rec(seq, Action.TOPIC.value, unit_ch(), learner=text, minute=seq),
        ts=ts(seq, day=day),
    )


# ---------------------------------------------------------------- ME-26 카드 필드


def test_ME_26_old_card_without_new_fields_reads_as_cmd_normal_empty() -> None:
    c = parse(OLD_CARD).card
    assert (c.form, c.variant, c.classes) == ("cmd", "normal", ())


def test_ME_26_round_trip_keeps_form_variant_and_classes() -> None:
    card = Card(
        "err:sql:SELECT 1", CardKind.UNIT, "a1", CardStatus.PRESENTED, ts(1), ts(1), None, 0, (), None, (),
        form="sql", variant="error", classes=(ClassMark("2026-11-26", "조인: 안쪽, 바깥"),),
    )
    back = parse(render(card)).card
    assert back == card
    assert "form: sql" in render(card) and "variant: error" in render(card)


def test_ME_26_card_takes_form_and_variant_from_the_challenge() -> None:
    ch = Challenge("unit", "SELECT 1", "err:sql:SELECT 1", "a1", form="sql", variant="error")
    c = derive_cards([rec(1, "system", ch)])["err:sql:SELECT 1"]
    assert (c.form, c.variant) == ("sql", "error")
    plain = derive_cards([rec(1, "system", unit_ch())])["u1"]
    assert (plain.form, plain.variant, plain.classes) == ("cmd", "normal", ())


def test_ME_26_active_topic_appends_class_once_per_date_and_topic() -> None:
    records = [
        topic_rec(1, "조인 배우기"),
        rec(2, "system", unit_ch()),
        rec(3, "submit", unit_ch(), "partial"),
        topic_rec(4, "정렬"),
        rec(5, "submit", unit_ch(), "correct"),
    ]
    c = derive_cards(records)["u1"]
    assert c.classes == (ClassMark("2026-11-26", "조인 배우기"), ClassMark("2026-11-26", "정렬"))


def test_ME_26_topic_ends_with_the_day_and_empty_topic_clears_it() -> None:
    before = [topic_rec(1, "조인"), rec(2, "system", unit_ch("u1"))]
    next_day = replace(rec(3, "system", unit_ch("u2")), ts=ts(3, day=27))
    cleared = [topic_rec(4, "")] + [rec(5, "system", unit_ch("u3"))]
    cards = derive_cards(before + [next_day] + cleared)
    assert cards["u1"].classes == (ClassMark("2026-11-26", "조인"),)
    assert cards["u2"].classes == () and cards["u3"].classes == ()


def test_ME_26_topic_record_itself_does_not_create_or_touch_cards() -> None:
    assert derive_cards([topic_rec(1, "조인")]) == {}
    cards = derive_cards([rec(1, "system", unit_ch())])
    both = derive_cards([rec(1, "system", unit_ch()), topic_rec(2, "x")])
    assert both["u1"].last_seen == cards["u1"].last_seen


def test_ME_26_sandbox_turns_do_not_get_classes() -> None:
    sb = replace(rec(2, "review", unit_ch("u9"), "correct"), mode=Mode.SANDBOX)
    c = derive_cards([topic_rec(1, "조인"), sb])["u9"]
    assert c.classes == ()


def test_ME_26_store_uses_subject_timezone_for_class_dates(tmp_path: Path) -> None:
    p = paths(tmp_path)
    store = CardStore(p, "Asia/Seoul")
    # 15:30 UTC는 서울에서 다음 날 00:30이다
    r1 = replace(topic_rec(1, "조인"), ts="2026-11-26T15:30:00+00:00")
    r2 = replace(rec(2, "system", unit_ch()), ts="2026-11-26T15:40:00+00:00")
    store.refresh("u1", [r1, r2])
    assert store.read("u1").card.classes == (ClassMark("2026-11-27", "조인"),)


def test_ME_26_old_card_file_is_not_rewritten_when_nothing_changed(tmp_path: Path) -> None:
    p = paths(tmp_path)
    store = CardStore(p)
    old = parse(OLD_CARD).card
    p.card(old.key).parent.mkdir(parents=True)
    p.card(old.key).write_text(OLD_CARD, encoding="utf-8")
    again = derive_cards([rec(1, "system", unit_ch("ip route"))])["ip route"]
    assert replace(again, gist=old.gist, missing=old.missing).form == old.form
    assert store.read(old.key).card == old


# ---------------------------------------------------------------- ME-27 모드 기록


def test_ME_27_turn_log_lines_carry_mode_and_old_lines_read_as_practice(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    log.append(rec(1, "system", unit_ch()))
    log.append(replace(rec(1, "review", unit_ch("u2")), mode=Mode.SANDBOX))
    lines = [json.loads(x) for x in p.turns.read_text(encoding="utf-8").splitlines()]
    assert [x["mode"] for x in lines] == ["practice", "sandbox"]
    del lines[0]["mode"]
    p.turns.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    assert [r.mode for r in log.read()] == [Mode.PRACTICE, Mode.SANDBOX]


def test_ME_27_each_mode_keeps_its_own_state_file_and_seq(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    log.append(rec(1, "system", unit_ch(), phase_before=Phase.IDLE))
    log.append(rec(2, "submit", unit_ch(), "partial"))
    log.append(replace(rec(1, "review", unit_ch("c1"), "correct"), mode=Mode.SANDBOX))
    practice = load_or_recover(p, CFG, "subj", (), Mode.PRACTICE)
    sandbox = load_or_recover(p, CFG, "subj", (), Mode.SANDBOX)
    assert practice.seq == 2 and practice.mode is Mode.PRACTICE
    assert sandbox.seq == 1 and sandbox.mode is Mode.SANDBOX and sandbox.phase is Phase.SANDBOX
    assert sandbox.challenge is None and sandbox.last_verdict is not None
    assert p.cycle.exists() and p.sandbox.exists()
    assert read_cycle(p, Mode.SANDBOX).seq == 1


def test_ME_27_stale_sandbox_file_is_recovered_from_its_own_mode_only(tmp_path: Path) -> None:
    p = paths(tmp_path)
    log = TurnLog(p.turns)
    for i in range(1, 4):  # practice 기록이 sandbox 순번보다 앞서도 sandbox 상태는 자기 기록으로 되살린다
        log.append(rec(i, "system", unit_ch(f"u{i}")))
    log.append(replace(rec(1, "review", unit_ch("c1"), "partial"), mode=Mode.SANDBOX))
    log.append(replace(rec(2, "review", unit_ch("c2"), "correct"), mode=Mode.SANDBOX))
    from lh.core.machine import new_sandbox_state

    write_cycle(p, new_sandbox_state("subj", CFG))  # seq 0, 로그보다 낮다
    st = load_or_recover(p, CFG, "subj", (), Mode.SANDBOX)
    assert st.seq == 2 and st.last_verdict.verdict.value == "correct"


def test_ME_27_recover_topic_from_the_last_topic_record(tmp_path: Path) -> None:
    records = [rec(1, "system", unit_ch()), topic_rec(2, "조인 배우기")]
    st = recover_state(records, CFG, "subj", ())
    assert st.topic is not None and (st.topic.text, st.topic.date) == ("조인 배우기", "2026-11-26")
    cleared = recover_state(records + [topic_rec(3, "")], CFG, "subj", ())
    assert cleared.topic is None


def test_ME_27_writer_job_finds_the_record_of_its_own_mode() -> None:
    # 같은 seq가 두 모드에 있어도 작업은 자기 모드의 기록을 쓴다
    w = Writer(lambda r, p: "", lambda s: (_ for _ in ()).throw(KeyError(s)))
    w.enqueue("subj", "u1", 3, "sandbox")
    job = w.next_job()
    assert job == Job("subj", "u1", 3, "sandbox")
    w.enqueue("subj", "u1", 3)
    assert w.next_job().mode == "practice"


def test_ME_27_enqueue_rebuilt_passes_the_record_mode() -> None:
    queued: list = []  # type: ignore[type-arg]
    w = Writer(lambda r, p: "", lambda s: (_ for _ in ()).throw(KeyError(s)))
    w.enqueue = lambda s, k, q, m="practice": queued.append((k, q, m))  # type: ignore[method-assign]
    sb = replace(rec(5, "review", unit_ch("x"), "correct"), mode=Mode.SANDBOX)
    w.enqueue_rebuilt("subj", ["x"], [sb])
    assert queued == [("x", 5, "sandbox")]


# ---------------------------------------------------------------- ME-28 디렉터리 기록


def test_ME_28_adds_map_paths_found_verbatim_in_the_command(tmp_path: Path) -> None:
    d = DirsSeen(tmp_path / "dirs_seen.json")
    nodes = ["/etc/nginx", "/var/log", "/opt"]
    assert d.add_from_cmd("ls -l /etc/nginx/sites", nodes) is True
    assert d.add_from_cmd("cat /var/lo", nodes) is False
    assert d.add_from_cmd("ls /etc/nginx", nodes) is False  # 이미 있다
    assert d.paths == ["/etc/nginx"]


def test_ME_28_persists_and_never_shrinks(tmp_path: Path) -> None:
    f = tmp_path / "_state" / "dirs_seen.json"
    d = DirsSeen(f)
    d.add_from_cmd("ls /var/log", ["/var/log"])
    d.add_from_cmd("ls /opt", ["/opt"])
    again = DirsSeen(f)
    assert again.paths == ["/var/log", "/opt"]
    again.add_from_cmd("echo nothing", ["/var/log", "/opt"])
    assert DirsSeen(f).paths == ["/var/log", "/opt"]


def test_ME_28_broken_file_reads_as_empty(tmp_path: Path) -> None:
    f = tmp_path / "dirs_seen.json"
    f.write_text("{oops", encoding="utf-8")
    assert DirsSeen(f).paths == []


def test_ME_28_state_files_do_not_store_dirs_seen(tmp_path: Path) -> None:
    p = paths(tmp_path)
    st = replace(recover_state([], CFG, "subj", ()), dirs_seen=("/opt",))
    write_cycle(p, st)
    assert "dirs_seen" not in json.loads(p.cycle.read_text(encoding="utf-8"))
    assert read_cycle(p).dirs_seen == ()


# ---------------------------------------------------------------- SV-21 후보 파일


def _ai_ch(unit: str = "alpha one") -> Challenge:
    meta = UnitMeta(2, "현업 쓰임", (FileNote("/etc/x", "설정"),), True, "ai")
    return Challenge("unit", unit, unit, "a1", meta=meta)


def test_SV_21_candidate_line_has_the_catalog_fields(tmp_path: Path) -> None:
    f = tmp_path / "catalog_candidates.jsonl"
    assert append_candidate(f, _ai_ch(), "2026-11-26T12:00:00+00:00") is True
    line = json.loads(f.read_text(encoding="utf-8"))
    assert line == {
        "unit": "alpha one",
        "form": "cmd",
        "area": "a1",
        "stars": 2,
        "usage": "현업 쓰임",
        "files": [{"path": "/etc/x", "about": "설정"}],
        "predict": True,
        "ts": "2026-11-26T12:00:00+00:00",
    }


def test_SV_21_candidate_skips_catalog_meta_missing_meta_and_repeats(tmp_path: Path) -> None:
    f = tmp_path / "c.jsonl"
    cat = replace(_ai_ch(), meta=replace(_ai_ch().meta, source="catalog"))
    assert append_candidate(f, cat, "t") is False
    assert append_candidate(f, replace(_ai_ch(), meta=None), "t") is False
    assert append_candidate(f, _ai_ch(), "t") is True
    assert append_candidate(f, _ai_ch(), "t2") is False  # 같은 (형식, 단위)는 한 번만
    assert len(f.read_text(encoding="utf-8").splitlines()) == 1
