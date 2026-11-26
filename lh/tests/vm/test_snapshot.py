"""snapshot, lab 테스트 (VM-12..VM-15). vmrun과 VM은 가짜다."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import pytest

from lh.core.types import VmState
from lh.vm.fake import FakeTransport, FakeVmrun
from lh.vm.lab import Lab, last_line
from lh.vm.snapshot import Snapshotter

from .helpers import VM_CFG, make_cfg, run


class Env:
    def __init__(self, tmp: Path, handler=None, ssh_after: int = 0, with_scripts: bool = True) -> None:
        self.dir = tmp
        if with_scripts:
            (tmp / "lab").mkdir()
            for n in ("setup", "teardown", "final-setup", "final-check"):
                (tmp / "lab" / f"{n}.sh").write_text(f"echo {n}\n", encoding="utf-8")
        self.transport = FakeTransport(handler)
        self.vmrun = FakeVmrun()
        self.events: list[tuple[VmState, Optional[str]]] = []
        self.sleeps: list[float] = []
        self.hooks: list[str] = []
        self.ssh_calls = 0
        self.ssh_after = ssh_after
        cfg = make_cfg()
        self.lab = Lab(self.transport, tmp, cfg.vm, cfg.final_task)

        async def ssh_ready() -> bool:
            self.ssh_calls += 1
            return self.ssh_calls > self.ssh_after

        async def sleep(s: float) -> None:
            self.sleeps.append(s)
            await asyncio.sleep(0)

        async def before() -> None:
            self.hooks.append("before")

        async def after() -> None:
            self.hooks.append("after")

        self.snap = Snapshotter(
            VM_CFG,
            self.vmrun,
            self.lab,
            ssh_ready,
            lambda s, d: self.events.append((s, d)),
            sleep=sleep,
            exists=lambda p: True,
            before_reset=before,
            after_reset=after,
        )


def test_VM_14_step_sequence_and_commands(tmp_path: Path):
    e = Env(tmp_path)
    res = run(e.snap.reset())
    assert res.ok
    assert e.vmrun.calls == [
        ["/fake/vmrun", "-T", "ws", "revertToSnapshot", "/fake/lab.vmx", "clean"],
        ["/fake/vmrun", "-T", "ws", "list"],
        ["/fake/vmrun", "-T", "ws", "start", "/fake/lab.vmx", "nogui"],
    ]
    assert [d for s, d in e.events if s is VmState.RESETTING] == ["revert", "start", "ssh_wait", "lab_setup"]
    assert not any(s is VmState.RESET_FAILED for s, _ in e.events)
    # lab.setup 스크립트 본문이 root 권한 비대화 채널로 넘어갔다
    cmd, user, stdin = e.transport.calls[-1]
    assert (cmd, user, stdin) == ("sudo -n bash -s 2>&1", "probe", "echo setup\n")
    assert e.hooks == ["before", "after"]


def test_VM_14_final_runs_final_setup_after_lab_setup(tmp_path: Path):
    e = Env(tmp_path)
    assert run(e.snap.reset(final=True)).ok
    assert [c[2] for c in e.transport.calls] == ["echo setup\n", "echo final-setup\n"]
    assert [d for s, d in e.events if s is VmState.RESETTING][-1] == "final_setup"


def test_VM_14_non_final_does_not_run_final_setup(tmp_path: Path):
    e = Env(tmp_path)
    run(e.snap.reset(final=False))
    assert [c[2] for c in e.transport.calls] == ["echo setup\n"]


def test_VM_14_waits_for_ssh_every_two_seconds(tmp_path: Path):
    e = Env(tmp_path, ssh_after=3)
    assert run(e.snap.reset()).ok
    assert e.sleeps == [2.0, 2.0, 2.0]


def test_VM_14_ssh_wait_gives_up_after_90_seconds(tmp_path: Path):
    e = Env(tmp_path, ssh_after=10**6)
    res = run(e.snap.reset())
    assert (res.ok, res.step) == (False, "ssh_wait")
    assert sum(e.sleeps) == 90.0 and set(e.sleeps) == {2.0}
    assert e.events[-1] == (VmState.RESET_FAILED, "ssh_wait")
    assert e.hooks == ["before"]  # 실패하면 재연결을 풀지 않는다
    assert all(len(c) == 6 for c in e.vmrun.calls if c[3] != "list")


@pytest.mark.parametrize(
    "verb,step",
    [("revertToSnapshot", "revert"), ("start", "start")],
)
def test_VM_14_vmrun_failure_names_the_step_and_stops(tmp_path: Path, verb: str, step: str):
    e = Env(tmp_path)
    e.vmrun.results[verb] = (1, "boom")
    res = run(e.snap.reset())
    assert (res.ok, res.step) == (False, step)
    assert "boom" in res.message
    assert e.events[-1] == (VmState.RESET_FAILED, step)
    assert len(e.vmrun.calls) == (1 if step == "revert" else 3)
    assert e.transport.calls == []


def test_VM_14_lab_setup_failure_names_the_step(tmp_path: Path):
    e = Env(tmp_path, handler=lambda c, u, s: (3, "net broke\n"))
    res = run(e.snap.reset(final=True))
    assert (res.ok, res.step) == (False, "lab_setup")
    assert "net broke" in res.message
    assert e.events[-1] == (VmState.RESET_FAILED, "lab_setup")


def test_VM_14_final_setup_failure_names_the_step(tmp_path: Path):
    e = Env(tmp_path, handler=lambda c, u, s: (1, "no") if s == "echo final-setup\n" else (0, ""))
    res = run(e.snap.reset(final=True))
    assert (res.ok, res.step) == (False, "final_setup")
    assert e.events[-1] == (VmState.RESET_FAILED, "final_setup")


def test_VM_14_missing_script_file_fails_lab_setup(tmp_path: Path):
    e = Env(tmp_path, with_scripts=False)
    res = run(e.snap.reset())
    assert (res.ok, res.step) == (False, "lab_setup")


def test_VM_14_second_reset_while_running_is_refused(tmp_path: Path):
    e = Env(tmp_path, ssh_after=1)

    async def go():
        t = asyncio.ensure_future(e.snap.reset())
        await asyncio.sleep(0)
        busy = await e.snap.reset()
        return busy, await t

    busy, first = run(go())
    assert (busy.ok, busy.step) == (False, "busy") and first.ok
    assert [c[3] for c in e.vmrun.calls] == ["revertToSnapshot", "list", "start"]


def test_VM_15_missing_vmrun_or_vmx_is_absent(tmp_path: Path):
    e = Env(tmp_path)
    e.snap._exists = lambda p: p != "/fake/lab.vmx"
    assert run(e.snap.ensure_running()) is VmState.ABSENT
    assert e.events[-1] == (VmState.ABSENT, None)
    assert e.vmrun.calls == []
    res = run(e.snap.reset())
    assert not res.ok and e.vmrun.calls == []


def test_VM_15_starts_vm_when_off(tmp_path: Path):
    e = Env(tmp_path)
    e.vmrun.results["list"] = (0, "Total running VMs: 0\n")
    assert run(e.snap.ensure_running()) is VmState.CONNECTING
    assert e.vmrun.calls[-1][3:] == ["start", "/fake/lab.vmx", "nogui"]


def test_VM_15_does_not_start_when_already_running(tmp_path: Path):
    e = Env(tmp_path)
    e.vmrun.results["list"] = (0, "Total running VMs: 1\n/fake/lab.vmx\n")
    assert run(e.snap.ensure_running()) is VmState.CONNECTING
    assert [c[3] for c in e.vmrun.calls] == ["list"]


def test_VM_15_start_failure_reports_reset_failed(tmp_path: Path):
    e = Env(tmp_path)
    e.vmrun.results["list"] = (0, "Total running VMs: 0\n")
    e.vmrun.results["start"] = (1, "no")
    assert run(e.snap.ensure_running()) is VmState.RESET_FAILED


# ---------------------------------------------------------------- lab (VM-12, VM-13)


def test_VM_13_check_exit_zero_passes(tmp_path: Path):
    e = Env(tmp_path, handler=lambda c, u, s: (0, "all good\n"))
    r = run(e.lab.check())
    assert (r.ok, r.reason) == (True, "")
    assert e.transport.calls[0] == ("sudo -n bash -s 2>&1", "probe", "echo final-check\n")


def test_VM_13_check_failure_reason_is_last_non_empty_line_cut_to_120(tmp_path: Path):
    out = "first\nsecond reason " + "x" * 200 + "\n\n  \n"
    e = Env(tmp_path, handler=lambda c, u, s: (1, out))
    r = run(e.lab.check())
    assert r.ok is False
    assert r.reason.startswith("second reason") and len(r.reason) == 120


def test_VM_13_check_failure_without_output_has_default_reason(tmp_path: Path):
    e = Env(tmp_path, handler=lambda c, u, s: (2, ""))
    r = run(e.lab.check())
    assert r.ok is False and r.reason


def test_VM_13_check_that_cannot_run_is_a_failure_not_a_crash(tmp_path: Path):
    e = Env(tmp_path, with_scripts=False)
    r = run(e.lab.check())
    assert r.ok is False and r.reason


def test_VM_13_check_not_configured(tmp_path: Path):
    cfg = make_cfg(final_task={"text": "t"})
    lab = Lab(FakeTransport(), tmp_path, cfg.vm, cfg.final_task)
    r = run(lab.check())
    assert r.ok is False and r.reason


def test_VM_13_last_line_helper():
    assert last_line("a\n\nb  \n\n") == "b"
    assert last_line("") == ""


def test_VM_12_script_path_cannot_escape_subject_folder(tmp_path: Path):
    outside = tmp_path / "outside.sh"
    outside.write_text("x", encoding="utf-8")
    sub = tmp_path / "subject"
    sub.mkdir()
    cfg = make_cfg(vm={**VM_CFG, "lab": {"setup": "../outside.sh"}})
    lab = Lab(FakeTransport(), sub, cfg.vm, cfg.final_task)
    from lh.vm.lab import LabError

    with pytest.raises(LabError):
        run(lab.setup())


def test_VM_12_lab_without_scripts_configured_is_a_noop(tmp_path: Path):
    cfg = make_cfg(vm={**VM_CFG, "lab": {}})
    t = FakeTransport()
    lab = Lab(t, tmp_path, cfg.vm, cfg.final_task)
    run(lab.setup())
    run(lab.teardown())
    assert t.calls == []


def test_VM_14_skips_start_when_snapshot_restores_a_running_vm(tmp_path: Path):
    # 켜진 상태로 뜬 스냅숏은 되돌리면 켜진 채로 돌아온다. start를 부르면 "already in use"로 실패한다.
    e = Env(tmp_path)
    e.vmrun.results["list"] = (0, "Total running VMs: 1\n/fake/lab.vmx\n")
    res = run(e.snap.reset())
    assert res.ok
    assert [c[3] for c in e.vmrun.calls] == ["revertToSnapshot", "list"]
