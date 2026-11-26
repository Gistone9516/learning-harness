"""vm 테스트 도우미. 과목 이름은 일부러 중립 문자열을 쓴다."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, TypeVar

from lh.core.defaults import load_config
from lh.core.types import RunsConfig, SubjectConfig

T = TypeVar("T")

VM_CFG: dict[str, Any] = {
    "vmrun": "/fake/vmrun",
    "vmx": "/fake/lab.vmx",
    "snapshot": "clean",
    "host": "10.0.0.2",
    "port": 22,
    "user": "learner",
    "probe_user": "probe",
    "lab": {"setup": "lab/setup.sh", "teardown": "lab/teardown.sh"},
    "exists_cmd": "check -- {token}",
    "reference_cmds": [
        "ref {token}-{sub}",
        "ref {token}",
        "{token} --help",
    ],
}


def make_cfg(**over: Any) -> SubjectConfig:
    raw: dict[str, Any] = {
        "areas": [{"id": "a1", "label": "Area One"}],
        "vm": dict(VM_CFG),
        "final_task": {"text": "situation", "setup": "lab/final-setup.sh", "check": "lab/final-check.sh"},
    }
    raw.update(over)
    return load_config(raw)


def make_runs(**over: int) -> RunsConfig:
    base = make_cfg().runs
    return RunsConfig(**{**base.__dict__, **over}) if over else base


def run(coro: Awaitable[T]) -> T:
    """pytest-asyncio 없이 비동기 시험을 돌린다."""
    return asyncio.run(_wrap(coro))


async def _wrap(coro: Awaitable[T]) -> T:
    return await coro


async def settle(n: int = 20) -> None:
    """대기 중인 작업이 진행되도록 이벤트 루프를 여러 번 넘긴다."""
    for _ in range(n):
        await asyncio.sleep(0)
