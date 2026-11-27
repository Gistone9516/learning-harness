"""HTTP 엔드포인트 (server.md 3절). 모든 경로는 /api/ 아래이고 본문은 JSON이다."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from aiohttp import web

from lh.core.types import Action, Mode

from .context import CTX_KEY, ServerContext
from .errors import E_BAD_INPUT, E_INTERNAL, E_SUBJECT, ApiError
from .subject import SubjectRuntime

log = logging.getLogger("lh.server.api")

_ACTIONS = frozenset(a.value for a in Action)


@web.middleware
async def error_middleware(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """오류를 IF-23 모양 { error, detail }으로 바꾼다. 처리되지 않은 예외의 내용은 밖으로 내보내지 않는다."""
    try:
        return await handler(request)
    except ApiError as e:
        return web.json_response(e.body(), status=e.status)
    except web.HTTPException as e:
        if not request.path.startswith("/api/"):
            raise
        code = E_BAD_INPUT if e.status < 500 else E_INTERNAL
        return web.json_response({"error": code, "detail": e.reason}, status=e.status)
    except Exception:
        log.exception("처리되지 않은 예외: %s %s", request.method, request.path)
        return web.json_response(
            {"error": E_INTERNAL, "detail": "서버 내부 오류"}, status=ApiError(E_INTERNAL).status
        )


def lookup(ctx: ServerContext, subject_id: str) -> SubjectRuntime:
    sub = ctx.subjects.get(subject_id)
    if sub is None:
        raise ApiError(E_SUBJECT, f"없는 과목: {subject_id}")
    return sub


async def health(_request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


def parse_mode(value: Optional[str]) -> Mode:
    """IF-28 모드를 읽는다. 없으면 practice라서 옛 화면도 그대로 돈다. 모르는 값은 E_BAD_INPUT이다."""
    if value is None:
        return Mode.PRACTICE
    try:
        return Mode(value)
    except ValueError:
        raise ApiError(E_BAD_INPUT, "알 수 없는 mode") from None


async def subjects(request: web.Request) -> web.Response:
    """IF-27, IF-37 과목 목록. 화면 주소의 path와 디렉터리 지도를 함께 준다."""
    ctx = request.app[CTX_KEY]
    return web.json_response(
        [
            {
                "id": s.id,
                "label": s.label,
                "path": s.cfg.path,
                "dir_map": [{"path": n.path, "label": n.label} for n in s.cfg.dir_map],
            }
            for s in ctx.subjects.values()
        ]
    )


async def get_state(request: web.Request) -> web.Response:
    sub = lookup(request.app[CTX_KEY], request.match_info["id"])
    return web.json_response(sub.slot(parse_mode(request.query.get("mode"))).snapshot())


def parse_act_body(body: Any) -> tuple[int, str, Optional[str]]:
    """act 본문의 모양을 검사한다. 길이와 단계에 따른 검사는 턴 처리가 한다."""
    if not isinstance(body, dict):
        raise ApiError(E_BAD_INPUT, "본문이 객체가 아님")
    seq, action, text = body.get("seq"), body.get("action"), body.get("text")
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise ApiError(E_BAD_INPUT, "seq가 정수가 아님")
    if not isinstance(action, str) or action not in _ACTIONS:
        raise ApiError(E_BAD_INPUT, "알 수 없는 action")
    if text is not None and not isinstance(text, str):
        raise ApiError(E_BAD_INPUT, "text가 문자열이 아님")
    return seq, action, text


async def history(request: web.Request) -> web.Response:
    """SV-24 사용한 명령 기록 (IF-38). 과목 잠금을 쥐지 않고 상태를 바꾸지 않는다. mode가 없으면 두 모드를 합친다."""
    sub = lookup(request.app[CTX_KEY], request.match_info["id"])
    raw = request.query.get("mode")
    groups = sub.commands.history(parse_mode(raw) if raw is not None else None) if sub.commands else []
    return web.json_response({"groups": groups})


async def act(request: web.Request) -> web.Response:
    ctx = request.app[CTX_KEY]
    sub = lookup(ctx, request.match_info["id"])
    try:
        body = await request.json()
    except ValueError:
        raise ApiError(E_BAD_INPUT, "JSON 본문을 읽을 수 없음") from None
    seq, action, text = parse_act_body(body)
    mode = parse_mode(request.query.get("mode"))
    return web.json_response(await ctx.engine.act(sub, seq, action, text, mode))


async def term(request: web.Request) -> web.Response:
    """SV-17 용어 뜻. 사이클 상태를 바꾸지 않는다."""
    ctx = request.app[CTX_KEY]
    sub = lookup(ctx, request.match_info["id"])
    try:
        body = await request.json()
    except ValueError:
        raise ApiError(E_BAD_INPUT, "JSON 본문을 읽을 수 없음") from None
    if not isinstance(body, dict):
        raise ApiError(E_BAD_INPUT, "본문이 객체가 아님")
    t, c = body.get("term"), body.get("context")
    if not isinstance(t, str):
        raise ApiError(E_BAD_INPUT, "term이 문자열이 아님")
    if c is not None and not isinstance(c, str):
        raise ApiError(E_BAD_INPUT, "context가 문자열이 아님")
    return web.json_response(await ctx.engine.term(sub, t, c, parse_mode(request.query.get("mode"))))


# SV-18 사이클 화면의 진입 파일
CYCLE_PAGE = "cycle.html"


def static_handler(root: Path) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    """SV-3 빌드된 화면 파일을 같은 서버가 내려준다. 파일이 아닌 경로는 404다 (SV-18, 오타가 v5 화면으로 열리지 않게)."""
    base = root.resolve()

    async def handle(request: web.Request) -> web.StreamResponse:
        rel = request.match_info.get("tail", "")
        if rel == "api" or rel.startswith("api/"):
            raise web.HTTPNotFound()
        target = (base / rel).resolve() if rel else base
        if base not in target.parents or not target.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(target)

    return handle


def cycle_page_handler(root: Path, check_path: bool) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    """SV-18 cycle.html을 돌려준다. check_path가 참이면 주소의 {spath}가 등록된 과목의 path여야 한다."""
    page = root.resolve() / CYCLE_PAGE

    async def handle(request: web.Request) -> web.StreamResponse:
        if check_path:
            ctx = request.app[CTX_KEY]
            if not any(s.cfg.path == request.match_info["spath"] for s in ctx.subjects.values()):
                raise web.HTTPNotFound()
        if not page.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(page)

    return handle


def add_routes(app: web.Application, static: Optional[Path]) -> None:
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/subjects", subjects)
    app.router.add_get("/api/s/{id}/state", get_state)
    app.router.add_get("/api/s/{id}/history", history)
    app.router.add_post("/api/s/{id}/act", act)
    app.router.add_post("/api/s/{id}/term", term)
    if static is not None:
        # SV-18 정적 처리기보다 앞에 둔다. 과목 목록(/)과 과목 화면(/{path}/practice, /{path}/sandbox)이다.
        app.router.add_get("/", cycle_page_handler(static, check_path=False))
        for mode in Mode:
            app.router.add_get(
                f"/{{spath}}/{mode.value}", cycle_page_handler(static, check_path=True)
            )
        app.router.add_get("/{tail:.*}", static_handler(static))
