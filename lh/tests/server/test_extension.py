"""과목 확장 SV-18..SV-23 (SoT 9절)과 서버 쪽 ME-26..ME-28."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from lh.core.types import CardStatus, Mode
from lh.server.registry import load_subjects

from .harness import SCRIPTS, Harness, make_subject, run, wait_until
from .test_act import start_unit, turn_lines

CATALOG = [
    {
        "unit": "alpha one",
        "form": "cmd",
        "area": "a1",
        "stars": 3,
        "usage": "daily use",
        "files": [{"path": "/etc/alpha", "about": "alpha settings"}],
        "predict": False,
    }
]


def _subject_with(root: Path, name: str, index: int = 1, **files: Any) -> Path:
    folder = make_subject(root, name, index)
    for rel, data in files.items():
        (folder / "config" / rel).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return folder


async def start_sandbox(h: Harness, cmd: str = "echo hi") -> Any:
    """샌드박스 화면을 붙이고 명령 하나를 실행해 그 상태에 기록이 쌓이게 한다."""
    p = await h.ws(mode="sandbox")
    await p.wait(lambda f: f["t"] == "state")
    await h.vm_ready()
    await p.send({"t": "in", "d": cmd + "\r"})
    await wait_until(lambda: h.sub().slot(Mode.SANDBOX).state.runs, what="sandbox run merged")
    return p


# ---------------------------------------------------------------- SV-18 화면 경로


def _static(tmp_path: Path) -> Path:
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "cycle.html").write_text("<html>cycle</html>", encoding="utf-8")
    (static / "index.html").write_text("<html>v5</html>", encoding="utf-8")
    (static / "assets" / "a.js").write_text("console.log(1)", encoding="utf-8")
    return static


def test_sv18_screen_routes_serve_cycle_html_for_registered_paths(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, static=_static(tmp_path)) as h:
            for url in ("/", "/cycle.html", "/subj/practice", "/subj/sandbox"):
                r = await h.client.get(url)
                assert r.status == 200 and "cycle" in await r.text(), url
            r = await h.client.get("/assets/a.js")
            assert r.status == 200 and "console.log" in await r.text()

    run(body())


def test_sv18_unknown_paths_are_404_not_the_v5_index(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, static=_static(tmp_path)) as h:
            for url in ("/nope/practice", "/nope/sandbox", "/subj", "/subj/other", "/some/route", "/assets/none.js"):
                r = await h.client.get(url)
                assert r.status == 404, url
                assert "v5" not in await r.text()

    run(body())


def test_sv18_subjects_list_has_path_and_dir_map(tmp_path: Path) -> None:
    folder = make_subject(
        tmp_path, "subj", path="my-subj", dir_map=[{"path": "/etc/alpha", "label": "alpha dir"}]
    )

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder], static=_static(tmp_path)) as h:
            code, b = await h.get("/api/subjects")
            assert code == 200
            assert b == [
                {
                    "id": "subj",
                    "label": "Label subj",
                    "path": "my-subj",
                    "dir_map": [{"path": "/etc/alpha", "label": "alpha dir"}],
                }
            ]
            assert (await h.client.get("/my-subj/sandbox")).status == 200
            assert (await h.client.get("/subj/sandbox")).status == 404  # 폴더 이름이 아니라 path가 주소다

    run(body())


# ---------------------------------------------------------------- SV-19 모드별 상태


def test_sv19_rest_state_and_act_select_the_mode_and_default_to_practice(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            code, b = await h.get("/api/s/subj/state")
            assert code == 200 and b["state"]["mode"] == "practice" and b["state"]["seq"] == 1
            code, sb = await h.get("/api/s/subj/state?mode=sandbox")
            assert sb["state"]["mode"] == "sandbox" and sb["state"]["phase"] == "sandbox"
            assert sb["state"]["seq"] == 0 and sb["state"]["challenge"] is None
            code, bad = await h.get("/api/s/subj/state?mode=nope")
            assert code == 422 and bad["error"] == "E_BAD_INPUT"
            code, r = await h.act(1, "submit", "x", mode="practice")
            assert code == 200 and r["state"]["seq"] == 2
            # 샌드박스의 seq는 따로다. practice의 seq로 보내면 낡은 요청이다.
            code, r = await h.act(2, "review", "x", mode="sandbox")
            assert code == 409 and r["error"] == "E_STALE" and r["state"]["mode"] == "sandbox"

    run(body())


def test_sv19_websocket_streams_only_the_chosen_mode(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            pp = await h.ws()  # mode 없음은 practice
            ps = await h.ws(mode="sandbox")
            first_p = await pp.wait(lambda f: f["t"] == "state")
            first_s = await ps.wait(lambda f: f["t"] == "state")
            assert first_p["s"]["mode"] == "practice" and first_s["s"]["mode"] == "sandbox"
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            await h.vm_ready()
            code, _ = await h.act(1, "topic", "joins", mode="practice")
            assert code == 200
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 2)
            assert {f["s"]["mode"] for f in ps.states()} == {"sandbox"}
            assert all(f["s"]["mode"] == "practice" for f in pp.states())

    run(body())


def test_sv19_unknown_ws_mode_is_refused(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await h.ws(mode="elsewhere")
            await p.closed.wait()
            assert p.close_code == 1008 and p.states() == []

    run(body())


def test_sv19_each_mode_writes_its_own_state_file_and_shares_the_turn_log(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            ps = await start_sandbox(h)
            code, r = await h.act(0, "review", "my words", mode="sandbox")
            assert code == 200 and r["state"]["seq"] == 1
            await h.drain_jobs()
            st = h.folders[0] / "_state"
            assert json.loads((st / "cycle.json").read_text(encoding="utf-8"))["mode"] == "practice"
            assert json.loads((st / "sandbox.json").read_text(encoding="utf-8"))["mode"] == "sandbox"
            lines = [json.loads(x) for x in (st / "turns.jsonl").read_text(encoding="utf-8").splitlines()]
            assert [(x["mode"], x["seq"]) for x in lines] == [("practice", 1), ("sandbox", 1)]
            await ps.close()

    run(body())


def test_sv19_restart_recovers_both_modes_separately(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await start_sandbox(h)
            await h.act(0, "review", "words", mode="sandbox")
            await h.act(1, "submit", "x")
            folder = h.folders[0]
        (folder / "_state" / "sandbox.json").unlink()
        async with Harness(tmp_path, folders=[folder]) as h2:
            assert h2.sub().slot(Mode.PRACTICE).state.seq == 3  # 맞음 뒤에 도착지 설명 턴이 이어짐
            sb = h2.sub().slot(Mode.SANDBOX).state
            assert sb.seq == 1 and sb.phase.value == "sandbox" and sb.last_verdict is not None

    run(body())


def test_sv19_runs_go_to_the_mode_of_the_terminal_user(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            pp = await h.ws()
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            ps = await h.ws(mode="sandbox")
            await ps.wait(lambda f: f["t"] == "state")
            await h.vm_ready()
            await ps.send({"t": "in", "d": "echo from-sandbox\r"})
            run_frame = await ps.wait(lambda f: f["t"] == "run")
            await wait_until(lambda: h.sub().slot(Mode.SANDBOX).state.runs, what="sandbox run")
            assert [r.cmd for r in h.sub().practice.state.runs] == []
            assert run_frame["r"]["id"] == "r-1-1"  # 샌드박스 seq 0 다음 턴 순번
            assert not any(f["t"] == "run" for f in pp.frames)  # practice 화면에는 가지 않는다
            await pp.send({"t": "in", "d": "echo from-practice\r"})
            await wait_until(lambda: h.sub().practice.state.runs, what="practice run")
            assert [r.cmd for r in h.sub().practice.state.runs] == ["echo from-practice"]
            assert [r.cmd for r in h.sub().slot(Mode.SANDBOX).state.runs] == ["echo from-sandbox"]

    run(body())


def test_sv19_run_during_a_practice_turn_reaches_the_sandbox_state_after_the_lock_frees(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            ps = await h.ws(mode="sandbox")
            await ps.wait(lambda f: f["t"] == "state")
            gate = __import__("asyncio").Event()
            h.ai.gates["verdict"] = gate
            task = __import__("asyncio").ensure_future(h.act(1, "submit", "x"))
            await wait_until(lambda: h.sub().practice.busy, what="busy")
            await ps.send({"t": "in", "d": "echo during\r"})
            await wait_until(lambda: h.sub().slot(Mode.SANDBOX).pending_runs, what="pending")
            assert h.sub().slot(Mode.SANDBOX).state.runs == ()
            gate.set()
            await task
            await wait_until(lambda: h.sub().slot(Mode.SANDBOX).state.runs, what="flushed")

    run(body())


# ---------------------------------------------------------------- SV-20 샌드박스 처리


def test_sv20_sandbox_connection_does_not_start_the_first_unit(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await h.ws(mode="sandbox")
            await p.wait(lambda f: f["t"] == "state")
            await h.vm_ready()
            await __import__("asyncio").sleep(0.2)
            assert h.sub().practice.state.seq == 0 and h.ai.count("unit") == 0
            assert turn_lines(h) == 0 if h.sub().paths.turns.exists() else True
            pp = await h.ws()  # practice 화면이 붙으면 그때 시작한다
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)

    run(body())


def test_sv20_review_with_explanation_judges_and_updates_the_card(tmp_path: Path) -> None:
    scripts = {
        **SCRIPTS,
        "verdict": [
            '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}'
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_sandbox(h, "echo hi")
            code, r = await h.act(0, "review", "it prints hi", mode="sandbox")
            s = r["state"]
            assert code == 200 and s["seq"] == 1 and s["phase"] == "sandbox" and s["challenge"] is None
            assert s["last_verdict"]["verdict"] == "correct" and s["arrival"] is None
            await h.drain_jobs()
            card = h.sub().store.read("echo hi").card
            assert card.status is CardStatus.VERIFIED and card.form == "cmd"
            assert h.ai.count("card") == 1  # 판정이 있었으니 배경 기록도 돈다 (ME-8)
            rec = json.loads(h.sub().paths.turns.read_text(encoding="utf-8").splitlines()[-1])
            assert rec["action"] == "review" and rec["mode"] == "sandbox"
            assert rec["challenge"]["card_key"] == "echo hi" and rec["learner_text"] == "it prints hi"
            # 샌드박스에서 verified가 된 단위는 일반 모드의 이미 아는 단위다 (ME-27)
            assert "echo hi" in {c.key for c in h.sub().store.load_all().cards if c.status is CardStatus.VERIFIED}

    run(body())


def test_sv20_review_without_explanation_gives_arrival_and_a_presented_card(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_sandbox(h, "echo hi")
            code, r = await h.act(0, "review", mode="sandbox")
            s = r["state"]
            assert code == 200 and s["seq"] == 1 and s["last_verdict"] is None
            assert s["arrival"]["summary"] == "it lists things"
            await h.drain_jobs()
            assert h.ai.count("verdict") == 0 and h.ai.count("arrive") == 1 and h.ai.count("card") == 0
            assert h.sub().store.read("echo hi").card.status is CardStatus.PRESENTED

    run(body())


def test_sv20_arrive_only_keeps_an_existing_card_status(tmp_path: Path) -> None:
    scripts = {
        **SCRIPTS,
        "verdict": [
            '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}'
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_sandbox(h, "echo hi")
            await h.act(0, "review", "words", mode="sandbox")
            code, r = await h.act(1, "review", None, mode="sandbox")
            assert code == 200 and r["state"]["arrival"] is not None
            assert h.sub().store.read("echo hi").card.status is CardStatus.VERIFIED

    run(body())


def test_sv20_review_rules_no_run_wrong_action_and_idempotency(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            code, r = await h.act(0, "review", "x", mode="sandbox")
            assert code == 422 and r["error"] == "E_NO_RUN"
            for action in ("next", "hint", "submit", "giveup", "dispute", "topic"):
                code, r = await h.act(0, action, "x", mode="sandbox")
                assert code == 409 and r["error"] == "E_PHASE", action
            await start_sandbox(h)
            c1, r1 = await h.act(0, "review", "same", mode="sandbox")
            c2, r2 = await h.act(0, "review", "same", mode="sandbox")  # SV-4 두 번 누름
            assert c1 == c2 == 200 and r1 == r2 and h.ai.count("verdict") == 1

    run(body())


def test_sv20_review_shares_the_lock_with_practice(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_sandbox(h)
            await h.sub().lock.acquire()
            try:
                code, r = await h.act(0, "review", "x", mode="sandbox")
                assert code == 409 and r["error"] == "E_BUSY"
            finally:
                h.sub().lock.release()

    run(body())


def test_sv20_review_text_limit_and_fallback_keep_the_state(tmp_path: Path) -> None:
    scripts = {**SCRIPTS, "verdict": ["!error"]}

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_sandbox(h)
            too_long = "x" * (h.sub().cfg.limits.learner_chars + 1)
            code, r = await h.act(0, "review", too_long, mode="sandbox")
            assert code == 422 and r["error"] == "E_BAD_INPUT"
            code, r = await h.act(0, "review", "words", mode="sandbox")
            assert code == 200 and r["state"]["fallback"] == "fallback text" and r["state"]["seq"] == 0
            assert not h.sub().paths.turns.exists()

    run(body())


def test_sv20_hint_intent_is_not_accepted_in_the_sandbox_and_the_prompt_sees_only_the_last_run(
    tmp_path: Path,
) -> None:
    scripts = {
        **SCRIPTS,
        "verdict": [
            '{"intent": "hint", "verdict": "wrong", "good": "g", "look": null, "terms": []}',
            '{"intent": "explain", "verdict": "partial", "good": "ok", "look": "more", "terms": []}',
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            p = await start_sandbox(h, "echo first")
            await p.send({"t": "in", "d": "echo second\r"})
            await wait_until(lambda: len(h.sub().slot(Mode.SANDBOX).state.runs) == 2, what="two runs")
            code, r = await h.act(0, "review", "words", mode="sandbox")
            assert code == 200 and r["state"]["last_verdict"]["verdict"] == "partial"
            calls = [c for c in h.ai.calls if c.role == "verdict"]
            assert len(calls) == 2 and "intent_not_allowed_in_sandbox" in calls[1].prompt
            assert "$ echo second" in calls[0].prompt and "$ echo first" not in calls[0].prompt

    run(body())


# ---------------------------------------------------------------- SV-21 단위 정보


def test_sv21_catalog_meta_is_attached_and_fills_the_arrival_fixed_slots(tmp_path: Path) -> None:
    folder = _subject_with(tmp_path, "subj", **{"catalog.json": CATALOG})
    scripts = {
        **SCRIPTS,
        "verdict": [
            '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}'
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder], scripts=scripts) as h:
            await start_unit(h)
            ch = h.sub().practice.state.challenge
            assert ch.meta.source == "catalog" and ch.meta.stars == 3
            code, r = await h.act(1, "submit", "words")
            arr = r["state"]["arrival"]
            assert arr["usage"] == "daily use" and arr["files"] == [{"path": "/etc/alpha", "about": "alpha settings"}]
            assert not h.sub().paths.candidates.exists()  # 카탈로그 단위는 후보로 남기지 않는다

    run(body())


def test_sv21_ai_meta_is_attached_and_appended_to_the_candidates_file(tmp_path: Path) -> None:
    folder = _subject_with(tmp_path, "subj", **{"catalog.json": CATALOG})
    unit = (
        '{"unit": "beta two", "area": "a1", "meta": {"stars": 2, "usage": "sometimes", '
        '"files": [{"path": "/etc/beta", "about": "beta file"}], "predict": false}}'
    )
    scripts = {**SCRIPTS, "unit": [unit]}

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder], scripts=scripts) as h:
            await start_unit(h, with_run=False)
            ch = h.sub().practice.state.challenge
            assert ch.text == "beta two" and ch.meta.source == "ai"
            lines = h.sub().paths.candidates.read_text(encoding="utf-8").splitlines()
            assert len(lines) == 1
            got = json.loads(lines[0])
            assert {k: got[k] for k in ("unit", "form", "area", "stars", "usage", "files", "predict")} == {
                "unit": "beta two",
                "form": "cmd",
                "area": "a1",
                "stars": 2,
                "usage": "sometimes",
                "files": [{"path": "/etc/beta", "about": "beta file"}],
                "predict": False,
            }
            assert got["ts"]

    run(body())


def test_sv21_sandbox_target_takes_catalog_meta_and_never_writes_a_candidate(tmp_path: Path) -> None:
    folder = _subject_with(tmp_path, "subj", **{"catalog.json": CATALOG})

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            await start_sandbox(h, "alpha one")
            code, r = await h.act(0, "review", None, mode="sandbox")
            assert r["state"]["arrival"]["usage"] == "daily use"
            assert not h.sub().paths.candidates.exists()

    run(body())


# ---------------------------------------------------------------- SV-22 등록 검사


def test_sv22_path_defaults_to_folder_name_and_must_be_unique_and_valid(tmp_path: Path) -> None:
    a = make_subject(tmp_path, "alpha", 1)
    dup = make_subject(tmp_path, "beta", 2, path="alpha")  # 다른 과목의 폴더 이름과 같은 path
    bad_name = make_subject(tmp_path, "Bad_Name", 3)  # 폴더 이름이 path 형식이 아니고 path도 없음
    bad_path = make_subject(tmp_path, "gamma", 4, path="UPPER")
    long_path = make_subject(tmp_path, "delta", 5, path="x" * 25)
    fine = make_subject(tmp_path, "epsilon", 6, path="eps-1")
    ok, rejected = load_subjects([a, dup, bad_name, bad_path, long_path, fine])
    assert [(s.id, s.cfg.path) for s in ok] == [("alpha", "alpha"), ("epsilon", "eps-1")]
    reasons = {Path(r.folder).name: r.reason for r in rejected}
    assert "alpha" in reasons["beta"] and "SV-22" in reasons["beta"]
    assert "Bad_Name" in reasons["Bad_Name"] and "IF-27" in reasons["Bad_Name"]
    assert set(reasons) == {"beta", "Bad_Name", "gamma", "delta"}


def test_sv22_valid_catalog_is_loaded_without_changing_the_config_hash(tmp_path: Path) -> None:
    plain = make_subject(tmp_path, "plain", 1)
    withcat = _subject_with(tmp_path, "withcat", 2, **{"catalog.json": CATALOG})
    ok, _ = load_subjects([plain, withcat])
    by = {s.id: s.cfg for s in ok}
    assert by["plain"].catalog == () and [e.unit for e in by["withcat"].catalog] == ["alpha one"]
    (withcat / "config" / "catalog.json").unlink()
    assert by["withcat"].config_hash == load_subjects([withcat])[0][0].cfg.config_hash


@pytest.mark.parametrize(
    "bad",
    [
        "{not json",
        {"unit": "x"},  # 목록이 아님
        [{"unit": "x", "form": "cmd", "area": "nope", "stars": 1, "usage": "u"}],  # 모르는 영역
        [{"unit": "x", "form": "cmd", "area": "a1", "stars": 9, "usage": "u"}],  # 별 수
    ],
)
def test_sv22_bad_catalog_registers_without_catalog_and_logs_the_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bad: Any
) -> None:
    folder = _subject_with(tmp_path, "subj", **{"catalog.json": bad})
    with caplog.at_level(logging.WARNING, logger="lh.server.registry"):
        ok, rejected = load_subjects([folder])
    assert [s.id for s in ok] == ["subj"] and rejected == []
    assert ok[0].cfg.catalog == ()
    assert any("catalog.json" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- SV-23 오늘 수업


def test_sv23_topic_changes_state_only_raises_seq_and_logs_the_turn(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            calls_before = len(h.ai.calls)
            code, r = await h.act(1, "topic", "joins today")
            s = r["state"]
            assert code == 200 and s["seq"] == 2 and s["topic"]["text"] == "joins today"
            assert s["phase"] == "unit_run" and s["challenge"]["text"] == "alpha one"
            assert len(h.ai.calls) == calls_before  # AI를 부르지 않는다
            last = json.loads(h.sub().paths.turns.read_text(encoding="utf-8").splitlines()[-1])
            assert last["action"] == "topic" and last["learner_text"] == "joins today" and last["mode"] == "practice"
            await h.drain_jobs()
            assert h.ai.count("card") == 0  # 카드 작업도 없다
            code, r = await h.act(2, "topic", "")  # 빈 문장은 지움
            assert r["state"]["topic"] is None and r["state"]["seq"] == 3
            code, r = await h.act(3, "topic", "x" * 61)
            assert code == 422 and r["error"] == "E_BAD_INPUT"

    run(body())


def test_sv23_topic_lets_the_unit_validation_accept_another_area_and_marks_the_card(tmp_path: Path) -> None:
    other_area = '{"unit": "gamma three", "area": "a2"}'
    scripts = {
        **SCRIPTS,
        "unit": ['{"unit": "alpha one", "area": "a1"}', other_area, other_area],
        "verdict": [
            '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}'
        ],
    }

    async def body() -> None:
        async with Harness(tmp_path, scripts=scripts) as h:
            await start_unit(h)
            await h.act(1, "submit", "words")  # 맞음, 도착지 설명까지 seq 3
            # 오늘 수업이 없으면 현재 영역(a1)이 아닌 단위는 거부되어 기본 문구로 끝난다
            code, r = await h.act(3, "next")
            assert code == 200 and r["state"]["fallback"] == "fallback text" and r["state"]["seq"] == 3
            code, r = await h.act(3, "topic", "second area")
            assert r["state"]["seq"] == 4
            code, r = await h.act(4, "next")
            s = r["state"]
            assert s["fallback"] is None and s["challenge"]["text"] == "gamma three" and s["challenge"]["area"] == "a2"
            await h.drain_jobs()
            card = h.sub().store.read("gamma three").card
            assert [c.topic for c in card.classes] == ["second area"]
            prompts = [c.prompt for c in h.ai.calls if c.role == "unit"]
            assert "<topic>second area</topic>" in prompts[-1] and "<topic>second area</topic>" not in prompts[0]

    run(body())


def test_sv23_topic_is_practice_only(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            code, r = await h.act(0, "topic", "x", mode="sandbox")
            assert code == 409 and r["error"] == "E_PHASE"

    run(body())


# ---------------------------------------------------------------- ME-28 서버 쪽


def test_me28_captured_runs_fill_dirs_seen_in_both_modes_and_persist(tmp_path: Path) -> None:
    folder = make_subject(
        tmp_path, "subj", dir_map=[{"path": "/etc/alpha", "label": "a"}, {"path": "/var/log", "label": "b"}]
    )

    async def body() -> None:
        async with Harness(tmp_path, folders=[folder]) as h:
            pp = await h.ws()
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            ps = await h.ws(mode="sandbox")
            await ps.wait(lambda f: f["t"] == "state")
            await h.vm_ready()
            await ps.send({"t": "in", "d": "ls /etc/alpha/conf\r"})
            await ps.wait(lambda f: f["t"] == "state" and f["s"]["dirs_seen"] == ["/etc/alpha"])
            await pp.wait(lambda f: f["t"] == "state" and f["s"]["dirs_seen"] == ["/etc/alpha"])
            code, b = await h.get("/api/s/subj/state?mode=sandbox")
            assert b["state"]["dirs_seen"] == ["/etc/alpha"]
            await pp.send({"t": "in", "d": "echo nothing\r"})
            await pp.send({"t": "in", "d": "cat /var/log/x\r"})
            await ps.wait(lambda f: f["t"] == "state" and f["s"]["dirs_seen"] == ["/etc/alpha", "/var/log"])
        saved = json.loads((folder / "_state" / "dirs_seen.json").read_text(encoding="utf-8"))
        assert saved == ["/etc/alpha", "/var/log"]
        async with Harness(tmp_path, folders=[folder]) as h2:
            assert h2.sub().practice.view().dirs_seen == ("/etc/alpha", "/var/log")

    run(body())


def test_me27_server_enqueues_card_jobs_with_the_turn_mode(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "x")  # practice seq 2
            await start_sandbox(h)
            code, r = await h.act(0, "review", "words", mode="sandbox")  # sandbox seq 1
            assert code == 200
            await h.drain_jobs()
            assert h.sub().store.read("echo hi").card.status is CardStatus.VERIFIED  # 두 번째 판정(맞음)
            assert h.sub().store.read("alpha one").card.status is CardStatus.PARTIAL
            assert h.ai.count("card") == 2

    run(body())
