"""과목마다 vm 묶음을 만드는 공장 (SV-4a, SV-8, SV-10, LH_VM_FAKE).

운영은 asyncssh와 vmrun 하위 프로세스를 쓰고, 가짜 모드는 녹화된 출력을 내는 가짜 전송을 쓴다.
설정에 vm 항목이 비어 있는 과목은 VM이 없다(VmState absent).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Callable, Mapping, Optional

from dotenv import dotenv_values

from lh.core.types import SubjectConfig
from lh.vm.factory import Vm, build_vm
from lh.vm.fake import FakeVmrun
from lh.vm.snapshot import SubprocessVmrun
from lh.vm.ssh import AsyncSshTransport, target_from_config

from .fake import FakeVmTransport

VmFactory = Callable[[SubjectConfig, Path], Optional[Vm]]

# 가짜 모드의 재연결과 SSH 대기 간격(초). 실제 VM의 간격을 그대로 기다릴 이유가 없다.
FAKE_SLEEP_S = 0.02


async def _fake_sleep(_seconds: float) -> None:
    await asyncio.sleep(FAKE_SLEEP_S)


def subject_env(folder: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """VM 접속 비밀값을 읽는다 (IF-25). 과목 .env가 환경 변수보다 앞선다."""
    env = dict(environ)
    for k, v in dotenv_values(Path(folder) / ".env").items():
        if v is not None:
            env[k] = v
    return env


def real_vm_factory(environ: Optional[Mapping[str, str]] = None) -> VmFactory:
    def make(cfg: SubjectConfig, folder: Path) -> Optional[Vm]:
        if not cfg.vm:
            return None
        env = subject_env(folder, environ if environ is not None else os.environ)
        transport = AsyncSshTransport(target_from_config(cfg.vm, env))
        return build_vm(cfg, folder, transport, SubprocessVmrun())

    return make


def fake_vm_factory(
    outputs: Optional[Mapping[str, str]] = None,
    on_transport: Optional[Callable[[str, FakeVmTransport, FakeVmrun], None]] = None,
) -> VmFactory:
    """vmx 경로와 vmrun이 없어도 있는 것처럼 굴고, 입력한 명령에 녹화된 출력을 돌려주는 가짜 VM."""

    def make(cfg: SubjectConfig, folder: Path) -> Optional[Vm]:
        if not cfg.vm:
            return None
        transport = FakeVmTransport(outputs)
        runner = FakeVmrun()
        if on_transport is not None:
            on_transport(Path(folder).name, transport, runner)
        return build_vm(cfg, folder, transport, runner, sleep=_fake_sleep, exists=lambda _p: True)

    return make
