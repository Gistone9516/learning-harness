"""도착지 설명 잇기 (SV-9d)와 입력 맥락 (SV-9e, CO-4c, CO-4d)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .harness import SCRIPTS, Harness, run
from .test_act import start_unit


def _verdict(intent: str, verdict: str = "correct") -> str:
    look = "null" if verdict == "correct" else '"how about the second column"'
    return (
        f'{{"intent": "{intent}", "verdict": "{verdict}", "good": "well seen", "look": {look}, "terms": []}}'
    )


def _actions(h: Harness) -> list[str]:
    lines = h.sub().paths.turns.read_text(encoding="utf-8").splitlines()
    return [json.loads(x)["action"] for x in lines]


def _turns(h: Harness) -> list[dict[str, Any]]:
    return [json.loads(x) for x in h.sub().paths.turns.read_text(encoding="utf-8").splitlines()]


def test_sv9d_correct_verdict_chains_arrive_in_the_same_response(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": [_verdict("explain")]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "my explanation")
            s = r["state"]
            assert code == 200 and s["last_verdict"]["verdict"] == "correct" and s["seq"] == 3
            assert s["phase"] == "unit_explain" and s["fallback"] is None
            assert s["arrival"]["summary"] == "it lists things"
            assert s["arrival"]["sections"] == [{"title": "what", "body": "line one\nline two"}]
            assert _actions(h) == ["system", "submit", "arrive"]
            last = _turns(h)[-1]
            assert last["arrival"] == s["arrival"] and last["verdict"] is None
            # 입력은 이번 과제의 실행 기록과 학습자 설명, 판정 이력이다
            prompt = [c for c in h.ai.calls if c.role == "arrive"][0].prompt
            assert "<learner>my explanation</learner>" in prompt and "$ echo hi" in prompt
            assert "correct: well seen" in prompt
            # 다음을 누르면 도착지가 이미 있으니 AI 없이 바로 넘어간다
            code, r = await h.act(3, "next")
            assert r["state"]["challenge"]["text"] == "beta two" and r["state"]["arrival"] is None
            assert h.ai.count("arrive") == 1

    run(body())


def test_sv9d_partial_verdict_does_not_chain_and_next_arrives_first(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "half of it")
            assert r["state"]["last_verdict"]["verdict"] == "partial" and r["state"]["arrival"] is None
            assert h.ai.count("arrive") == 0
            # CO-4b 부분에서 다음을 누르면 넘어가지 않고 도착지 설명이 먼저 붙는다
            code, r = await h.act(2, "next")
            s = r["state"]
            assert s["phase"] == "unit_explain" and s["arrival"] is not None and s["seq"] == 3
            assert s["last_verdict"]["verdict"] == "partial"
            assert _actions(h)[-1] == "arrive"
            code, r = await h.act(3, "next")
            assert r["state"]["phase"] == "unit_run" and r["state"]["challenge"]["text"] == "beta two"

    run(body())


def test_sv9d_reveal_confirm_chains_arrive(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "hint")
            await h.act(2, "hint")
            code, r = await h.act(3, "reveal_confirm")
            s = r["state"]
            assert s["hint_rung"] == 3 and s["arrival"] is not None and s["seq"] == 5
            assert _actions(h)[-2:] == ["reveal_confirm", "arrive"]
            # 카드 요약 작업은 arrive 턴 몫으로 넣지 않는다
            await h.drain_jobs()
            assert h.ai.count("card") <= 1

    run(body())


def test_sv9d_arrive_fallback_leaves_arrival_null_and_next_retries(tmp_path: Path) -> None:
    scripts = {
        **SCRIPTS,
        "verdict": [_verdict("explain")],
        "arrive": [
            "!error",
            "!error",
            "!error",
            '{"summary": "later", "sections": [{"title": "t", "body": "b"}], "terms": []}',
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "good words")
            s = r["state"]
            # 이미 받아들인 맞음 판정은 그대로이고 기본 문구도 붙지 않는다
            assert code == 200 and s["last_verdict"]["verdict"] == "correct" and s["seq"] == 2
            assert s["arrival"] is None and s["fallback"] is None and s["busy"] is False
            assert h.ai.count("arrive") == 3
            code, r = await h.act(2, "next")
            s = r["state"]
            assert s["arrival"]["summary"] == "later" and s["phase"] == "unit_explain" and s["seq"] == 3
            code, r = await h.act(3, "next")
            assert r["state"]["challenge"]["text"] == "beta two"

    run(body())


def test_sv9d_next_arrive_fallback_is_a_normal_fallback(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "arrive": ["!error"]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            await h.act(1, "submit", "half of it")
            code, r = await h.act(2, "next")
            s = r["state"]
            assert s["fallback"] == "fallback text" and s["seq"] == 2 and s["arrival"] is None

    run(body())


def test_CO_4d_giveup_action_reveals_without_confirm_and_chains_arrive(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, r = await h.act(1, "giveup")
            s = r["state"]
            assert code == 200 and s["hint_rung"] == 3 and s["hint_text"] == "the answer"
            assert s["arrival"] is not None and s["seq"] == 3
            assert _actions(h)[-2:] == ["giveup", "arrive"]
            assert h.ai.count("hint") == 0 and h.ai.count("reveal") == 1
            code, r = await h.act(3, "giveup")
            assert code == 409 and r["error"] == "E_PHASE"

    run(body())


def test_sv9e_intent_giveup_discards_verdict_and_gives_up_with_same_text(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": [_verdict("giveup", "wrong")]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "I give up, just tell me")
            s = r["state"]
            assert code == 200 and s["hint_rung"] == 3 and s["hint_text"] == "the answer"
            assert s["last_verdict"] is None and s["phase"] == "unit_run"
            assert s["arrival"] is not None and s["seq"] == 3  # giveup 턴과 arrive 턴
            turns = _turns(h)
            assert [t["action"] for t in turns] == ["system", "giveup", "arrive"]
            assert turns[1]["learner_text"] == "I give up, just tell me" and turns[1]["verdict"] is None
            assert h.ai.count("verdict") == 1 and h.ai.count("reveal") == 1

    run(body())


def test_sv9e_intent_hint_discards_verdict_and_gives_the_next_hint(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": [_verdict("hint", "wrong")]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "can I get a hint")
            s = r["state"]
            assert code == 200 and s["hint_rung"] == 1 and "alpha" in s["hint_text"]
            assert s["last_verdict"] is None and s["phase"] == "unit_run" and s["seq"] == 2
            last = _turns(h)[-1]
            assert last["action"] == "hint" and last["learner_text"] == "can I get a hint"

    run(body())


def test_sv9e_intent_hint_at_last_rung_sets_notice_instead_of_revealing(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": [_verdict("hint", "wrong")]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            await h.act(1, "hint")
            await h.act(2, "hint")
            code, r = await h.act(3, "submit", "one more hint please")
            s = r["state"]
            assert code == 200 and s["hint_rung"] == 2 and s["hint_text"] == "second hint"
            assert "포기" in s["notice"] and s["seq"] == 4
            assert h.ai.count("hint") == 2 and h.ai.count("reveal") == 0
            assert _turns(h)[-1]["action"] == "hint" and _turns(h)[-1]["learner_text"] == "one more hint please"

    run(body())


def test_sv9e_intent_explain_is_judged_normally(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "plain explanation")
            assert r["state"]["last_verdict"]["verdict"] == "partial" and r["state"]["hint_rung"] == 0

    run(body())
