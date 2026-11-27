"""act 엔드포인트 (SV-4, SV-4a, SV-5, SV-6)와 오류 코드 (IF-23)."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from lh.core.types import Arrival, Phase, VmState

from .harness import SCRIPTS, Harness, make_subject, run, wait_until


async def start_unit(h: Harness, with_run: bool = True) -> Any:
    """화면을 붙여 첫 단위(seq 1, unit_run)까지 가고, 명령 하나를 실행해 둔다."""
    p = await h.ws()
    await p.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
    await h.vm_ready()
    if with_run:
        await p.send({"t": "in", "d": "echo hi\r"})
        await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="run merged")
    return p


def turn_lines(h: Harness) -> int:
    f = h.sub().paths.turns
    return len(f.read_text(encoding="utf-8").splitlines()) if f.exists() else 0


def test_sv4_double_press_returns_previous_response(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            c1, r1 = await h.act(1, "submit", "same text")
            c2, r2 = await h.act(1, "submit", "same text")
            assert c1 == c2 == 200 and r1 == r2
            assert h.ai.count("verdict") == 1 and turn_lines(h) == 2
            assert h.sub().practice.state.seq == 2

    run(body())


def test_sv4_stale_seq_returns_state_and_rev(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            _, r1 = await h.act(1, "submit", "first")
            code, r = await h.act(1, "submit", "different text")
            assert code == 409 and r["error"] == "E_STALE"
            assert r["state"]["seq"] == 2 and r["rev"] >= r1["rev"] and "detail" in r
            assert h.ai.count("verdict") == 1  # 낡은 요청은 AI를 부르지 않는다
            code, r = await h.act(7, "next")
            assert code == 409 and r["error"] == "E_STALE"

    run(body())


def test_sv4_errors_are_not_remembered(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h, with_run=False)
            code, r = await h.act(1, "submit", "no run yet")
            assert code == 422 and r["error"] == "E_NO_RUN"
            await p.send({"t": "in", "d": "echo hi\r"})
            await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="run merged")
            code, r = await h.act(1, "submit", "no run yet")  # 같은 요청이 새로 처리된다
            assert code == 200 and r["state"]["seq"] == 2

    run(body())


def test_sv4_fallback_is_not_remembered(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": ["garbage", "garbage", "garbage", '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}']}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            code, r1 = await h.act(1, "submit", "again")
            assert code == 200 and r1["state"]["fallback"] == "fallback text" and r1["state"]["seq"] == 1
            code, r2 = await h.act(1, "submit", "again")
            assert code == 200 and r2["state"]["seq"] == 3 and r2["state"]["fallback"] is None
            assert r2["state"]["arrival"]["summary"] == "it lists things"  # SV-9d 맞음 뒤에 도착지 설명이 이어진다
            assert h.ai.count("verdict") == 4

    run(body())


def test_sv4a_reset_vm_skips_core_and_keeps_seq(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            runner = h.runners["subj"]
            before = sum(1 for c in runner.calls if "revertToSnapshot" in c)
            lines = turn_lines(h)
            for _ in range(2):  # 두 번 보내도 둘 다 처리된다. 기억하지 않는다
                code, r = await h.act(1, "reset_vm")
                assert code == 200 and r["state"]["seq"] == 1
                await wait_until(lambda: h.sub().vm_ready, 5, "vm back")
            after = sum(1 for c in runner.calls if "revertToSnapshot" in c)
            assert after - before >= 1 and turn_lines(h) == lines
            assert h.sub().practice.last_accepted is None or h.sub().practice.last_accepted.action != "reset_vm"

    run(body())


def test_sv4a_submit_in_run_phase_needs_ready_vm(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.sub().vm.connection.suspend()
            h.sub().vm.connection.report(VmState.DISCONNECTED)
            code, r = await h.act(1, "submit", "text")
            assert code == 503 and r["error"] == "E_VM"
            assert h.ai.count("verdict") == 0 and h.sub().practice.state.seq == 1

    run(body())


def test_sv4a_subject_without_vm_gives_e_vm(tmp_path: Path) -> None:
    folder = make_subject(tmp_path, "novm", vm={})

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            p = await h.ws("novm")
            await p.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            assert h.sub("novm").vm_state.value == "absent"
            code, r = await h.act(1, "submit", "text", name="novm")
            assert code == 503 and r["error"] == "E_VM"
            code, r = await h.act(1, "reset_vm", name="novm")
            assert code == 503 and r["error"] == "E_VM"

    run(body())


def test_sv5_busy_while_ai_turn_runs(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            gate = h.ai.gates["verdict"] = asyncio.Event()
            first = asyncio.ensure_future(h.act(1, "submit", "slow"))
            await wait_until(lambda: h.sub().practice.busy, what="busy")
            t0 = time.monotonic()
            code, r = await h.act(1, "hint")
            assert code == 409 and r["error"] == "E_BUSY" and time.monotonic() - t0 < 1  # 기다리지 않는다
            code, s = await h.get("/api/s/subj/state")
            assert code == 200 and s["state"]["busy"] is True
            gate.set()
            code, r = await first
            assert code == 200 and r["state"]["busy"] is False and r["state"]["seq"] == 2

    run(body())


def test_sv5_busy_state_is_broadcast_before_ai_returns(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await start_unit(h)
            n = len(p.frames)
            gate = h.ai.gates["verdict"] = asyncio.Event()
            first = asyncio.ensure_future(h.act(1, "submit", "slow"))
            await p.wait(lambda f: f["t"] == "state" and f["s"]["busy"] is True, start=n)
            gate.set()
            await first
            last = p.states()[-1]
            assert last["s"]["busy"] is False and last["s"]["seq"] == 2

    run(body())


def test_sv6_text_length_limit(tmp_path: Path) -> None:
    folder = make_subject(tmp_path, "subj", limits={"learner_chars": 20})

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            await start_unit(h)
            code, r = await h.act(1, "submit", "x" * 21)
            assert code == 422 and r["error"] == "E_BAD_INPUT"
            assert h.ai.count("verdict") == 0
            code, r = await h.act(1, "submit", "x" * 20)
            assert code == 200 and r["state"]["seq"] == 2

    run(body())


def test_if23_bad_input_and_unknown_subject(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            for raw in (
                {"seq": "1", "action": "submit", "text": "t"},
                {"seq": True, "action": "submit", "text": "t"},
                {"seq": 1, "action": "dance"},
                {"seq": 1, "action": "submit", "text": 5},
                {"seq": 1, "action": "submit"},
                {"seq": 1, "action": "submit", "text": "   "},
                {"seq": 2, "action": "dispute"},
                [1, 2],
            ):
                code, r = await h.act(0, "", raw=raw)
                assert code == 422 and r["error"] == "E_BAD_INPUT", raw
            resp = await h.client.post(
                "/api/s/subj/act", data="not json", headers={"Authorization": "Bearer test-token-123"}
            )
            assert resp.status == 422 and (await resp.json())["error"] == "E_BAD_INPUT"
            code, r = await h.get("/api/s/ghost/state")
            assert code == 404 and r["error"] == "E_SUBJECT"
            code, r = await h.act(0, "next", name="ghost")
            assert code == 404 and r["error"] == "E_SUBJECT"
            code, r = await h.act(1, "dispute", "no verdict yet")
            assert code == 409 and r["error"] == "E_PHASE"
            assert h.sub().practice.state.seq == 1

    run(body())


def test_sv8a_every_response_carries_rev(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, s = await h.get("/api/s/subj/state")
            assert set(s) == {"state", "rev"} and s["state"]["seq"] == 1
            _, a = await h.act(1, "submit", "x")
            _, b = await h.act(2, "hint")
            assert s["rev"] < a["rev"] < b["rev"]

    run(body())


def test_hint_ladder_and_reveal_then_next(tmp_path: Path) -> None:
    """SV-9-ctx 현재 단위 이름이 든 힌트가 거부되지 않고, 정답 공개 뒤에는 next만 된다 (CO-4a)."""

    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, r = await h.act(1, "hint")
            assert code == 200 and r["state"]["hint_rung"] == 1 and "alpha" in r["state"]["hint_text"]
            assert h.ai.count("hint") == 1  # 첫 시도에 통과했다
            code, r = await h.act(2, "hint")
            assert r["state"]["hint_rung"] == 2
            code, r = await h.act(3, "reveal_confirm")
            assert r["state"]["hint_rung"] == 3 and r["state"]["hint_text"] == "the answer"
            assert r["state"]["seq"] == 5 and r["state"]["arrival"] is not None  # SV-9d 정답 공개 뒤 도착지 설명
            code, r = await h.act(5, "submit", "copying the answer")
            assert code == 409 and r["error"] == "E_PHASE"
            code, r = await h.act(5, "next")
            assert code == 200 and r["state"]["phase"] == "unit_run"
            assert r["state"]["challenge"]["text"] == "beta two" and r["state"]["hint_rung"] == 0

    run(body())


def test_dispute_uses_verdict_role_once(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "explain")
            code, r = await h.act(2, "dispute", "I disagree")
            assert code == 200 and r["state"]["disputed"] is True
            # 배경 카드 기록의 AI 호출이 뒤에 끼어들 수 있으므로 마지막 판정 호출을 찾는다
            last_verdict = [c for c in h.ai.calls if c.role == "verdict"][-1]
            assert "<dispute>I disagree</dispute>" in last_verdict.prompt
            assert "<learner>explain</learner>" in last_verdict.prompt
            code, r = await h.act(r["state"]["seq"], "dispute", "again")
            assert code == 409 and r["error"] == "E_PHASE"
            lines = [json.loads(x) for x in h.sub().paths.turns.read_text(encoding="utf-8").splitlines()]
            dispute_line = [x for x in lines if x["action"] == "dispute"][-1]  # 뒤에 arrive 턴이 이어진다
            assert dispute_line["verdict_before"]["verdict"] == "partial" and dispute_line["learner_text"] == "I disagree"

    run(body())


def test_warmup_predict_submit_needs_no_ai(tmp_path: Path) -> None:
    from lh.core.machine import new_state
    from lh.core.types import Challenge
    from lh.memory.cycle import write_cycle
    from lh.memory.paths import StatePaths
    from dataclasses import replace
    from lh.core.defaults import load_config

    folder = make_subject(tmp_path, "subj")
    cfg = load_config(json.loads((folder / "config" / "subject.json").read_text(encoding="utf-8")))
    st = replace(
        new_state("subj", cfg),
        phase=Phase.WARMUP_PREDICT,
        seq=4,
        challenge=Challenge("warmup", "alpha one", "alpha one", "a1"),
    )
    write_cycle(StatePaths(folder / "_state"), st)

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            code, r = await h.act(4, "submit", "I predict an error")
            assert code == 200 and r["state"]["phase"] == "warmup_run"
            assert r["state"]["prediction"] == "I predict an error" and r["state"]["seq"] == 5
            assert h.ai.calls == []

    run(body())


def test_final_run_check_pass_and_fail(tmp_path: Path) -> None:
    from dataclasses import replace

    from lh.core.defaults import load_config
    from lh.core.machine import new_state
    from lh.core.types import Challenge
    from lh.memory.cycle import write_cycle
    from lh.memory.paths import StatePaths

    folder = make_subject(tmp_path, "subj")
    cfg = load_config(json.loads((folder / "config" / "subject.json").read_text(encoding="utf-8")))
    st = replace(
        new_state("subj", cfg),
        phase=Phase.FINAL_RUN,
        seq=7,
        area_current="a2",
        challenge=Challenge("final", "final situation", None, "a2"),
    )
    write_cycle(StatePaths(folder / "_state"), st)

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            await h.vm_ready()
            tr = h.transports["subj"]
            tr.handler = lambda cmd, user, stdin: (1, "log line\nthe reason it failed\n")
            code, r = await h.act(7, "submit")
            assert code == 200 and r["state"]["phase"] == "final_run" and r["state"]["notice"] == "the reason it failed"
            assert r["state"]["seq"] == 8
            tr.handler = lambda cmd, user, stdin: (0, "")
            code, r = await h.act(8, "submit")
            assert r["state"]["phase"] == "track_done" and r["state"]["seq"] == 9
            code, r = await h.act(9, "next")
            assert code == 409 and r["error"] == "E_PHASE"
            lines = [json.loads(x) for x in h.sub().paths.turns.read_text(encoding="utf-8").splitlines()]
            assert [t["check"]["ok"] for t in lines] == [False, True]
            assert h.ai.calls == []

    run(body())


def test_entering_final_run_resets_vm_with_final_setup(tmp_path: Path) -> None:
    from dataclasses import replace

    from lh.core.defaults import load_config
    from lh.core.machine import new_state
    from lh.core.types import (
        Card, CardKind, CardStatus, Challenge, VerdictReply, Verdict,
    )
    from lh.memory.cards import CardStore
    from lh.memory.cycle import write_cycle
    from lh.memory.paths import StatePaths

    folder = make_subject(tmp_path, "subj")
    (folder / "lab" / "final-setup.sh").write_text("true\n", encoding="utf-8")
    raw = json.loads((folder / "config" / "subject.json").read_text(encoding="utf-8"))
    raw["final_task"]["setup"] = "lab/final-setup.sh"
    (folder / "config" / "subject.json").write_text(json.dumps(raw), encoding="utf-8")
    cfg = load_config(raw)
    paths = StatePaths(folder / "_state")
    store = CardStore(paths)
    ts = "2026-11-26T10:00:00+00:00"
    for area, uses in (("a1", ("u1", "u2")), ("a2", ("u3", "u4"))):
        key = "combo:" + "+".join(uses)
        store.write(Card(key, CardKind.COMBO, area, CardStatus.VERIFIED, ts, ts, ts, 0, uses, None, ()))
    st = replace(
        new_state("subj", cfg),
        phase=Phase.WHY_ANSWER,
        seq=20,
        area_current="a2",
        challenge=Challenge("why", "why?", "combo:u3+u4", "a2", ("u3", "u4")),
        last_verdict=VerdictReply(Verdict.CORRECT, ""),
        arrival=Arrival("s"),
    )
    write_cycle(paths, st)

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            await h.vm_ready()
            runner = h.runners["subj"]
            before = sum(1 for c in runner.calls if "revertToSnapshot" in c)
            code, r = await h.act(20, "next")
            assert code == 200 and r["state"]["phase"] == "final_run" and r["state"]["challenge"]["kind"] == "final"
            await wait_until(
                lambda: sum(1 for c in runner.calls if "revertToSnapshot" in c) > before, what="final reset"
            )
            assert any(c[0] == "sudo -n bash -s 2>&1" for c in h.transports["subj"].calls)
            assert h.ai.calls == []  # 모든 영역이 끝나면 AI 없이 최종 과제로 간다

    run(body())
