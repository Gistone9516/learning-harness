"""턴 처리 (SV-8, SV-9, SV-10, SV-11, SV-13, SV-14)."""
from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

from lh.core.types import Phase, TurnRecord
from lh.server.fake import ScriptedAi

from lh.tests.memory.helpers import rec, unit_ch

from .harness import SCRIPTS, Harness, make_subject, run, wait_until
from .test_act import start_unit, turn_lines


def metrics(h: Harness) -> list[dict[str, Any]]:
    path = h.sub().paths.metrics
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------- SV-8 시작과 실행 기록


def test_sv8_idle_connect_runs_system_turn_once(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p1 = await start_unit(h, with_run=False)
            lines = [json.loads(x) for x in h.sub().paths.turns.read_text(encoding="utf-8").splitlines()]
            assert [t["action"] for t in lines] == ["system"]
            # idle이 아니면 화면이 더 붙어도 아무 일도 하지 않는다
            p2 = await h.ws()
            await p2.wait(lambda f: f["t"] == "out")
            await asyncio.sleep(0.2)
            assert turn_lines(h) == 1 and h.ai.count("unit") == 1
            assert [f["t"] for f in p1.frames[:3]] == ["state", "vm", "out"]

    run(body())


def test_sv8_track_start_waits_for_reset_before_first_unit(tmp_path: Path) -> None:
    seen: list[tuple[str, list[str]]] = []

    class Spy(ScriptedAi):
        async def call(self, role: str, prompt: str, **kw: Any) -> Any:
            runner = holder["h"].runners.get("subj")
            seen.append((role, [c[3] for c in runner.calls if len(c) > 3] if runner else []))
            return await super().call(role, prompt, **kw)

    holder: dict[str, Harness] = {}

    async def body() -> None:
        ai = Spy(SCRIPTS)
        async with Harness(tmp_path, ai=ai) as h:
            holder["h"] = h
            await start_unit(h, with_run=False)
            role, verbs = seen[0]
            assert role == "unit" and "revertToSnapshot" in verbs and "start" in verbs
            await h.ws()
            await asyncio.sleep(0.1)
            reverts = [c for c in h.runners["subj"].calls if "revertToSnapshot" in c]
            assert len(reverts) == 1  # 트랙 시작 되돌리기는 한 번뿐이다

    run(body())


def _folder_with_old_card(tmp_path: Path, name: str = "subj", **over: Any) -> Path:
    """오래전에 틀린 단위가 하나 있고 idle인 과목. 워밍업 후보가 된다."""
    folder = make_subject(tmp_path, name, **over)
    records: list[TurnRecord] = [
        replace(
            rec(1, challenge=unit_ch("old unit"), verdict="wrong", phase_after=Phase.IDLE),
            ts="2026-11-01T10:00:00+00:00",
            subject=name,
        )
    ]
    path = folder / "_state" / "turns.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "\n".join(json.dumps(r.to_dict(), ensure_ascii=False) for r in records) + "\n", encoding="utf-8"
    )
    return folder


def test_sv8_warmup_when_candidate_and_vm_ready(tmp_path: Path) -> None:
    folder = _folder_with_old_card(tmp_path)

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder], clock=lambda: "2026-11-27T12:00:00+00:00") as h:
            await h.vm_ready()
            assert h.sub().practice.state.phase is Phase.IDLE and h.sub().practice.state.seq == 1
            p = await h.ws()
            await p.wait(lambda f: f["t"] == "state" and f["s"]["phase"] == "warmup_predict")
            assert h.ai.count("unit") == 0  # 워밍업은 AI 없이 복습 카드를 과제로 낸다

    run(body())


def test_sv8_no_warmup_when_vm_not_ready(tmp_path: Path) -> None:
    folder = _folder_with_old_card(tmp_path, vm={})

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder], clock=lambda: "2026-11-27T12:00:00+00:00") as h:
            p = await h.ws()
            await p.wait(lambda f: f["t"] == "state" and f["s"]["phase"] == "unit_run")
            assert h.ai.count("unit") == 1

    run(body())


def test_sv8_run_during_turn_is_merged_after_it_ends(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h)
            gate = h.ai.gates["verdict"] = asyncio.Event()
            first = asyncio.ensure_future(h.act(1, "submit", "slow"))
            await wait_until(lambda: h.sub().practice.busy, what="busy")
            await p.send({"t": "in", "d": "echo late\r"})
            late = await p.wait(lambda f: f["t"] == "run" and f["r"]["cmd"] == "echo late")
            assert late["r"]["id"] == "r-3-1"  # 턴이 도는 중 기록은 그다음 턴(seq 3)에 묶인다
            assert [r.cmd for r in h.sub().practice.state.runs] == ["echo hi"]  # 아직 합치지 않았다
            gate.set()
            _, r = await first
            assert [x["cmd"] for x in r["state"]["runs"]] == ["echo hi", "echo late"]

    run(body())


