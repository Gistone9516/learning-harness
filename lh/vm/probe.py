"""단위 존재 확인(VM-8, VM-9)과 기준 자료 꺼내기(VM-10, VM-11).

학습자 PTY와 분리된 비대화 채널(probe_user)로만 실행한다. 명령 내용은 과목 config에 있고
여기서는 자리 채우기와 실행만 한다 (IF-1).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import posixpath
import re
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from lh.core.defaults import REFERENCE_MAX_CHARS, REFERENCE_SECTIONS, REFERENCE_TIMEOUT_S
from lh.core.types import VmState, normalize_unit

from .consts import (
    DEFAULT_EXISTS_PATH_CMD,
    DEFAULT_EXISTS_SCRIPT_CMD,
    DEFAULT_REFERENCE_CMDS,
    PATH_TOKEN_RE,
    TOKEN_RE,
)
from .ports import Transport, TransportError

# 줄 맨 앞부터 대문자로만 된 제목 줄
_HEADING = re.compile(r"^[A-Z][A-Z0-9 _/&-]+$")
_JOIN = "\n\n"


def valid_token(token: str) -> bool:
    """VM-9 토큰 형식."""
    return bool(TOKEN_RE.fullmatch(token))


def valid_path_token(token: str) -> bool:
    """path와 script 형식의 토큰. 경로 글자(/, ~)를 더 받고 맨 앞 '-'는 막는다 (VM-18)."""
    return bool(PATH_TOKEN_RE.fullmatch(token)) and not token.startswith("-")


def _is_path_form(form: str) -> bool:
    return form in ("path", "script")


def fill_template(template: str, token: str, sub: Optional[str]) -> Optional[str]:
    """{token}, {sub}, {basename} 자리를 채운다. {sub}가 필요한데 sub가 없으면 None (그 명령은 건너뛴다)."""
    if "{sub}" in template and sub is None:
        return None
    out = template.replace("{basename}", posixpath.basename(token.rstrip("/")) or token)
    out = out.replace("{token}", token)
    if sub is not None:
        out = out.replace("{sub}", sub)
    return out


def trim_sections(text: str, limit: int = REFERENCE_MAX_CHARS, keep: int = REFERENCE_SECTIONS) -> str:
    """제목 줄로 나눠 앞의 keep개 구획만 남기고 limit자 안으로 자른다 (VM-11).

    제목 줄이 없으면 앞 limit자다. 첫 제목 줄 앞의 글은 구획이 아니라 머리말이라 버린다.
    """
    lines = text.split("\n")
    heads = [i for i, ln in enumerate(lines) if _HEADING.match(ln)]
    if not heads:
        return text[:limit].rstrip()
    end = heads[keep] if len(heads) > keep else len(lines)
    body = "\n".join(lines[heads[0] : end])
    return body[:limit].rstrip()


class Prober:
    def __init__(
        self,
        transport: Transport,
        vm_cfg: Mapping[str, object],
        vm_state: Callable[[], VmState],
        refs_dir: Optional[Path] = None,
        *,
        timeout_s: float = REFERENCE_TIMEOUT_S,
        max_chars: int = REFERENCE_MAX_CHARS,
        cmd_timeout_s: float = REFERENCE_TIMEOUT_S,
    ) -> None:
        self._t = transport
        self._state = vm_state
        self._refs_dir = refs_dir
        self._timeout = timeout_s
        self._max = max_chars
        self._cmd_timeout = cmd_timeout_s
        self._user = str(vm_cfg.get("probe_user", ""))
        # 형식별 존재 확인 물음 (VM-18). cmd는 exists_cmd 그대로, 나머지는 config가 없으면 기본값이다.
        # sql은 물음이 없어 건너뛴다.
        self._exists_cmds: dict[str, str] = {
            "cmd": str(vm_cfg.get("exists_cmd", "")),
            "path": str(vm_cfg.get("exists_path_cmd", DEFAULT_EXISTS_PATH_CMD)),
            "script": str(vm_cfg.get("exists_script_cmd", DEFAULT_EXISTS_SCRIPT_CMD)),
        }
        self._ref_by_form = self._read_ref_cmds(vm_cfg.get("reference_cmds", []))

    @staticmethod
    def _read_ref_cmds(raw: object) -> dict[str, tuple[str, ...]]:
        """reference_cmds를 형식별 틀 묶음으로 만든다 (VM-19).

        목록이면 cmd 틀이다(옛 모양). 사전이면 형식 키마다 목록이다. 사전에 없는 형식은 기본값을 쓰고,
        cmd는 기본값이 없다. 사전에 빈 목록을 적으면 그 형식은 일부러 비운 것이다.
        """
        out: dict[str, tuple[str, ...]] = {f: tuple(c) for f, c in DEFAULT_REFERENCE_CMDS.items()}
        out["cmd"] = ()
        if isinstance(raw, list):
            out["cmd"] = tuple(str(c) for c in raw)
        elif isinstance(raw, Mapping):
            for form, cmds in raw.items():
                if isinstance(cmds, str):
                    cmds = [cmds]
                if isinstance(cmds, list):
                    out[str(form)] = tuple(str(c) for c in cmds)
        return out

    # ------------------------------------------------------------ VM-9, VM-18

    async def unit_exists(self, token: str) -> Optional[bool]:
        """cmd 형식의 존재 확인. exists("cmd", token)과 같다."""
        return await self.exists("cmd", token)

    async def exists(self, form: str, token: str) -> Optional[bool]:
        """형식별 존재 확인. 참이면 True, 형식 위반이면 False, 검사를 못 하면 None.

        sql은 물음이 없어 None이다(건너뜀). 모르는 형식도 None이다.
        """
        tmpl = self._exists_cmds.get(form, "")
        if not tmpl:
            return None
        ok = valid_path_token(token) if _is_path_form(form) else valid_token(token)
        if not ok:
            return False
        if self._state() is not VmState.READY:
            return None
        cmd = fill_template(tmpl, token, None)
        if cmd is None:
            return None
        try:
            code, _ = await self._t.run(cmd, user=self._user, timeout=self._cmd_timeout)
        except (TransportError, asyncio.TimeoutError, OSError):
            return None
        return code == 0

    # ------------------------------------------------------------ VM-10, VM-11

    async def reference(self, unit: str, form: str = "cmd") -> Optional[str]:
        """단위 하나의 기준 자료. 없으면 None. 시간 제한을 넘으면 None."""
        return await self.reference_for_uses([unit], form)

    async def reference_for_uses(self, units: Sequence[str], form: str = "cmd") -> Optional[str]:
        """단위마다 기준 자료를 얻어 이어 붙이고 합계 상한 안에서 같은 몫으로 자른다."""
        if self._state() is not VmState.READY:
            return None
        try:
            parts = await asyncio.wait_for(self._gather(units, form), self._timeout)
        except (asyncio.TimeoutError, TransportError, OSError):
            return None
        found = [p for p in parts if p]
        if not found:
            return None
        if len(found) == 1:
            return found[0][: self._max]
        share = (self._max - len(_JOIN) * (len(found) - 1)) // len(found)
        return _JOIN.join(p[:share].rstrip() for p in found)

    async def _gather(self, units: Sequence[str], form: str) -> list[Optional[str]]:
        out: list[Optional[str]] = []
        for u in units:
            out.append(await self._one(u, form))
        return out

    @staticmethod
    def _pick_token(words: list[str], form: str) -> str:
        """단위의 낱말에서 기준 자료를 물을 토큰을 고른다. script는 경로나 .py가 있는 낱말을 먼저 본다."""
        if not words or not words[0]:
            return ""
        if form == "script":
            for w in words:
                if "/" in w or w.endswith(".py"):
                    return w
        return words[0]

    async def _one(self, unit: str, form: str) -> Optional[str]:
        templates = self._ref_by_form.get(form, ())
        if not templates:
            return None
        key = normalize_unit(unit)
        cached = self._cache_read(key, form, templates)
        if cached is not None:
            return cached
        words = key.split(" ")
        token = self._pick_token(words, form)
        check = valid_path_token if _is_path_form(form) else valid_token
        if not check(token):
            return None
        sub = words[1] if len(words) > 1 and valid_token(words[1]) else None
        for template in templates:
            cmd = fill_template(template, token, sub)
            if cmd is None:
                continue
            try:
                _, out = await self._t.run(cmd, user=self._user, timeout=self._cmd_timeout)
            except (TransportError, asyncio.TimeoutError, OSError):
                continue
            if out.strip():
                text = trim_sections(out, self._max)
                if text:
                    self._cache_write(key, form, templates, text)
                    return text
        return None

    # ------------------------------------------------------------ 캐시 (_state/refs/)

    def _cache_path(self, key: str, form: str, templates: tuple[str, ...]) -> Optional[Path]:
        if self._refs_dir is None:
            return None
        # 명령 틀이 바뀌면 옛 결과를 쓰지 않도록 틀도 이름에 섞는다. cmd는 옛 이름을 그대로 쓴다
        parts: list = [key, templates] if form == "cmd" else [key, templates, form]
        blob = json.dumps(parts, ensure_ascii=False)
        return self._refs_dir / (hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12] + ".txt")

    def _cache_read(self, key: str, form: str, templates: tuple[str, ...]) -> Optional[str]:
        p = self._cache_path(key, form, templates)
        if p is None:
            return None
        try:
            return p.read_text(encoding="utf-8") or None
        except OSError:
            return None

    def _cache_write(self, key: str, form: str, templates: tuple[str, ...], text: str) -> None:
        p = self._cache_path(key, form, templates)
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            # 캐시는 덤이라 못 써도 흐름을 막지 않는다
            pass
