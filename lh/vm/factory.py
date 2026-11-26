"""server가 과목마다 vm 묶음을 한 번에 만들 수 있게 모은다 (SV-4a, SV-8, SV-10 이 부르는 이름)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Optional

from lh.core.types import SubjectConfig

from .lab import Lab
from .ports import Transport, VmrunRunner
from .probe import Prober
from .snapshot import Snapshotter
from .ssh import VmConnection


@dataclass
class Vm:
    connection: VmConnection
    probe: Prober
    snapshot: Snapshotter
    lab: Lab


def build_vm(
    cfg: SubjectConfig,
    subject_dir: Path,
    transport: Transport,
    runner: VmrunRunner,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    exists: Optional[Callable[[str], bool]] = None,
) -> Vm:
    """연결, 존재 확인, 스냅숏, lab을 서로 엮어 돌려준다. 연결 시작은 호출한 쪽이 한다."""
    conn = VmConnection(transport, cfg.runs, sleep=sleep)
    lab = Lab(transport, subject_dir, cfg.vm, cfg.final_task)
    probe = Prober(transport, cfg.vm, lambda: conn.state, Path(subject_dir) / "_state" / "refs")
    extra = {"exists": exists} if exists is not None else {}
    snap = Snapshotter(
        cfg.vm,
        runner,
        lab,
        transport.can_connect,
        conn.report,
        sleep=sleep,
        before_reset=conn.suspend,
        after_reset=conn.resume,
        **extra,  # type: ignore[arg-type]
    )
    return Vm(conn, probe, snap, lab)