def test_sv8_runs_before_new_challenge_are_dropped_and_keep_is_applied(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h)
            await h.act(1, "submit", "x")
            await h.act(2, "submit", "y")
            gate = h.ai.gates["unit"] = asyncio.Event()
            first = asyncio.ensure_future(h.act(4, "next"))
            await wait_until(lambda: h.sub().practice.busy, what="busy")
            await p.send({"t": "in", "d": "echo stale\r"})
            await p.wait(lambda f: f["t"] == "run" and f["r"]["cmd"] == "echo stale")
            await asyncio.sleep(1.1)  # 시각은 초 단위라 제시 시각이 확실히 뒤가 되게 한다
            gate.set()
            _, r = await first
            assert r["state"]["challenge"]["text"] == "beta two" and r["state"]["runs"] == []
            # IF-21 keep개만 남는다
            for i in range(5):
                await p.send({"t": "in", "d": f"echo n{i}\r"})
                await wait_until(lambda i=i: any(x.cmd == f"echo n{i}" for x in h.sub().practice.state.runs), what=f"run {i}")
            assert [x.cmd for x in h.sub().practice.state.runs] == ["echo n2", "echo n3", "echo n4"]

    run(body())


# ---------------------------------------------------------------- SV-9 AI 루프


def test_sv9_rejection_reason_is_appended_to_the_retry_prompt(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "unit": ['{"unit": "alpha one"}', '{"unit": "alpha one", "area": "a1"}']}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h, with_run=False)
            first, second = [c.prompt for c in h.ai.calls if c.role == "unit"][:2]
            assert "Previous answer rejected" not in first
            assert second.endswith("Previous answer rejected: missing_key:area")
            line = json.loads(h.sub().paths.turns.read_text(encoding="utf-8").splitlines()[0])
            assert line["ai"] == [{"role": "unit", "attempts": 2, "ms": line["ai"][0]["ms"], "fallback": False}]
            assert metrics(h)[0]["reject_reasons"] == ["missing_key:area"]

    run(body())


def test_sv9_unit_not_found_on_vm_is_rejected(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "unit": ['{"unit": "ghost run", "area": "a1"}', '{"unit": "alpha one", "area": "a1"}']}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            h.transports["subj"].handler = lambda cmd, user, stdin: (
                (1, "") if "ghost" in cmd else (0, "NAME\n  ref\n")
            )
            await h.vm_ready()
            await start_unit(h, with_run=False)
            assert h.sub().practice.state.challenge.text == "alpha one"
            assert metrics(h)[0]["reject_reasons"] == ["unit_not_found_on_vm"]

    run(body())


def test_sv9a_fallback_after_max_attempts_keeps_state(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "unit": ["bad", "bad", "bad", '{"unit": "alpha one", "area": "a1"}']}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            p = await h.ws()
            await p.wait(lambda f: f["t"] == "state" and f["s"]["fallback"] == "fallback text")
            await h.vm_ready()
            st = h.sub().practice.state
            assert st.phase is Phase.IDLE and st.seq == 0 and st.hint_rung == 0
            assert h.ai.count("unit") == 3  # ai.max_attempts, 첫 시도 포함
            assert turn_lines(h) == 0
            assert not h.sub().paths.cards.exists() or not list(h.sub().paths.cards.glob("*"))
            m = metrics(h)
            assert m[0]["fallback"] is True and m[0]["attempts"] == 3 and m[0]["seq"] == 0
            await h.drain_jobs()
            assert h.ai.count("card") == 0  # 카드 작업은 없다
            # 다시 시도하면 새로 처리되고 fallback이 지워진다 (idle의 next는 시작과 같다)
            code, r = await h.act(0, "next")
            assert code == 200 and r["state"]["seq"] == 1 and r["state"]["fallback"] is None

    run(body())


