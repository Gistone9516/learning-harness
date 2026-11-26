"""claude -p 호출 (SV-12, SV-13, SV-14). bot/ai.py의 호출부를 옮겼다.

바뀐 점은 세 가지다. 세션 재개를 쓰지 않고, 출력은 json 한 덩어리로 받아 result와 usage만 읽고,
타임아웃이 나면 프로세스를 죽이고 실패로 돌려준다. 맥락은 프롬프트가 다 담는다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Optional, Protocol, Sequence

from .consts import AI_SETTING_SOURCES, AI_TEXT_ONLY_SYSTEM

log = logging.getLogger("lh.server.ai")

ENV_SETTING_SOURCES = "LH_AI_SETTING_SOURCES"


@dataclass(frozen=True)
class AiReply:
    """AI 호출 한 번의 결과. 실패해도 예외를 던지지 않고 ok가 거짓인 값으로 돌려준다."""

    ok: bool
    text: str = ""
    error: str = ""
    cache_read: int = 0
    cache_write: int = 0


class AiBackend(Protocol):
    """턴 처리와 배경 작업이 쓰는 AI 호출 포트. 운영은 ClaudeCli, 시험은 ScriptedAi다."""

    async def call(
        self, role: str, prompt: str, *, model: str, effort: str, timeout_s: float
    ) -> AiReply: ...


def build_args(model: str, effort: str, sources: Optional[str] = None) -> list[str]:
    """claude 명령의 인자 목록(실행 파일 이름 제외). --resume은 쓰지 않는다 (SV-12)."""
    args = [
        "-p",
        "--output-format",
        "json",
        "--tools",
        "",
        "--system-prompt",
        AI_TEXT_ONLY_SYSTEM,
    ]
    src = sources if sources is not None else os.environ.get(ENV_SETTING_SOURCES, AI_SETTING_SOURCES)
    src = src.strip()
    if src and src.lower() != "all":
        args += ["--setting-sources", src]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    return args


def _int(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def parse_cli_output(stdout: str) -> AiReply:
    """--output-format json의 출력에서 result 본문과 usage의 캐시 값을 읽는다 (SV-14).

    한 덩어리 객체가 정상이다. 배열이나 줄별 객체로 오는 판도 마지막 result를 찾아 읽는다.
    """
    objs: list[Any] = []
    text = stdout.strip()
    try:
        parsed = json.loads(text)
        objs = parsed if isinstance(parsed, list) else [parsed]
    except ValueError:
        for line in text.splitlines():
            try:
                objs.append(json.loads(line))
            except ValueError:
                continue
    result = next(
        (o for o in reversed(objs) if isinstance(o, dict) and o.get("type", "result") == "result"),
        None,
    )
    if result is None:
        return AiReply(False, error="no result object in output")
    body = result.get("result", "")
    if isinstance(body, dict):
        body = body.get("content", "")
    if result.get("is_error") or not isinstance(body, str) or not body:
        reason = body if isinstance(body, str) and body else str(result.get("subtype", "empty result"))
        return AiReply(False, error=reason[:300])
    usage = result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    return AiReply(
        True,
        text=body,
        cache_read=_int(usage.get("cache_read_input_tokens")),
        cache_write=_int(usage.get("cache_creation_input_tokens")),
    )


def _kill_tree(proc: "asyncio.subprocess.Process") -> None:
    """윈도에서 .cmd를 거치면 자식이 따로 남으므로 프로세스 트리째 죽인다."""
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass


class ClaudeCli:
    """claude 명령을 하위 프로세스로 부른다. 프롬프트는 표준 입력으로 넘긴다."""

    def __init__(self, exe: Sequence[str] = ("claude",)) -> None:
        self._exe = list(exe)

    async def _spawn(self, args: list[str]) -> "asyncio.subprocess.Process":
        resolved = shutil.which(self._exe[0]) or self._exe[0]
        cmd = [resolved, *self._exe[1:], *args]
        kw: dict[str, Any] = {
            "stdin": asyncio.subprocess.PIPE,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "limit": 1024 * 1024,
        }
        if resolved.lower().endswith((".cmd", ".bat")):
            return await asyncio.create_subprocess_shell(subprocess.list2cmdline(cmd), **kw)
        return await asyncio.create_subprocess_exec(*cmd, **kw)

    async def call(
        self, role: str, prompt: str, *, model: str, effort: str, timeout_s: float
    ) -> AiReply:
        try:
            proc = await self._spawn(build_args(model, effort))
        except OSError as e:
            return AiReply(False, error=f"process creation failed: {e}")
        try:
            out, err = await asyncio.wait_for(
                proc.communicate(prompt.encode("utf-8")), timeout=timeout_s
            )
        except asyncio.TimeoutError:
            _kill_tree(proc)
            await proc.wait()
            return AiReply(False, error=f"timeout after {timeout_s}s")
        except BaseException:
            _kill_tree(proc)
            raise
        if proc.returncode != 0:
            reply = parse_cli_output(out.decode("utf-8", errors="replace"))
            reason = err.decode("utf-8", errors="replace").strip() or reply.error
            return AiReply(False, error=f"exit {proc.returncode}: {reason[:300]}")
        return parse_cli_output(out.decode("utf-8", errors="replace"))
