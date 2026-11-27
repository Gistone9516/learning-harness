"""용어집 테스트 (ME-23..ME-25)."""
from __future__ import annotations

import json
from pathlib import Path

from lh.memory.glossary import Glossary, normalize_term


class Clock:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-11-26T10:00:{self.n:02d}+09:00"


def test_ME_23_key_normalization_ascii_lowercase_and_trim() -> None:
    assert normalize_term("  Kernel ") == "kernel"
    assert normalize_term("TCP/IP") == "tcp/ip"
    assert normalize_term("  커널 ") == "커널"


def test_ME_23_store_writes_entry_atomically(tmp_path: Path) -> None:
    p = tmp_path / "_state" / "glossary.json"
    g = Glossary(p, Clock())
    g.store("Kernel", "the core of the system")
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["kernel"] == {
        "meaning": "the core of the system",
        "asked": 1,
        "first": "2026-11-26T10:00:01+09:00",
        "last": "2026-11-26T10:00:01+09:00",
    }
    assert not list(p.parent.glob("*.tmp"))


def test_ME_24_lookup_hit_increments_asked_and_miss_is_none(tmp_path: Path) -> None:
    g = Glossary(tmp_path / "glossary.json", Clock())
    assert g.lookup("flag") is None
    g.store("flag", "an option")
    hit = g.lookup("FLAG ")
    assert hit is not None and hit["meaning"] == "an option" and hit["asked"] == 2
    assert g.lookup("flag")["asked"] == 3


def test_ME_25_recent_orders_by_last_descending_and_limits(tmp_path: Path) -> None:
    g = Glossary(tmp_path / "glossary.json", Clock())
    for t in ("a", "b", "c"):
        g.store(t, "m")
    g.lookup("a")
    assert g.recent() == ["a", "c", "b"]
    assert g.recent(2) == ["a", "c"]


def test_ME_26_recent_meanings_keeps_first_meaning_newest_first(tmp_path: Path) -> None:
    g = Glossary(tmp_path / "glossary.json", Clock())
    g.store("인터페이스", "네트워크로 나가는 문")
    g.store("포트", "문 안의 방 번호")
    g.store("인터페이스", "통로")  # 이미 있는 뜻은 바뀌지 않는다
    assert g.recent_meanings() == [("인터페이스", "네트워크로 나가는 문"), ("포트", "문 안의 방 번호")]
    assert g.recent_meanings(1) == [("인터페이스", "네트워크로 나가는 문")]


def test_ME_23_broken_file_reads_as_empty(tmp_path: Path) -> None:
    p = tmp_path / "glossary.json"
    p.write_text("{broken", encoding="utf-8")
    g = Glossary(p, Clock())
    assert g.recent() == [] and g.lookup("x") is None
    g.store("x", "m")
    assert g.lookup("x") is not None
