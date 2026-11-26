"""WebSocket 채널 /api/s/{id}/ws (server.md 4절, SV-1, SV-7, SV-8)."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from aiohttp import WSMsgType, web

from lh.core.types import Phase

from .api import lookup
from .auth import TOKEN_KEY, token_ok
from .consts import WS_MAX_COLS, WS_MAX_INPUT_CHARS, WS_MAX_ROWS
from .context import CTX_KEY
from .subject import Client, SubjectRuntime

log = logging.getLogger("lh.server.ws")


def _parse(data: str) -> Optional[dict[str, Any]]:
    try:
        obj = json.loads(data)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


async def _authenticate(ws: web.WebSocketResponse, token: str, timeout_s: float) -> bool:
    """SV-1 연결 직후 첫 메시지가 { t: auth, token }이어야 한다. 시간 안에 안 오거나 틀리면 거부한다."""
    try:
        msg = await asyncio.wait_for(ws.receive(), timeout_s)
    except asyncio.TimeoutError:
        return False
    if msg.type is not WSMsgType.TEXT:
        return False
    obj = _parse(msg.data)
    return obj is not None and obj.get("t") == "auth" and token_ok(obj.get("token"), token)


def _first_frames(sub: SubjectRuntime, client: Client) -> None:
    """SV-7 state, vm, 최근 터미널 출력 순서로 쌓는다. 쌓는 도중 다른 프레임이 끼지 않는다(동기 호출)."""
    snap = sub.snapshot()
    client.send({"t": "state", "s": snap["state"], "rev": snap["rev"]})
    vm: dict[str, Any] = {"t": "vm", "v": sub.vm_state.value}
    if sub.vm is not None and sub.vm.connection.detail is not None:
        vm["detail"] = sub.vm.connection.detail
    client.send(vm)
    client.send({"t": "out", "d": sub.vm.connection.recent_output() if sub.vm is not None else ""})


async def _on_message(sub: SubjectRuntime, obj: dict[str, Any]) -> None:
    if sub.vm is None:
        return
    kind = obj.get("t")
    if kind == "in":
        d = obj.get("d")
        if isinstance(d, str) and len(d) <= WS_MAX_INPUT_CHARS:
            await sub.vm.connection.send_input(d)
    elif kind == "resize":
        cols, rows = obj.get("cols"), obj.get("rows")
        ok = all(isinstance(v, int) and not isinstance(v, bool) for v in (cols, rows))
        if ok and 1 <= cols <= WS_MAX_COLS and 1 <= rows <= WS_MAX_ROWS:
            await sub.vm.connection.resize(cols, rows)


async def ws_handler(request: web.Request) -> web.StreamResponse:
    ctx = request.app[CTX_KEY]
    ws = web.WebSocketResponse(heartbeat=30.0)
    await ws.prepare(request)
    if not await _authenticate(ws, request.app[TOKEN_KEY], ctx.settings.ws_auth_timeout_s):
        await ws.close(code=1008, message=b"auth")
        return ws
    # 인증한 뒤에 과목을 찾는다. 먼저 찾으면 토큰 없이도 과목 id가 있는지 알아낼 수 있다 (SV-1).
    try:
        sub = lookup(ctx, request.match_info["id"])
    except Exception:
        await ws.close(code=4404, message=b"subject")
        return ws
    client = Client(ws)
    sub.clients.add(client)
    client.start()
    _first_frames(sub, client)
    if sub.state.phase is Phase.IDLE:
        sub.spawn(ctx.engine.start_idle(sub))
    try:
        async for msg in ws:
            if msg.type is WSMsgType.TEXT:
                obj = _parse(msg.data)
                if obj is not None:
                    try:
                        await _on_message(sub, obj)
                    except Exception:
                        log.warning("WebSocket 메시지 처리 실패", exc_info=True)
            elif msg.type is WSMsgType.ERROR:
                break
    finally:
        sub.clients.discard(client)
        await client.stop()
    return ws


async def close_all(app: web.Application) -> None:
    """서버가 멈출 때 붙어 있는 화면을 먼저 닫는다."""
    for sub in app[CTX_KEY].subjects.values():
        for client in list(sub.clients):
            await client.ws.close(code=1001, message=b"shutdown")
