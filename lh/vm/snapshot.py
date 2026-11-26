"""vmrun 호출, 스냅숏 되돌리기, 전원 (VM-14, VM-15).

vmrun 호출은 주입받은 실행기를 거친다. 운영에서는 하위 프로세스, 테스트에서는 가짜다.
단계마다 VmState를 콜백으로 알리고, 실패하면 reset_failed와 실패 단계 이름을 알린다.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping, Optional, Sequence

from lh.core.types import VmState

from .consts import SSH_WAIT_INTERVAL_S, SSH_WAIT_MAX_S, VMRUN_TIMEOUT_S
from .lab import Lab, LabError
from .ports import VmrunRunner

# 단계 이름. reset_failed의 detail로 그대로 나간다.
STEP_REVERT = "revert"
STEP_START = "start"
STEP_SSH_WAIT = "ssh_wait"
STEP_LAB_SETUP = "lab_setup"
STEP_FINAL_SETUP = "final_setup"
STEP_BUSY = "busy"

StateCallback = Callable[[VmState, Optional[str]], None]


@dataclass(frozen=True)
class ResetResult:
    ok: bool
    # 실패한 단계 이름. 성공이면 빈 문자열이다.
    step: str = ""
    message: str = ""


class SubprocessVmrun:
    """운영용 vmrun 실행기. 시간이 넘으면 프로세스를 죽인다."""

    async def __call__(self, args: Sequence[str], timeout: float) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, "timeout"
        return proc.returncode if proc.returncode is not None else 1, out.decode("utf-8", "replace")


def _norm_path(p: str) -> str:
    return os.path.normcase(os.path.normpath(p.strip()))


class Snapshotter:
    def __init__(
        self,
        vm_cfg: Mapping[str, object],
        runner: VmrunRunner,
        lab: Lab,
        ssh_ready: Callable[[], Awaitable[bool]],
        on_state: StateCallback,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        exists: Callable[[str], bool] = os.path.exists,
        before_reset: Optional[Callable[[], Awaitable[None]]] = None,
        after_reset: Optional[Callable[[], Awaitable[None]]] = None,
        wait_interval_s: float = SSH_WAIT_INTERVAL_S,
        wait_max_s: float = SSH_WAIT_MAX_S,
        timeout_s: float = VMRUN_TIMEOUT_S,
    ) -> None:
        self._vmrun = str(vm_cfg.get("vmrun", ""))
        self._vmx = str(vm_cfg.get("vmx", ""))
        self._snapshot = str(vm_cfg.get("snapshot", ""))
        self._runner = runner
        self._lab = lab
        self._ssh_ready = ssh_ready
        self._notify = on_state
        self._sleep = sleep
        self._exists = exists
        self._before = before_reset
        self._after = after_reset
        self._interval = wait_interval_s
        self._wait_max = wait_max_s
        self._timeout = timeout_s
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ 있는지, 켜는 것 (VM-15)

    def available(self) -> bool:
        """vmrun과 vmx가 모두 있어야 쓸 수 있다."""
        return bool(
            self._vmrun and self._vmx and self._exists(self._vmrun) and self._exists(self._vmx)
        )

    def _cmd(self, *args: str) -> list[str]:
        return [self._vmrun, "-T", "ws", *args]

    async def is_running(self) -> bool:
        code, out = await self._runner(self._cmd("list"), self._timeout)
        if code != 0:
            return False
        want = _norm_path(self._vmx)
        return any(_norm_path(line) == want for line in out.splitlines()[1:])

    async def ensure_running(self) -> VmState:
        """서버 시작 때 부른다. 없으면 absent, 꺼져 있으면 켠다."""
        if not self.available():
            self._notify(VmState.ABSENT, None)
            return VmState.ABSENT
        if await self.is_running():
            return VmState.CONNECTING
        code, out = await self._runner(self._cmd("start", self._vmx, "nogui"), self._timeout)
        if code != 0:
            self._notify(VmState.RESET_FAILED, STEP_START)
            return VmState.RESET_FAILED
        return VmState.CONNECTING

    # ------------------------------------------------------------ VM-14

    async def reset(self, final: bool = False) -> ResetResult:
        """스냅숏으로 되돌리고 다시 켜서 lab을 준비한다. 단계 이름이 붙은 결과를 돌려준다."""
        if self._lock.locked():
            return ResetResult(False, STEP_BUSY, "reset already running")
        async with self._lock:
            if not self.available():
                self._notify(VmState.ABSENT, None)
                return ResetResult(False, STEP_REVERT, "vmrun or vmx not found")
            if self._before is not None:
                await self._before()
            result = await self._steps(final)
            if result.ok and self._after is not None:
                await self._after()
            return result

    async def _steps(self, final: bool) -> ResetResult:
        step = STEP_REVERT
        try:
            self._notify(VmState.RESETTING, STEP_REVERT)
            await self._vmrun_step(STEP_REVERT, "revertToSnapshot", self._vmx, self._snapshot)

            step = STEP_START
            self._notify(VmState.RESETTING, STEP_START)
            # 켜진 상태로 뜬 스냅숏은 되돌리면 켜진 채로 돌아온다. 그때 start를 부르면
            # "The file is already in use"로 실패하므로 꺼져 있을 때만 켠다 (실제 VM 시험, 2026-11-26).
            if not await self.is_running():
                await self._vmrun_step(STEP_START, "start", self._vmx, "nogui")

            step = STEP_SSH_WAIT
            self._notify(VmState.RESETTING, STEP_SSH_WAIT)
            await self._wait_ssh()

            step = STEP_LAB_SETUP
            self._notify(VmState.RESETTING, STEP_LAB_SETUP)
            await self._lab.setup()

            if final:
                step = STEP_FINAL_SETUP
                self._notify(VmState.RESETTING, STEP_FINAL_SETUP)
                await self._lab.final_setup()
        except (_StepError, LabError) as e:
            self._notify(VmState.RESET_FAILED, step)
            return ResetResult(False, step, str(e))
        return ResetResult(True)

    async def _vmrun_step(self, step: str, *args: str) -> None:
        try:
            code, out = await self._runner(self._cmd(*args), self._timeout)
        except OSError as e:
            raise _StepError(f"{step}: {e}") from e
        if code != 0:
            raise _StepError(f"{step}: exit {code} {out.strip()[-200:]}")

    async def _wait_ssh(self) -> None:
        """2초 간격으로 최대 90초 기다린다."""
        waited = 0.0
        while True:
            if await self._ssh_ready():
                return
            if waited >= self._wait_max:
                raise _StepError("ssh did not open in time")
            await self._sleep(self._interval)
            waited += self._interval


class _StepError(Exception):
    pass
