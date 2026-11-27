"""처음부터 끝까지 한 사이클 (server.md 5절). 가짜 AI와 가짜 VM으로 턴 로그, 카드, seq, rev를 확인한다."""
from __future__ import annotations

import json
from pathlib import Path

from lh.core.types import CardStatus
from lh.memory.cards import CardStore
from lh.memory.paths import StatePaths

from .harness import Harness, run, wait_until


def _turns(folder: Path) -> list[dict]:
    lines = (folder / "_state" / "turns.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(ln) for ln in lines]


def test_full_scripted_cycle(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            folder = h.folders[0]
            p = await h.ws()
            # SV-8 idle에서 붙으면 system 이벤트가 들어가 첫 단위가 제시된다
            await p.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            await h.vm_ready()
            st = h.sub().practice.view()
            assert st.phase.value == "unit_run" and st.challenge.text == "alpha one"

            # 학습자가 터미널에 입력하면 실행 기록이 잡힌다
            await p.send({"t": "in", "d": "echo hi\r"})
            run_frame = await p.wait(lambda f: f["t"] == "run")
            assert run_frame["r"]["cmd"] == "echo hi" and run_frame["r"]["id"] == "r-2-1"
            await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="run merged")

            seq = h.sub().practice.state.seq
            code, r1 = await h.act(seq, "submit", "my first explanation")
            assert code == 200 and r1["state"]["phase"] == "unit_explain"
            assert r1["state"]["last_verdict"]["verdict"] == "partial"
            assert r1["state"]["seq"] == 2

            code, r2 = await h.act(2, "submit", "better explanation")
            assert r2["state"]["last_verdict"]["verdict"] == "correct" and r2["state"]["seq"] == 4  # 맞음 뒤에 도착지 설명 턴이 이어진다
            assert r2["state"]["arrival"] is not None

            code, r3 = await h.act(4, "next")
            assert r3["state"]["phase"] == "unit_run" and r3["state"]["challenge"]["text"] == "beta two"
            await p.send({"t": "in", "d": "echo again\r"})
            await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="second run")
            code, r4 = await h.act(5, "submit", "explain beta")
            assert r4["state"]["phase"] == "unit_explain" and r4["state"]["seq"] == 7

            # 검증된 단위가 둘이면 조합 목표가 나온다
            code, r5 = await h.act(7, "next")
            assert r5["state"]["phase"] == "combo_run"
            assert r5["state"]["challenge"]["uses"] == ["alpha one", "beta two"]
            await p.send({"t": "in", "d": "echo combo\r"})
            await wait_until(lambda: len(h.sub().practice.state.runs) == 1, what="combo run")
            code, r6 = await h.act(8, "submit", "explain combo")
            assert r6["state"]["phase"] == "combo_explain" and r6["state"]["seq"] == 9

            code, r7 = await h.act(9, "next")
            assert r7["state"]["phase"] == "why_answer"
            assert r7["state"]["challenge"]["text"] == "why did that work"
            code, r8 = await h.act(10, "submit", "because of both")
            assert r8["state"]["last_verdict"]["verdict"] == "correct" and r8["state"]["seq"] == 12

            # 조합이 하나 검증되어 영역이 끝났으므로 다음 영역의 단위로 간다
            code, r9 = await h.act(12, "next")
            s9 = r9["state"]
            assert s9["phase"] == "unit_run" and s9["area_current"] == "a2" and s9["seq"] == 13
            assert s9["challenge"]["text"] == "gamma three"
            assert [a["done"] for a in s9["areas"]] == [True, False]

            # 턴 로그
            turns = _turns(folder)
            assert [t["seq"] for t in turns] == list(range(1, 14))
            assert [t["action"] for t in turns] == [
                "system", "submit", "submit", "arrive", "next", "submit", "arrive", "next", "submit", "next",
                "submit", "arrive", "next",
            ]
            assert turns[1]["runs"][0]["cmd"] == "echo hi"
            assert turns[1]["learner_text"] == "my first explanation"
            assert turns[0]["phase_before"] == "idle" and turns[0]["phase_after"] == "unit_run"

            # cycle.json은 마지막 턴과 같다
            cyc = json.loads((folder / "_state" / "cycle.json").read_text(encoding="utf-8"))
            assert cyc["seq"] == 13 and cyc["phase"] == "unit_run" and "busy" not in cyc

            # 카드 머리 필드는 턴마다 바로 맞춰진다
            await h.drain_jobs()
            store = CardStore(StatePaths(folder / "_state"))
            a = store.read("alpha one").card
            b = store.read("beta two").card
            combo = store.read("combo:alpha one+beta two").card
            assert a.status is CardStatus.VERIFIED and b.status is CardStatus.VERIFIED
            assert combo.status is CardStatus.VERIFIED and combo.neighbors == ("alpha one", "beta two")
            assert a.neighbors == ("beta two",)
            assert a.gist == "learner grasps it"  # 배경 카드 기록 (ME-9)

            # rev는 오르기만 하고 마지막 프레임이 마지막 응답과 같다 (SV-8a)
            revs = [f["rev"] for f in p.states()]
            assert revs == sorted(set(revs)) and revs[-1] == r9["rev"]

            # 측정 기록 (SV-14)
            mlines = (folder / "_state" / "log" / "metrics.jsonl").read_text(encoding="utf-8").splitlines()
            mrecs = [json.loads(m) for m in mlines]
            turn_recs = [m for m in mrecs if "role" in m]
            assert len(turn_recs) == 13
            assert {"ts", "subject", "seq", "role", "attempts", "ms", "fallback", "reject_reasons",
                    "cache_read", "cache_write"} <= set(turn_recs[0])
            assert "my first explanation" not in "\n".join(mlines)

            # 첫 턴 때 일별 사본이 만들어진다 (ME-21)
            assert any((folder / "_state" / "backup").iterdir())

    run(body())
