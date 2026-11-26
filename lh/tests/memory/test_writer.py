"""ME-8 .. ME-11 배경 기록."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lh.core.defaults import load_config
from lh.memory.cards import CardStore
from lh.memory.paths import StatePaths
from lh.memory.turnlog import TurnLog
from lh.memory.writer import Job, Writer, WriterTarget

from .helpers import combo_ch, rec, unit_ch

CFG = load_config(
    {
        "areas": [{"id": "a1", "label": "Area One"}],
        "prompts": {"card": "card wording", "fallback": "x"},
        "timezone": "Asia/Seoul",
    }
)


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.paths = StatePaths(tmp_path)
        self.store = CardStore(self.paths)
        self.log = TurnLog(self.paths.turns)
        self.dirty = 0
        self.metrics: list[dict[str, Any]] = []
        self.prompts: list[tuple[str, str]] = []
        self.sleeps: list[float] = []
        self.replies: list[Any] = []  # 문자열이면 응답, 예외면 던진다

    def ai_call(self, role: str, prompt: str) -> str:
        self.prompts.append((role, prompt))
        r = self.replies.pop(0) if self.replies else '{"gist": "g", "missing": null}'
        if isinstance(r, Exception):
            raise r
        return r

    def writer(self) -> Writer:
        target = WriterTarget(
            self.paths, CFG, self.store, lambda: setattr(self, "dirty", self.dirty + 1), self.metrics.append
        )
        return Writer(self.ai_call, lambda s: target, sleep=self.sleeps.append)


def seed(env: Env) -> None:
    env.log.append(rec(1, "next", unit_ch("u1"), minute=1))
    env.log.append(rec(2, "submit", unit_ch("u1"), "wrong", learner="I think it prints routes", minute=2))


def reply(gist: str, missing: Any) -> str:
    return json.dumps({"gist": gist, "missing": missing}, ensure_ascii=False)


def test_ME_8_enqueue_returns_at_once_without_calling_ai(tmp_path: Path) -> None:
    env = Env(tmp_path)
    w = env.writer()
    w.enqueue("subj", "u1", 2)
    assert env.prompts == [] and w.pending() == 1
    assert w.next_job() == Job("subj", "u1", 2)


def test_ME_9_header_first_then_ai_then_index_mark(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = [reply("learner thinks it prints routes", "does not know the table")]
    assert env.writer().process(Job("subj", "u1", 2)) is True
    card = env.store.read("u1").card  # type: ignore[union-attr]
    assert card.status.value == "explained"  # 머리 필드
    assert card.gist == "learner thinks it prints routes"
    assert card.missing == ("[2026-11-26] does not know the table",)
    assert env.dirty == 1
    role, prompt = env.prompts[0]
    assert role == "card"
    assert "Role card" in prompt and "=== VARIABLE ===" in prompt  # core.prompt.build를 거침
    assert "I think it prints routes" in prompt and "wrong" in prompt


def test_ME_9_turn_without_verdict_skips_the_ai_call(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    assert env.writer().process(Job("subj", "u1", 1)) is True
    assert env.prompts == [] and env.dirty == 1
    assert env.store.read("u1") is not None


def test_ME_10_gist_overwritten_missing_appended_and_deduped(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = [reply("first", "gap one")]
    env.writer().process(Job("subj", "u1", 2))
    env.log.append(rec(3, "submit", unit_ch("u1"), "partial", learner="more", minute=3))
    env.replies = [reply("second", "gap one"), reply("third", "gap two")]
    w = env.writer()
    w.process(Job("subj", "u1", 3))
    card = env.store.read("u1").card  # type: ignore[union-attr]
    assert card.gist == "second" and len(card.missing) == 1  # 같은 문장은 더하지 않음
    w.process(Job("subj", "u1", 3))
    card = env.store.read("u1").card  # type: ignore[union-attr]
    assert card.gist == "third" and [m.split("] ")[1] for m in card.missing] == ["gap one", "gap two"]


def test_ME_10_prompt_carries_existing_gist_and_only_the_last_three_missing(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.writer().process(Job("subj", "u1", 2))
    for i in range(5):
        env.store.update_text("u1", "old gist", f"gap {i}", "2026-11-26")
    env.log.append(rec(3, "submit", unit_ch("u1"), "partial", learner="again", minute=3))
    env.prompts.clear()
    env.writer().process(Job("subj", "u1", 3))
    prompt = env.prompts[0][1]
    assert "Gist so far: old gist" in prompt
    assert "gap 4" in prompt and "gap 2" in prompt and "gap 1" not in prompt


def test_ME_10_null_missing_adds_nothing(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = [reply("g", None)]
    env.writer().process(Job("subj", "u1", 2))
    assert env.store.read("u1").card.missing == ()  # type: ignore[union-attr]


def test_ME_10_missing_date_uses_the_subject_timezone(tmp_path: Path) -> None:
    env = Env(tmp_path)
    from dataclasses import replace

    late = replace(rec(1, "submit", unit_ch("u1"), "wrong", learner="x"), ts="2026-11-26T20:00:00+00:00")
    env.log.append(late)  # 서울로는 다음 날 05:00
    env.replies = [reply("g", "gap")]
    env.writer().process(Job("subj", "u1", 1))
    assert env.store.read("u1").card.missing[0].startswith("[2026-11-27]")  # type: ignore[union-attr]


def test_ME_9_why_verdict_changes_missing_but_not_gist_or_status(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.log.append(rec(1, "submit", combo_ch(), "correct", learner="combo ok", minute=1))
    env.replies = [reply("combo gist", None)]
    w = env.writer()
    key = combo_ch().card_key
    w.process(Job("subj", key, 1))  # type: ignore[arg-type]
    env.log.append(rec(2, "submit", combo_ch(kind="why"), "wrong", learner="because", minute=2))
    env.replies = [reply("should be ignored", "why gap")]
    w.process(Job("subj", key, 2))  # type: ignore[arg-type]
    card = env.store.read(key).card  # type: ignore[arg-type,union-attr]
    assert card.status.value == "verified" and card.gist == "combo gist"
    assert [m.split("] ")[1] for m in card.missing] == ["why gap"]
    assert card.last_seen.endswith("12:02:00+00:00")


def test_ME_9_rejected_ai_reply_is_retried_with_the_reason_in_the_prompt(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = ["not json at all", reply("ok gist", None)]
    assert env.writer().process(Job("subj", "u1", 2)) is True
    assert len(env.prompts) == 2
    assert "Previous answer rejected: no_json_object" in env.prompts[1][1]
    assert env.store.read("u1").card.gist == "ok gist"  # type: ignore[union-attr]


def test_ME_11_failure_retries_once_after_ten_seconds_then_succeeds(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = [RuntimeError("down"), reply("g", None)]
    assert env.writer().process(Job("subj", "u1", 2)) is True
    assert env.sleeps == [10.0] and env.metrics == []


def test_ME_11_second_failure_is_logged_to_metrics_and_dropped(tmp_path: Path) -> None:
    env = Env(tmp_path)
    seed(env)
    env.replies = [RuntimeError("down"), RuntimeError("still down")]
    w = env.writer()
    assert w.process(Job("subj", "u1", 2)) is False
    assert env.sleeps == [10.0] and len(env.prompts) == 2
    assert env.metrics[0]["event"] == "card_job_failed" and "still down" in env.metrics[0]["error"]
    # 머리 필드는 이미 맞아 있어 학습 흐름이 깨지지 않는다
    assert env.store.read("u1").card.status.value == "explained"  # type: ignore[union-attr]
    assert env.dirty == 0
