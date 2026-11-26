"""토큰 검사 (SV-1, SV-3). 토큰 비교는 상수 시간 비교를 쓴다.

화면은 같은 서버가 내려주므로 CORS는 열지 않는다 (SV-3).
"""
from __future__ import annotations

import hmac
import re
from typing import Awaitable, Callable, Optional

from aiohttp import web

from .errors import E_AUTH, ApiError

_WS_PATH = re.compile(r"^/api/s/[^/]+/ws$")
# 토큰 없이 열려 있는 경로. WebSocket은 연결 뒤 첫 메시지로 따로 인증한다.
_OPEN_PATHS = ("/api/health",)

TOKEN_KEY: "web.AppKey[str]" = web.AppKey("lh_token", str)


def token_ok(supplied: Optional[str], expected: str) -> bool:
    """상수 시간 비교. 길이가 달라도 같은 방식으로 비교해 시간으로 길이를 알아내지 못하게 한다.

    expected는 쉼표로 나열한 여러 토큰일 수 있다(기기마다 하나, SV-1). 모든 토큰과 비교해
    어느 토큰에서 맞았는지가 걸린 시간으로 드러나지 않게 한다.
    """
    if not isinstance(supplied, str) or not expected:
        return False
    got = supplied.encode("utf-8")
    ok = False
    for tok in (t.strip() for t in expected.split(",")):
        if tok and hmac.compare_digest(got, tok.encode("utf-8")):
            ok = True
    return ok


def bearer_token(header: str) -> Optional[str]:
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


@web.middleware
async def auth_middleware(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    path = request.path
    if not path.startswith("/api/") or path in _OPEN_PATHS or _WS_PATH.match(path):
        return await handler(request)
    if not token_ok(bearer_token(request.headers.get("Authorization", "")), request.app[TOKEN_KEY]):
        raise ApiError(E_AUTH, "토큰이 없거나 틀림")
    return await handler(request)
