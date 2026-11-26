"""과목 config의 스크립트를 VM에서 실행만 한다 (VM-12, VM-13).

가상 네트워크의 구성은 과목 폴더의 스크립트가 만든다. 이 파일에는 토폴로지가 없다 (IF-1).
스크립트 본문은 호스트의 과목 폴더에서 읽어 root 권한 비대화 채널의 표준 입력으로 넘긴다.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Mapping, Optional

from lh.core.types import CheckResult

from .consts import CHECK_REASON_CHARS, SCRIPT_TIMEOUT_S
from .ports import Transport, TransportError

# root 권한으로 표준 입력의 스크립트를 실행한다. probe 계정은 이 일에 필요한 sudo만 갖는다.
# 검사 스크립트가 실패 이유를 stderr로 써도 reason에 담기도록 합친다 (VM-13).
_RUN_AS_ROOT = "sudo -n bash -s 2>&1"


class LabError(Exception):
    """스크립트를 실행하지 못했거나 실패했을 때 던진다."""


def last_line(output: str, limit: int = CHECK_REASON_CHARS) -> str:
    """출력의 마지막 비어 있지 않은 줄을 limit자 안으로 돌려준다."""
    for line in reversed(output.splitlines()):
        if line.strip():
            return line.strip()[:limit]
    return ""


class Lab:
    def __init__(
        self,
        transport: Transport,
        subject_dir: Path,
        vm_cfg: Mapping[str, object],
        final_task: Mapping[str, object],
        *,
        timeout_s: float = SCRIPT_TIMEOUT_S,
    ) -> None:
        self._t = transport
        self._dir = Path(subject_dir)
        self._user = str(vm_cfg.get("probe_user", ""))
        lab = vm_cfg.get("lab", {})
        self._lab: Mapping[str, object] = lab if isinstance(lab, Mapping) else {}
        self._final = final_task
        self._timeout = timeout_s

    # ------------------------------------------------------------ 스크립트 실행

    def _read_script(self, rel: str) -> str:
        base = self._dir.resolve()
        path = (base / rel).resolve()
        if base != path and base not in path.parents:
            raise LabError(f"script path escapes subject folder: {rel}")
        try:
            return path.read_text(encoding="utf-8")
        except OSError as e:
            raise LabError(f"cannot read script {rel}: {e}") from e

    async def _exec(self, rel: str) -> tuple[int, str]:
        script = self._read_script(rel)
        try:
            return await self._t.run(
                _RUN_AS_ROOT, user=self._user, timeout=self._timeout, stdin=script
            )
        except (TransportError, asyncio.TimeoutError, OSError) as e:
            raise LabError(f"cannot run script {rel}: {e}") from e

    async def _run_required(self, rel: Optional[str]) -> None:
        """설정에 없으면 건너뛰고, 있으면 종료 코드 0이어야 한다."""
        if not rel:
            return
        code, out = await self._exec(rel)
        if code != 0:
            raise LabError(last_line(out) or f"script failed with exit {code}: {rel}")

    def _lab_path(self, key: str) -> Optional[str]:
        v = self._lab.get(key)
        return v if isinstance(v, str) and v else None

    def _final_path(self, key: str) -> Optional[str]:
        v = self._final.get(key)
        return v if isinstance(v, str) and v else None

    async def setup(self) -> None:
        """lab.setup 실행 (VM-14). 실패하면 LabError."""
        await self._run_required(self._lab_path("setup"))

    async def teardown(self) -> None:
        await self._run_required(self._lab_path("teardown"))

    async def final_setup(self) -> None:
        """final_task.setup 실행 (VM-13). 실패하면 LabError."""
        await self._run_required(self._final_path("setup"))

    # ------------------------------------------------------------ 최종 검사

    async def check(self) -> CheckResult:
        """final_task.check를 실행한다. 종료 코드 0이면 통과 (VM-13).

        실패 이유는 출력의 마지막 비어 있지 않은 줄이다. AI는 쓰지 않는다.
        """
        rel = self._final_path("check")
        if rel is None:
            return CheckResult(ok=False, reason="최종 과제 검사가 설정되어 있지 않음")
        try:
            code, out = await self._exec(rel)
        except LabError:
            return CheckResult(ok=False, reason="검사를 실행하지 못함")
        if code == 0:
            return CheckResult(ok=True, reason="")
        return CheckResult(ok=False, reason=last_line(out) or "검사에 통과하지 못함")
