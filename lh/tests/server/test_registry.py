"""과목 등록 (SV-15, SV-16), 시작 복구 (ME-3a, ME-7), 운영 명령 (server.md 9절)."""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp.test_utils import TestServer

from lh.core.defaults import load_config
from lh.core.machine import new_state
from lh.memory.cycle import write_cycle
from lh.memory.embed import SharedEmbedder
from lh.memory.paths import StatePaths
from lh.server import admin
from lh.server.__main__ import main
from lh.server.app import NoSubjects, build_app
from lh.server.consts import LOCK_FILE
from lh.server.lock import FolderLock, is_held
from lh.server.registry import load_subjects
from lh.server.settings import Settings

from .harness import Harness, make_subject, run
from .test_act import start_unit, turn_lines


def _write_cfg(root: Path, name: str, cfg: dict) -> Path:
    folder = root / name
    (folder / "config").mkdir(parents=True)
    (folder / "config" / "subject.json").write_text(json.dumps(cfg), encoding="utf-8")
    return folder


def test_sv16_duplicate_vmx_or_host_is_rejected(tmp_path: Path) -> None:
    a = make_subject(tmp_path, "a", 1)
    same_vmx = make_subject(tmp_path, "b", 2)
    cfg = json.loads((same_vmx / "config" / "subject.json").read_text(encoding="utf-8"))
    cfg["vm"]["vmx"] = "/fake//a.vmx"  # 중복 구분자가 있어도 같은 파일이다
    (same_vmx / "config" / "subject.json").write_text(json.dumps(cfg), encoding="utf-8")
    same_host = make_subject(tmp_path, "c", 1)  # host 10.0.0.1이 a와 같다
    fine = make_subject(tmp_path, "d", 4)
    ok, rejected = load_subjects([a, same_vmx, same_host, fine])
    assert [s.id for s in ok] == ["a", "d"]
    reasons = {Path(r.folder).name: r.reason for r in rejected}
    assert "vmx" in reasons["b"] and "a" in reasons["b"] and "host" in reasons["c"]


def test_sv16_empty_areas_and_broken_config_are_rejected(tmp_path: Path) -> None:
    empty = _write_cfg(tmp_path, "empty", {"areas": []})
    dup = _write_cfg(tmp_path, "dup", {"areas": [{"id": "x", "label": "X"}, {"id": "x", "label": "Y"}]})
    bad = tmp_path / "bad"
    (bad / "config").mkdir(parents=True)
    (bad / "config" / "subject.json").write_text("{not json", encoding="utf-8")
    none = tmp_path / "none"
    none.mkdir()
    good = _write_cfg(tmp_path, "good", {"areas": [{"id": "x", "label": "X"}]})
    ok, rejected = load_subjects([empty, dup, bad, none, good])
    assert [s.id for s in ok] == ["good"]
    assert {Path(r.folder).name for r in rejected} == {"empty", "dup", "bad", "none"}
    assert all(r.reason for r in rejected)


def test_sv16_rejected_subject_is_not_listed_and_reason_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    good = make_subject(tmp_path, "good", 1)
    empty = _write_cfg(tmp_path, "empty", {"areas": []})

    async def body() -> None:
        with caplog.at_level(logging.ERROR, logger="lh.server.app"):
            async with Harness(tmp_path, folders=[good, empty]) as h:
                code, b = await h.get("/api/subjects")
                assert [s["id"] for s in b] == ["good"]
                code, b = await h.get("/api/s/empty/state")
                assert code == 404 and b["error"] == "E_SUBJECT"
        assert any("empty" in r.getMessage() and "areas" in r.getMessage() for r in caplog.records)

    run(body())


