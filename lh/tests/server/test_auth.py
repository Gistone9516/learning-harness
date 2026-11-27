"""인증과 노출 (SV-1, SV-2, SV-3), 연결 직후 메시지 순서 (SV-7)."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from lh.server import auth
from lh.server.__main__ import main
from lh.server.settings import Settings, SettingsError

from .harness import TOKEN, Harness, run, wait_until


def test_sv1_http_requires_bearer_token(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            for path in ("/api/subjects", "/api/s/subj/state"):
                code, b = await h.get(path, token=None)
                assert code == 401 and b["error"] == "E_AUTH"
                code, b = await h.get(path, token="wrong")
                assert code == 401 and b["error"] == "E_AUTH"
            code, b = await h.act(0, "next", raw={"seq": 0, "action": "next"})
            assert code == 200  # 올바른 토큰은 통과한다
            r = await h.client.post("/api/s/subj/act", json={"seq": 0, "action": "next"})
            assert r.status == 401
            code, b = await h.get("/api/subjects")
            assert code == 200 and b == [{"id": "subj", "label": "Label subj", "path": "subj", "dir_map": []}]

    run(body())


def test_sv1_health_needs_no_token(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            code, b = await h.get("/api/health", token=None)
            assert code == 200 and b == {"ok": True}

    run(body())


def test_sv1_ws_wrong_token_is_closed_without_frames(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await h.ws(token="nope")
            await asyncio.wait_for(p.closed.wait(), 3)
            assert p.close_code == 1008 and p.frames == []
            assert h.sub().practice.state.seq == 0  # 인증 실패한 연결은 시작 턴도 일으키지 않는다

    run(body())


def test_sv1_ws_auth_timeout_closes_connection(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path, ws_auth_timeout_s=0.3) as h:
            t0 = time.monotonic()
            p = await h.ws(auth=False)
            await asyncio.wait_for(p.closed.wait(), 3)
            assert time.monotonic() - t0 < 2.5
            assert p.close_code == 1008 and p.frames == []

    run(body())


def test_sv1_ws_first_message_must_be_auth(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p = await h.ws(auth=False)
            await p.send({"t": "in", "d": "ls\r"})
            await asyncio.wait_for(p.closed.wait(), 3)
            assert p.frames == []

    run(body())


def test_sv1_token_in_url_is_not_accepted(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            ws = await h.client.ws_connect(f"/api/s/subj/ws?token={TOKEN}")
            msg = await asyncio.wait_for(ws.receive(), 3)
            assert msg.type.name in ("CLOSE", "CLOSING", "CLOSED")

    run(body())


def test_sv1_default_auth_timeout_is_two_seconds() -> None:
    assert Settings(subjects=(Path("x"),), token="t").ws_auth_timeout_s == 2.0


def test_sv1_token_compare_is_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[bytes, bytes]] = []
    real = auth.hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        seen.append((a, b))
        return real(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    assert auth.token_ok("abc", "abc") and not auth.token_ok("abd", "abc")
    assert not auth.token_ok("abcd", "abc") and not auth.token_ok(None, "abc")
    assert len(seen) == 3
    assert auth.bearer_token("Bearer  xyz ") == "xyz" and auth.bearer_token("Basic xyz") is None


def test_sv2_bind_all_interfaces_is_refused() -> None:
    base = {"LH_SUBJECTS": "a;b", "LH_TOKEN": "t"}
    for bad in ("0.0.0.0", "::", ""):
        with pytest.raises(SettingsError):
            Settings.from_env({**base, "LH_BIND": bad})
    s = Settings.from_env({**base, "LH_BIND": "100.64.0.5", "LH_PORT": "9000"})
    assert s.bind == "100.64.0.5" and s.port == 9000 and [str(p) for p in s.subjects] == ["a", "b"]


def test_sv2_main_refuses_to_start_on_all_interfaces(capsys: pytest.CaptureFixture[str]) -> None:
    code = main([], {"LH_SUBJECTS": "x", "LH_TOKEN": "t", "LH_BIND": "0.0.0.0"})
    assert code == 2 and "거부" in capsys.readouterr().err


def test_settings_defaults_and_errors() -> None:
    s = Settings.from_env({"LH_SUBJECTS": "a", "LH_TOKEN": "t"})
    assert s.bind == "127.0.0.1" and s.port == 8790 and s.static is None and not s.vm_fake
    fake = Settings.from_env({"LH_SUBJECTS": "a", "LH_TOKEN": "t", "LH_VM_FAKE": "1", "LH_AI_FAKE": "f"})
    assert fake.vm_fake and fake.ai_fake == Path("f")
    for env in (
        {"LH_TOKEN": "t"},
        {"LH_SUBJECTS": "a"},
        {"LH_SUBJECTS": "a", "LH_TOKEN": "t", "LH_PORT": "x"},
        {"LH_SUBJECTS": "a", "LH_TOKEN": "t", "LH_PORT": "70000"},
    ):
        with pytest.raises(SettingsError):
            Settings.from_env(env)


def test_sv3_static_served_from_same_origin_without_cors(tmp_path: Path) -> None:
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "cycle.html").write_text("<html>app</html>", encoding="utf-8")
    (static / "assets" / "a.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")

    async def body() -> None:
        async with Harness(tmp_path, static=static) as h:
            r = await h.client.get("/")
            assert r.status == 200 and "app" in await r.text()
            assert "Access-Control-Allow-Origin" not in r.headers
            r = await h.client.get("/assets/a.js")
            assert r.status == 200 and "console.log" in await r.text()
            r = await h.client.get("/some/route")
            assert r.status == 404  # SV-18 모르는 경로는 v5 화면으로 넘기지 않는다
            r = await h.client.get("/..%2Fsecret.txt")
            assert "secret" not in await r.text()
            r = await h.client.get("/api/unknown", headers={"Authorization": f"Bearer {TOKEN}"})
            assert r.status == 404 and (await r.json())["error"] == "E_BAD_INPUT"

    run(body())


def test_sv7_first_messages_are_state_vm_recent_output(tmp_path: Path) -> None:
    async def body() -> None:
        async with Harness(tmp_path) as h:
            p1 = await h.ws()
            await p1.wait(lambda f: f["t"] == "state" and f["s"]["seq"] == 1)
            await h.vm_ready()
            await p1.send({"t": "in", "d": "echo hello\r"})
            await p1.wait(lambda f: f["t"] == "run")
            p2 = await h.ws()
            await wait_until(lambda: len(p2.frames) >= 3, what="first three frames")
            assert [f["t"] for f in p2.frames[:3]] == ["state", "vm", "out"]
            assert p2.frames[0]["s"]["seq"] == 1 and "rev" in p2.frames[0]
            assert p2.frames[1]["v"] == "ready"
            assert "echo hello" in p2.frames[2]["d"] and "\x1b]633" not in p2.frames[2]["d"]

    run(body())


def test_SV_1_any_of_several_tokens_is_accepted() -> None:
    from lh.server.auth import token_ok

    assert token_ok("phone", "phone,tablet")
    assert token_ok("tablet", "phone, tablet")
    assert not token_ok("laptop", "phone,tablet")
    assert not token_ok("", "phone,tablet")
    assert not token_ok("phone,tablet", "phone,tablet")