def test_sv9a_call_failures_count_as_rejections(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": ["!error", "!error", "!error"]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "text")
            s = r["state"]
            assert code == 200 and s["fallback"] == "fallback text"
            assert s["seq"] == 1 and s["phase"] == "unit_run" and s["hint_rung"] == 0
            assert [x["cmd"] for x in s["runs"]] == ["echo hi"]  # 학습자 입력과 기록은 그대로다
            assert turn_lines(h) == 1
            assert metrics(h)[-1]["reject_reasons"] == ["ai_call_failed"] * 3

    run(body())


def test_sv9_ctx_hint_naming_current_unit_is_allowed_and_foreign_is_not(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "hint": ['{"hint": "try gamma with alpha", "terms": []}', '{"hint": "think about alpha", "terms": []}']}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            # 다른 영역의 알려진 단위 이름이 든 힌트는 허용 밖 토큰이다. 지금 단위 이름은 허용된다.
            from lh.core.types import Card, CardKind, CardStatus

            ts = "2026-11-20T10:00:00+00:00"
            h.sub().store.write(Card("gamma x", CardKind.UNIT, "a2", CardStatus.VERIFIED, ts, ts, ts, 0, (), None, ()))
            code, r = await h.act(1, "hint")
            assert code == 200 and r["state"]["hint_text"] == "think about alpha"
            assert metrics(h)[-1]["reject_reasons"] == ["foreign_unit_token:gamma"]

    run(body())


def test_sv9b_turn_survives_client_disconnect(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h)
            gate = h.ai.gates["verdict"] = asyncio.Event()
            req = asyncio.ensure_future(h.act(1, "submit", "explain"))
            await wait_until(lambda: h.sub().practice.busy, what="busy")
            req.cancel()  # 요청 연결이 끊긴다
            await p.close()  # 화면 WebSocket도 끊긴다
            gate.set()
            await wait_until(lambda: turn_lines(h) == 2 and h.sub().practice.state.seq == 2, what="turn recorded")
            assert h.sub().practice.busy is False
            await h.drain_jobs()
            code, s = await h.get("/api/s/subj/state")
            assert s["state"]["phase"] == "unit_explain"

    run(body())


# ---------------------------------------------------------------- SV-10, SV-11, SV-14


def test_sv10_reference_goes_to_verdict_prompt_only(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "explain")
            verdict = [c for c in h.ai.calls if c.role == "verdict"][0].prompt
            unit = [c for c in h.ai.calls if c.role == "unit"][0].prompt
            assert "</reference>" in verdict and "fake reference" in verdict
            assert "</reference>" not in unit
            assert "<run>\n$ echo hi" in verdict and "<learner>explain</learner>" in verdict

    run(body())


def test_sv10_no_reference_block_when_probe_finds_nothing(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await h.vm_ready()
            h.transports["subj"].handler = lambda cmd, user, stdin: (0, "")
            await start_unit(h)
            await h.act(1, "submit", "explain")
            verdict = [c for c in h.ai.calls if c.role == "verdict"][0].prompt
            assert "</reference>" not in verdict  # 근거가 없으면 hold가 나오도록 칸을 비운다 (CO-18)

    run(body())


def test_sv11_next_task_is_not_prefetched(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "x")
            await asyncio.sleep(0.3)
            assert h.ai.count("unit") == 1 and h.ai.count("verdict") == 1 and h.ai.count("goal") == 0

    run(body())


def test_sv14_cache_fields_come_from_usage_and_no_learner_text(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, cache=(120, 8)) as h:
            await start_unit(h)
            await h.act(1, "submit", "secret learner sentence")
            await h.drain_jobs()
            m = [x for x in metrics(h) if "role" in x]
            assert (m[0]["cache_read"], m[0]["cache_write"]) == (120, 8)
            assert m[1]["role"] == "verdict" and m[1]["verdict"] == "partial" and m[1]["seq"] == 2
            raw = h.sub().paths.metrics.read_text(encoding="utf-8")
            assert "secret learner sentence" not in raw and "echo hi" not in raw

    run(body())


# ---------------------------------------------------------------- SV-13 배경 작업


def test_sv13_one_background_worker_runs_card_jobs_one_at_a_time(tmp_path: Path) -> None:
    state = {"now": 0, "max": 0, "threads": set()}

    class Counting(ScriptedAi):
        async def call(self, role: str, prompt: str, **kw: Any) -> Any:
            if role == "card":
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
                state["threads"].add(threading.current_thread().name)
                await asyncio.sleep(0.05)
                state["now"] -= 1
            return await super().call(role, prompt, **kw)

    async def body() -> None:
        async with Harness(tmp_path, ai=Counting(SCRIPTS)) as h:
            await start_unit(h)
            await h.act(1, "submit", "a")
            await h.act(2, "submit", "b")
            await h.act(3, "next")
            await h.drain_jobs()
            assert h.ai.count("card") == 2
            assert state["max"] == 1 and state["threads"] == {"lh-jobs"}
            assert sum(1 for t in threading.enumerate() if t.name == "lh-jobs") == 1

    run(body())


def test_sv13_card_job_failure_is_logged_in_metrics_and_dropped(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "card": ["!error"]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            await h.act(1, "submit", "a")
            await h.drain_jobs()
            failed = [m for m in metrics(h) if m.get("event") == "card_job_failed"]
            assert len(failed) == 1 and failed[0]["card_key"] == "alpha one"
            # 머리 필드는 이미 맞으므로 학습 흐름은 그대로다
            assert h.sub().store.read("alpha one").card.status.value == "partial"

    run(body())


# ---------------------------------------------------------------- CO-0a 두 번 호출


def test_co0a_prompt_uses_first_call_state_but_stored_state_is_original(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h)
            seq = 1
            # 단위 둘, 조합, why를 거쳐 영역이 끝날 때까지 간다. 실행 단계마다 명령을 하나 실행한다.
            for step in ("submit", "submit", "next", "run", "submit", "next", "run", "submit", "next", "submit"):
                if step == "run":
                    await p.send({"t": "in", "d": "echo again\r"})
                    await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="run merged")
                    continue
                code, r = await h.act(seq, step, None if step == "next" else "text")
                assert code == 200, r
                seq = r["state"]["seq"]
            code, r = await h.act(seq, "next")
            unit_prompts = [c.prompt for c in h.ai.calls if c.role == "unit"]
            assert "Current area: a2" in unit_prompts[-1]  # 영역 전환이 프롬프트에 반영된다
            assert r["state"]["area_current"] == "a2" and r["state"]["challenge"]["text"] == "gamma three"

    run(body())
