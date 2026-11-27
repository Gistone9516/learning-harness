"""SV-17 용어 뜻 엔드포인트와 프롬프트 전달."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from .harness import SCRIPTS, Harness, run
from .test_act import start_unit, turn_lines


def _scripts(*lines: str) -> dict:
    return {**SCRIPTS, "term": list(lines)}


def test_sv17_term_asks_ai_stores_then_serves_cached_without_ai(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, scripts=_scripts('{"meaning": "an option you add to a command"}')) as h:
            await start_unit(h)
            seq0, rev0 = h.sub().practice.state.seq, h.sub().practice.rev
            code, r = await h.term("Flag", "ls -l")
            assert code == 200 and r == {"term": "Flag", "meaning": "an option you add to a command", "cached": False}
            assert h.ai.count("term") == 1
            code, r = await h.term("flag")
            assert code == 200 and r["cached"] is True and r["meaning"] == "an option you add to a command"
            assert h.ai.count("term") == 1
            # 사이클 상태, seq, 턴 기록은 그대로다
            assert h.sub().practice.state.seq == seq0 and h.sub().practice.rev == rev0 and turn_lines(h) == 1
            data = json.loads(h.sub().paths.glossary.read_text(encoding="utf-8"))
            assert data["flag"]["asked"] == 2

    run(body())


def test_sv17_term_does_not_take_subject_lock(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, scripts=_scripts('{"meaning": "m"}')) as h:
            await start_unit(h)
            await h.sub().lock.acquire()
            try:
                code, r = await asyncio.wait_for(h.term("kernel"), 3)
                assert code == 200 and r["meaning"] == "m"
            finally:
                h.sub().lock.release()

    run(body())


def test_sv17_fallback_is_not_stored_and_retries_up_to_max(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, scripts=_scripts("garbage")) as h:
            await start_unit(h)
            code, r = await h.term("kernel")
            assert code == 200 and r["cached"] is False and r["term"] == "kernel"
            assert r["meaning"] == h.sub().cfg.prompts["fallback"]
            assert h.ai.count("term") == 3
            assert not h.sub().paths.glossary.exists()

    run(body())


def test_sv17_input_limits(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, scripts=_scripts('{"meaning": "m"}')) as h:
            await start_unit(h)
            for term, ctx in (("x" * 25, None), ("  ", None), (3, None), ("ok", "c" * 201), ("ok", 5)):
                code, r = await h.term(term, ctx)
                assert code == 422 and r["error"] == "E_BAD_INPUT", (term, ctx)
            assert h.ai.count("term") == 0

    run(body())


def test_CO_14b_meaning_with_current_unit_is_retried(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(
            tmp_path, scripts=_scripts('{"meaning": "it is alpha one itself"}', '{"meaning": "a plain meaning"}')
        ) as h:
            await start_unit(h)
            code, r = await h.term("thing")
            assert code == 200 and r["meaning"] == "a plain meaning"
            assert h.ai.count("term") == 2

    run(body())


def test_ME_25_recent_terms_reach_unit_and_verdict_prompts(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, scripts=_scripts('{"meaning": "m"}')) as h:
            await start_unit(h)
            await h.term("kernel")
            code, _ = await h.act(1, "submit", "explain")
            assert code == 200
            prompt = [c for c in h.ai.calls if c.role == "verdict"][-1].prompt
            assert "Terms the learner asked about: kernel" in prompt

    run(body())
