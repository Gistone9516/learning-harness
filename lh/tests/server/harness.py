"""server 테스트 도우미. 과목 이름은 일부러 중립 문자열을 쓴다.

pytest-aiohttp가 없어도 돌도록 aiohttp의 TestServer와 TestClient를 직접 연다.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence, TypeVar

from aiohttp import ClientWebSocketResponse
from aiohttp.test_utils import TestClient, TestServer

from lh.memory.embed import SharedEmbedder
from lh.server.app import AppDeps, build_app
from lh.server.fake import FakeVmTransport, ScriptedAi
from lh.server.settings import Settings
from lh.server.subject import SubjectRuntime
from lh.server.vmwire import fake_vm_factory

T = TypeVar("T")
TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

SCRIPTS: dict[str, list[str]] = {
    "unit": [
        '{"unit": "alpha one", "area": "a1"}',
        '{"unit": "beta two", "area": "a1"}',
        '{"unit": "gamma three", "area": "a2"}',
    ],
    "verdict": [
        '{"intent": "explain", "verdict": "partial", "good": "you saw the output", "look": "how about the second column", "terms": []}',
        '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}',
        '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}',
        '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}',
        '{"intent": "explain", "verdict": "correct", "good": "well seen", "look": null, "terms": []}',
    ],
    "goal": ['{"goal": "do both things together", "uses": ["alpha one", "beta two"]}'],
    "why": ['{"question": "why did that work"}'],
    "arrive": [
        '{"summary": "it lists things", "sections": [{"title": "what", "body": "line one\\nline two"}], "terms": []}'
    ],
    "hint": ['{"hint": "think about alpha again", "terms": []}', '{"hint": "second hint", "terms": []}'],
    "reveal": ['{"answer": "the answer"}'],
    "card": ['{"gist": "learner grasps it", "missing": "one detail"}'],
}


def run(coro: Awaitable[T]) -> T:
    return asyncio.run(_wrap(coro))


async def _wrap(coro: Awaitable[T]) -> T:
    return await coro


async def wait_until(pred: Callable[[], Any], timeout: float = 5.0, what: str = "condition") -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def subject_config(name: str, index: int = 1, **over: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "label": f"Label {name}",
        "areas": [{"id": "a1", "label": "Area One"}, {"id": "a2", "label": "Area Two"}],
        "persona": "tutor",
        "units_per_combo": 2,
        "combos_per_area": 1,
        "prompts": {"fallback": "fallback text"},
        "unit_rule": {
            "pattern": "^[a-z][a-z0-9._-]*( [^\\n]*)?$",
            "deny_tokens": ["rm"],
            "exists_check": True,
        },
        "final_task": {"text": "final situation", "check": "lab/final-check.sh"},
        "vm": {
            "vmrun": "/fake/vmrun",
            "vmx": f"/fake/{name}.vmx",
            "snapshot": "clean",
            "host": f"10.0.0.{index}",
            "port": 22,
            "user": "learner",
            "probe_user": "probe",
            "exists_cmd": "command -v -- {token}",
            "reference_cmds": ["ref {token}"],
        },
    }
    cfg.update(over)
    return cfg


def make_subject(root: Path, name: str, index: int = 1, **over: Any) -> Path:
    folder = root / name
    (folder / "config").mkdir(parents=True)
    (folder / "lab").mkdir()
    (folder / "lab" / "final-check.sh").write_text("true\n", encoding="utf-8")
    (folder / "config" / "subject.json").write_text(
        json.dumps(subject_config(name, index, **over), ensure_ascii=False), encoding="utf-8"
    )
    return folder


def _no_model() -> Any:
    raise RuntimeError("no model in tests")


class Probe:
    """WebSocket 한 개의 받은 프레임을 모으는 도우미."""

    def __init__(self, ws: ClientWebSocketResponse) -> None:
        self.ws = ws
        self.frames: list[dict[str, Any]] = []
        self.closed = asyncio.Event()
        self.close_code: Optional[int] = None
        self._task = asyncio.ensure_future(self._read())

    async def _read(self) -> None:
        try:
            async for msg in self.ws:
                if msg.type.name == "TEXT":
                    self.frames.append(json.loads(msg.data))
        finally:
            self.close_code = self.ws.close_code
            self.closed.set()

    async def wait(self, pred: Callable[[dict[str, Any]], bool], start: int = 0, timeout: float = 5.0) -> dict[str, Any]:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for f in self.frames[start:]:
                if pred(f):
                    return f
            await asyncio.sleep(0.01)
        raise AssertionError(f"frame not seen; got {[f['t'] for f in self.frames]}")

    def states(self) -> list[dict[str, Any]]:
        return [f for f in self.frames if f["t"] == "state"]

    async def send(self, obj: Mapping[str, Any]) -> None:
        await self.ws.send_str(json.dumps(obj))

    async def close(self) -> None:
        await self.ws.close()
        await self._task


class Harness:
    """서버 한 대와 클라이언트를 열고 닫는다. 가짜 AI와 가짜 VM을 쓴다."""

    def __init__(
        self,
        root: Path,
        scripts: Optional[Mapping[str, Sequence[str]]] = None,
        subjects: Optional[Sequence[str]] = ("subj",),
        folders: Optional[Sequence[Path]] = None,
        ai: Optional[ScriptedAi] = None,
        ws_auth_timeout_s: float = 0.4,
        static: Optional[Path] = None,
        cache: tuple[int, int] = (0, 0),
        clock: Optional[Callable[[], str]] = None,
        deps_over: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self._clock = clock
        self._deps_over = dict(deps_over or {})
        self.root = root
        self.ai = ai or ScriptedAi(SCRIPTS if scripts is None else scripts, cache=cache)
        self.folders = list(folders) if folders is not None else [
            make_subject(root, n, i + 1) for i, n in enumerate(subjects or ())
        ]
        self.transports: dict[str, FakeVmTransport] = {}
        self.runners: dict[str, Any] = {}
        self._ws_auth_timeout_s = ws_auth_timeout_s
        self._static = static
        self.client: Optional[TestClient] = None
        self.server: Optional[TestServer] = None
        self._probes: list[Probe] = []

    def _record(self, name: str, transport: FakeVmTransport, runner: Any) -> None:
        self.transports[name] = transport
        self.runners[name] = runner

    async def __aenter__(self) -> "Harness":
        from dataclasses import replace

        settings = replace(
            Settings(
                subjects=tuple(self.folders),
                token=TOKEN,
                static=self._static,
                log_dir=self.root / "logs",
            ),
            ws_auth_timeout_s=self._ws_auth_timeout_s,
        )
        deps = AppDeps(
            ai=self.ai,
            vm_factory=fake_vm_factory(on_transport=self._record),
            embedder=SharedEmbedder(factory=_no_model),
            retry_delay_s=0.01,
            **({"clock": self._clock} if self._clock else {}),
        )
        for k, v in self._deps_over.items():
            setattr(deps, k, v)
        self.app = build_app(settings, deps)
        self.server = TestServer(self.app)
        self.client = TestClient(self.server)
        await self.client.start_server()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        for p in self._probes:
            if not p.ws.closed:
                await p.ws.close()
        assert self.client is not None
        await self.client.close()

    # ---------------------------------------------------------------- 조회

    def sub(self, name: str = "subj") -> SubjectRuntime:
        from lh.server.context import CTX_KEY

        return self.app[CTX_KEY].subjects[name]

    async def drain_jobs(self, timeout: float = 5.0) -> None:
        from lh.server.context import CTX_KEY

        jobs = self.app[CTX_KEY].jobs
        await wait_until(jobs.idle, timeout, "background jobs idle")

    async def vm_ready(self, name: str = "subj") -> None:
        await wait_until(lambda: self.sub(name).vm_ready, 5.0, "vm ready")

    # ---------------------------------------------------------------- 요청

    async def get(self, path: str, token: Optional[str] = TOKEN) -> tuple[int, Any]:
        assert self.client is not None
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        r = await self.client.get(path, headers=headers)
        try:
            body = await r.json()
        except Exception:
            body = await r.text()
        return r.status, body

    async def act(
        self,
        seq: int,
        action: str,
        text: Optional[str] = None,
        name: str = "subj",
        raw: Optional[Any] = None,
        mode: Optional[str] = None,
    ) -> tuple[int, Any]:
        assert self.client is not None
        body = raw if raw is not None else {"seq": seq, "action": action, **({} if text is None else {"text": text})}
        query = f"?mode={mode}" if mode is not None else ""
        r = await self.client.post(f"/api/s/{name}/act{query}", json=body, headers=AUTH)
        return r.status, await r.json()

    async def term(self, term: Any, context: Any = None, name: str = "subj") -> tuple[int, Any]:
        assert self.client is not None
        body: dict[str, Any] = {"term": term}
        if context is not None:
            body["context"] = context
        r = await self.client.post(f"/api/s/{name}/term", json=body, headers=AUTH)
        return r.status, await r.json()

    async def ws(
        self, name: str = "subj", auth: bool = True, token: str = TOKEN, mode: Optional[str] = None
    ) -> Probe:
        assert self.client is not None
        ws = await self.client.ws_connect(f"/api/s/{name}/ws")
        probe = Probe(ws)
        self._probes.append(probe)
        if auth:
            await probe.send({"t": "auth", "token": token, **({} if mode is None else {"mode": mode})})
        return probe