def test_sv16_no_registered_subject_refuses_to_start(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = _write_cfg(tmp_path, "empty", {"areas": []})
    with pytest.raises(NoSubjects):
        build_app(Settings(subjects=(empty,), token="t"))
    code = main([], {"LH_SUBJECTS": str(empty), "LH_TOKEN": "t", "LH_LOG_DIR": str(tmp_path / "logs")})
    assert code == 3


def test_sv15_config_hash_mismatch_warns_and_fixes_area(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    folder = make_subject(tmp_path, "subj")
    cfg = load_config(json.loads((folder / "config" / "subject.json").read_text(encoding="utf-8")))
    stale = replace(new_state("subj", cfg), config_hash="oldhash", area_current="removed_area", seq=3)
    write_cycle(StatePaths(folder / "_state"), stale)

    async def body() -> None:
        with caplog.at_level(logging.WARNING, logger="lh.server.registry"):
            async with Harness(tmp_path, folders=[folder]) as h:
                st = h.sub().practice.state
                assert st.seq == 3 and st.area_current == "a1" and st.config_hash == cfg.config_hash
        msgs = " ".join(r.getMessage() for r in caplog.records)
        assert "oldhash" in msgs and "removed_area" in msgs
        saved = json.loads((folder / "_state" / "cycle.json").read_text(encoding="utf-8"))
        assert saved["config_hash"] == cfg.config_hash and saved["area_current"] == "a1"

    run(body())


def test_me3a_missing_cycle_json_is_rebuilt_from_turn_log_on_start(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "x")
            folder = h.folders[0]
        (folder / "_state" / "cycle.json").unlink()
        async with Harness(tmp_path, folders=[folder]) as h2:
            st = h2.sub().practice.state
            assert st.seq == 2 and st.phase.value == "unit_explain" and st.challenge.text == "alpha one"
            assert st.last_verdict.verdict.value == "partial" and st.runs == ()
            code, r = await h2.act(2, "submit", "again")  # 되살린 상태에서 이어 간다
            assert code == 200 and r["state"]["seq"] == 3

    run(body())


def test_me7_deleted_card_is_rebuilt_and_queued_for_gist(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            await h.act(1, "submit", "x")
            await h.drain_jobs()
            folder = h.folders[0]
        paths = StatePaths(folder / "_state")
        paths.card("alpha one").unlink()
        async with Harness(tmp_path, folders=[folder]) as h2:
            await h2.drain_jobs()
            card = h2.sub().store.read("alpha one").card
            assert card.status.value == "partial" and card.gist == "learner grasps it"
            assert h2.ai.count("card") == 1

    run(body())


def test_folder_lock_blocks_second_server_on_same_subject(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            # 같은 폴더를 다른 서버가 또 열 수 없다
            assert is_held(h.folders[0] / LOCK_FILE)
            server = TestServer(build_app(Settings(subjects=tuple(h.folders), token="t"), _deps()))
            with pytest.raises(NoSubjects):
                await server.start_server()
        assert not is_held(h.folders[0] / LOCK_FILE)  # 서버가 닫히면 풀린다

    run(body())


def _deps():  # type: ignore[no-untyped-def]
    from lh.server.app import AppDeps
    from lh.server.fake import ScriptedAi
    from lh.server.vmwire import fake_vm_factory

    return AppDeps(
        ai=ScriptedAi({}), vm_factory=fake_vm_factory(), embedder=SharedEmbedder(factory=lambda: 1 / 0)
    )


# ---------------------------------------------------------------- server.md 9절 운영 명령


def test_admin_new_track_archives_state_and_starts_empty(tmp_path: Path) -> None:
    folder = make_subject(tmp_path, "subj")
    state = folder / "_state"
    (state / "cards").mkdir(parents=True)
    (state / "turns.jsonl").write_text("{}\n", encoding="utf-8")
    target = admin.new_track(folder)
    assert target.parent.name == "_state_archive" and (target / "turns.jsonl").read_text(encoding="utf-8") == "{}\n"
    assert (target / "cards").is_dir() and state.is_dir() and list(state.iterdir()) == []
    assert len(target.name) == 10 and target.name[4] == "-"
    with pytest.raises(admin.AdminError):  # 같은 날 두 번째는 보관함을 덮어쓰지 않는다
        admin.new_track(folder)


def test_admin_new_track_refuses_while_server_holds_the_folder(tmp_path: Path) -> None:
    folder = make_subject(tmp_path, "subj")
    (folder / "_state").mkdir()
    (folder / "_state" / "turns.jsonl").write_text("{}\n", encoding="utf-8")
    lock = FolderLock(folder / LOCK_FILE)
    assert lock.acquire()
    try:
        with pytest.raises(admin.AdminError):
            admin.new_track(folder)
        assert (folder / "_state" / "turns.jsonl").exists()
        assert admin.main(["new-track", str(folder)]) == 1
    finally:
        lock.release()
    assert admin.main(["new-track", str(folder)]) == 0


def test_admin_new_track_then_server_starts_fresh(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            await start_unit(h)
            folder = h.folders[0]
        admin.new_track(folder)
        async with Harness(tmp_path, folders=[folder]) as h2:
            assert h2.sub().practice.state.seq == 0 and h2.sub().practice.state.phase.value == "idle"
            assert turn_lines(h2) == 0

    run(body())


def test_admin_reindex_rebuilds_from_cards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lh.core.types import Card, CardKind, CardStatus
    from lh.memory.cards import CardStore

    monkeypatch.setattr(admin, "shared", lambda: SharedEmbedder(factory=lambda: 1 / 0))
    folder = make_subject(tmp_path, "subj")
    paths = StatePaths(folder / "_state")
    ts = "2026-11-26T10:00:00+00:00"
    CardStore(paths).write(Card("alpha one", CardKind.UNIT, "a1", CardStatus.VERIFIED, ts, ts, ts, 0, (), "gist", ()))
    paths.index.mkdir(parents=True)
    (paths.index / "junk").write_text("old", encoding="utf-8")
    assert admin.reindex(folder) == 1
    assert paths.fts.exists() and paths.signature.exists() and not (paths.index / "junk").exists()
    assert admin.main(["reindex", str(folder)]) == 0
    assert admin.main(["reindex", str(tmp_path / "missing")]) == 1
