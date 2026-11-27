"""ssh 연결 관리자 테스트 (VM-3, VM-6, VM-16). 전송은 가짜다."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

from lh.core.types import RunRecord, VmState
from lh.vm.factory import build_vm
from lh.vm.fake import FakeTransport, FakeVmrun
from lh.vm.ports import SshTarget, TransportError
from lh.vm.ssh import (
    AsyncSshTransport,
    VmConnection,
    VmListener,
    reconnect_delay,
    target_from_config,
)

from . import fixtures as fx
from .helpers import VM_CFG, make_cfg, make_runs, run, settle


class Rec:
    def __init__(self) -> None:
        self.states: list[tuple[VmState, str | None]] = []
        self.out: list[str] = []
        self.runs: list[RunRecord] = []
        self.notes: list[str] = []

    def listener(self) -> VmListener:
        return VmListener(
            on_state=lambda s, d: self.states.append((s, d)),
            on_output=self.out.append,
            on_run=self.runs.append,
            on_note=self.notes.append,
        )


def make(fail_opens: int = 0):
    t = FakeTransport(fail_opens=fail_opens)
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)
        await asyncio.sleep(0)

    c = VmConnection(t, make_runs(), sleep=sleep)
    r = Rec()
    c.add_listener(r.listener())
    return c, t, r, sleeps


def test_VM_16_delay_schedule():
    assert [reconnect_delay(i) for i in range(7)] == [1, 2, 4, 8, 8, 8, 8]


def test_VM_16_initial_connect_failures_back_off_then_ready():
    async def go():
        c, t, r, sleeps = make(fail_opens=5)
        c.start()
        await settle(60)
        await c.stop()
        return c, r, sleeps

    c, r, sleeps = run(go())
    assert sleeps == [1, 2, 4, 8, 8]
    assert r.states[0] == (VmState.DISCONNECTED, None)
    assert (VmState.DISCONNECTED, None) in r.states
    assert r.states[-1] == (VmState.READY, None)
    # 처음 연결은 재시작 안내를 내지 않는다
    assert r.notes == []


def test_VM_16_drop_notifies_disconnected_reconnects_new_pty_and_notes():
    async def go():
        c, t, r, sleeps = make()
        c.start()
        await settle()
        t.ptys[0].end()
        await settle()
        await c.stop()
        return t, r, sleeps

    t, r, sleeps = run(go())
    assert [s for s, _ in r.states] == [
        VmState.READY, VmState.DISCONNECTED, VmState.READY
    ]
    assert len(t.ptys) == 2
    assert sleeps[:1] == [1]
    assert r.notes == ["세션이 새로 시작됨"]


def test_VM_16_backoff_resets_after_a_successful_connect():
    async def go():
        c, t, r, sleeps = make()
        c.start()
        await settle()
        t.fail_opens = 2
        t.ptys[0].end()
        await settle(60)
        t.ptys[-1].end()
        await settle(60)
        await c.stop()
        return sleeps

    sleeps = run(go())
    assert sleeps[:3] == [1, 2, 4] and sleeps[3] == 1


def test_VM_3_all_viewers_share_one_session_and_see_same_output():
    async def go():
        c, t, r, _ = make()
        r2 = Rec()
        c.add_listener(r2.listener())
        c.start()
        await settle()
        assert len(t.ptys) == 1
        # 실제 셸처럼 첫 프롬프트 신호 뒤에 명령이 온다(VM-5a)
        t.ptys[0].push(b"\x1b]633;A\x07" + fx.SIMPLE)
        await settle()
        await c.send_input("ls\r")
        await c.send_input("pwd\r")
        await c.resize(120, 40)
        await c.stop()
        return t, r, r2

    t, r, r2 = run(go())
    assert r.out == r2.out and "hi" in "".join(r.out)
    assert "633" not in "".join(r.out)
    assert [x.cmd for x in r.runs] == ["echo hi"] and r2.runs == r.runs
    assert t.ptys[0].sent == ["ls\r", "pwd\r"]
    assert t.ptys[0].sizes[-1] == (120, 40)


def test_VM_3_recent_output_is_kept_and_capped():
    async def go():
        c, t, r, _ = make()
        c.start()
        await settle()
        t.ptys[0].push(b"A" * 70000)
        t.ptys[0].push(b"tail")
        await settle()
        out = c.recent_output()
        await c.stop()
        return out

    out = run(go())
    assert len(out) == 65536 and out.endswith("tail")


def test_VM_3_input_without_session_is_dropped():
    async def go():
        c, *_ = make(fail_opens=100)
        return await c.send_input("x")

    assert run(go()) is False


def test_VM_6_no_integration_note_once_and_state_stays_ready():
    async def go():
        c, t, r, _ = make()
        c.start()
        await settle()
        await c.send_input("ls\r")
        t.ptys[0].push(b"\r\nfile\r\n$ ")
        await settle()
        await c.send_input("pwd\r")
        t.ptys[0].push(b"\r\n/\r\n$ ")
        await settle()
        st = c.state
        await c.stop()
        return r, st

    r, st = run(go())
    assert r.notes == ["이 셸에서는 실행 기록이 남지 않음"]
    assert r.runs == [] and st is VmState.READY


def test_VM_14_suspend_and_resume_drop_session_without_disconnect_state():
    async def go():
        c, t, r, sleeps = make()
        c.start()
        await settle()
        await c.suspend()
        c.report(VmState.RESETTING, "revert")
        await settle()
        n_during = len(t.ptys)
        await c.resume()
        await settle()
        await c.stop()
        return t, r, sleeps, n_during

    t, r, sleeps, n_during = run(go())
    assert n_during == 1 and len(t.ptys) == 2
    assert VmState.DISCONNECTED not in [s for s, _ in r.states]
    assert (VmState.RESETTING, "revert") in r.states
    assert r.states[-1] == (VmState.READY, None)
    assert sleeps == []


def test_VM_14_reset_failed_keeps_connection_paused(tmp_path: Path):
    cfg = make_cfg()
    t = FakeTransport(lambda c, u, s: (1, "bad"))
    (tmp_path / "lab").mkdir()
    for n in ("setup", "final-setup", "final-check"):
        (tmp_path / "lab" / f"{n}.sh").write_text("x", encoding="utf-8")
    vm = build_vm(cfg, tmp_path, t, FakeVmrun(), exists=lambda p: True)
    rec = Rec()
    vm.connection.add_listener(rec.listener())

    async def go():
        vm.connection.start()
        await settle()
        res = await vm.snapshot.reset()
        await settle()
        n = len(t.ptys)
        await vm.connection.stop()
        return res, n

    res, n = run(go())
    assert (res.ok, res.step) == (False, "lab_setup")
    assert rec.states[-1] == (VmState.RESET_FAILED, "lab_setup")
    assert n == 1


def test_VM_14_factory_wires_prober_to_connection_state(tmp_path: Path):
    cfg = make_cfg()
    t = FakeTransport(lambda c, u, s: (0, ""))
    vm = build_vm(cfg, tmp_path, t, FakeVmrun())
    assert run(vm.probe.unit_exists("ls")) is None  # 아직 ready가 아니다
    vm.connection.report(VmState.READY)
    assert run(vm.probe.unit_exists("ls")) is True


def test_VM_1_target_reads_secrets_only_from_env():
    t = target_from_config(VM_CFG, {"LH_VM_KEY": "/k", "LH_VM_PASSWORD": "pw"})
    assert t == SshTarget("10.0.0.2", 22, "learner", "probe", "/k", "pw")
    assert target_from_config(VM_CFG, {}).key_path is None
    assert "key" not in " ".join(VM_CFG)


@pytest.mark.skipif(importlib.util.find_spec("asyncssh") is not None, reason="asyncssh installed")
def test_VM_8_asyncssh_is_imported_lazily_and_missing_one_is_a_transport_error():
    t = AsyncSshTransport(SshTarget("h", 22, "u", "p"))
    with pytest.raises(TransportError):
        run(t.open_pty(80, 24))
    assert run(t.can_connect()) is False


@pytest.mark.real
def test_VM_real_probe_channel_reaches_vm():
    """실제 VM이 켜져 있고 LH_VM_HOST 등이 있을 때만 돈다."""
    import os

    t = AsyncSshTransport(
        SshTarget(
            os.environ["LH_VM_HOST"], 22, os.environ["LH_VM_USER"], os.environ["LH_VM_PROBE_USER"],
            os.environ.get("LH_VM_KEY"), os.environ.get("LH_VM_PASSWORD"),
        )
    )
    code, out = run(t.run("echo ok", user=os.environ["LH_VM_PROBE_USER"], timeout=10))
    assert (code, out.strip()) == (0, "ok")
