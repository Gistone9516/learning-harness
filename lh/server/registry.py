"""과목 폴더 읽기와 런타임 만들기 (server.md 8절, SV-15, SV-16)."""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lh.core.defaults import PATH_PATTERN, ConfigError, load_config, parse_catalog
from lh.core.types import Card, CycleState, Mode, SubjectConfig, TurnRecord, VmState
from lh.memory.dirs import DirsSeen
from lh.memory.glossary import Glossary
from lh.memory.cards import CardStore
from lh.memory.commandlog import CommandLog
from lh.memory.cycle import load_or_recover, write_cycle
from lh.memory.embed import SharedEmbedder
from lh.memory.index import IndexScheduler, SubjectIndex
from lh.memory.paths import StatePaths
from lh.memory.search import SubjectSearch
from lh.memory.turnlog import TurnLog
from lh.vm.factory import Vm
from lh.vm.ssh import VmListener

from .consts import CATALOG_REL, CONFIG_REL, LOCK_FILE, STATE_DIR
from .lock import FolderLock
from .metrics import Metrics
from .subject import SubjectRuntime
from .turn import areas_for
from .vmwire import VmFactory

log = logging.getLogger("lh.server.registry")


class SubjectLocked(RuntimeError):
    """같은 과목 폴더를 다른 서버 프로세스가 쥐고 있을 때."""


@dataclass(frozen=True)
class LoadedSubject:
    id: str
    label: str
    folder: Path
    cfg: SubjectConfig


@dataclass(frozen=True)
class Rejection:
    folder: str
    reason: str


def config_path(folder: Path) -> Path:
    return Path(folder).joinpath(*CONFIG_REL)


def catalog_path(folder: Path) -> Path:
    return Path(folder).joinpath(*CATALOG_REL)


def _load_catalog(folder: Path, cfg: SubjectConfig) -> SubjectConfig:
    """SV-22 catalog.json이 있으면 읽어 형식을 검사한다. 틀리면 거부하지 않고 카탈로그 없이 등록한다."""
    path = catalog_path(folder)
    if not path.is_file():
        return cfg
    try:
        entries = parse_catalog(json.loads(path.read_text(encoding="utf-8")), cfg)
    except (OSError, ValueError) as e:  # JSON 오류와 parse_catalog의 형식 오류 모두
        log.warning("과목 %s의 catalog.json을 쓰지 않고 등록함: %s", Path(folder).name, e)
        return cfg
    return replace(cfg, catalog=entries)


def _vm_identity(cfg: SubjectConfig) -> tuple[Optional[str], Optional[str]]:
    """VM-1 두 과목이 같은 VM을 가리키는지 가르는 값. 경로는 대소문자와 구분자를 맞춘다."""
    vmx = str(cfg.vm.get("vmx") or "").strip()
    host = str(cfg.vm.get("host") or "").strip().lower()
    return (os.path.normcase(os.path.normpath(vmx)) if vmx else None, host or None)


def load_subjects(folders: Sequence[Path]) -> tuple[list[LoadedSubject], list[Rejection]]:
    """SV-16 등록할 수 있는 과목과 거부된 과목을 나눈다. 거부 이유는 호출한 쪽이 시작 로그에 남긴다."""
    ok: list[LoadedSubject] = []
    rejected: list[Rejection] = []
    seen_vmx: dict[str, str] = {}
    seen_host: dict[str, str] = {}
    seen_id: set[str] = set()
    seen_path: dict[str, str] = {}
    for folder in folders:
        folder = Path(folder)
        path = config_path(folder)
        if not path.is_file():
            rejected.append(Rejection(str(folder), "config/subject.json이 없음"))
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            cfg = load_config(raw)
        except (OSError, ValueError, ConfigError) as e:  # JSON 오류와 CO-0 예외 모두
            rejected.append(Rejection(str(folder), f"config를 읽을 수 없음: {e}"))
            continue
        try:
            ZoneInfo(cfg.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            # 시간대를 못 찾으면 날짜 표시가 UTC로 밀린다. 조용히 틀리느니 등록을 거부한다 (IF-22a).
            # Windows는 tzdata 패키지가 있어야 시간대를 찾는다.
            rejected.append(Rejection(str(folder), f"시간대 {cfg.timezone}를 찾을 수 없음 (tzdata 설치 확인)"))
            continue
        sid = folder.name
        if sid in seen_id:
            rejected.append(Rejection(str(folder), f"과목 id(폴더 이름) {sid}가 이미 등록됨"))
            continue
        # SV-22 path는 없으면 폴더 이름이고, 형식이 틀리거나 다른 과목과 같으면 거부한다 (IF-27).
        path_value = cfg.path or sid
        if not re.fullmatch(PATH_PATTERN, path_value):
            reason = "path" if cfg.path else "path가 없어 폴더 이름을 쓰는데 그 이름"
            rejected.append(Rejection(str(folder), f"{reason} {path_value!r}가 {PATH_PATTERN} 형식이 아님 (IF-27)"))
            continue
        if path_value in seen_path:
            rejected.append(Rejection(str(folder), f"path {path_value}가 과목 {seen_path[path_value]}와 같음 (SV-22)"))
            continue
        vmx, host = _vm_identity(cfg)
        if vmx is not None and vmx in seen_vmx:
            rejected.append(Rejection(str(folder), f"vmx가 과목 {seen_vmx[vmx]}와 같음 (VM-1)"))
            continue
        if host is not None and host in seen_host:
            rejected.append(Rejection(str(folder), f"host가 과목 {seen_host[host]}와 같음 (VM-1)"))
            continue
        seen_id.add(sid)
        seen_path[path_value] = sid
        if vmx is not None:
            seen_vmx[vmx] = sid
        if host is not None:
            seen_host[host] = sid
        label = raw.get("label") if isinstance(raw, dict) else None
        cfg = _load_catalog(folder, replace(cfg, path=path_value))
        ok.append(LoadedSubject(sid, label if isinstance(label, str) and label else sid, folder, cfg))
    return ok, rejected


def reconcile_config(
    state: CycleState, cfg: SubjectConfig, cards: Sequence[Card], subject: str
) -> CycleState:
    """SV-15 config 해시가 달라졌으면 경고하고, area_current가 새 영역 목록에 없으면 첫 미완료 영역으로 바꾼다."""
    areas = areas_for(cfg, cards)
    area = state.area_current
    if state.config_hash != cfg.config_hash:
        log.warning(
            "과목 %s config 해시가 저장된 상태와 다름 (%s, %s)", subject, state.config_hash, cfg.config_hash
        )
    if area not in cfg.area_ids():
        area = next((a.id for a in areas if not a.done), cfg.areas[0].id)
        log.warning("과목 %s area_current %s가 새 영역 목록에 없어 %s로 바꿈", subject, state.area_current, area)
    return replace(state, config_hash=cfg.config_hash, area_current=area, areas=areas)


async def open_subject(
    loaded: LoadedSubject,
    *,
    embedder: SharedEmbedder,
    vm_factory: VmFactory,
    on_rebuilt: Callable[[str, list[str], list[TurnRecord]], None],
) -> SubjectRuntime:
    """과목 하나의 런타임을 만든다. 폴더 잠금, 카드 복구(ME-7), 상태 되살리기(ME-3a), 설정 대조(SV-15)를 한다."""
    folder, cfg, sid = loaded.folder, loaded.cfg, loaded.id
    lock = FolderLock(folder / LOCK_FILE)
    if not lock.acquire():
        raise SubjectLocked(f"과목 {sid} 폴더를 다른 서버가 쥐고 있음")
    paths = StatePaths(folder / STATE_DIR)
    paths.root.mkdir(parents=True, exist_ok=True)
    store = CardStore(paths, cfg.timezone)
    index = SubjectIndex(paths, store, embedder)
    scheduler = IndexScheduler(index, on_error=lambda e: log.warning("과목 %s 색인 빌드 실패: %s", sid, e))
    turnlog = TurnLog(paths.turns)
    records = turnlog.read()
    rebuilt = store.refresh_all(records)
    cards = store.load_all().cards
    states: dict[Mode, CycleState] = {}
    for mode in (Mode.PRACTICE, Mode.SANDBOX):
        state = load_or_recover(paths, cfg, sid, cards, mode)
        states[mode] = reconcile_config(state, cfg, cards, sid)
        if states[mode] != state:
            write_cycle(paths, states[mode])
    sub = SubjectRuntime(
        id=sid,
        label=loaded.label,
        folder=folder,
        cfg=cfg,
        paths=paths,
        store=store,
        index=index,
        scheduler=scheduler,
        searcher=SubjectSearch(store, index, embedder, cfg),
        turnlog=turnlog,
        metrics=Metrics(paths.metrics),
        states=states,
        dirs=DirsSeen(paths.dirs_seen),
        vm=vm_factory(cfg, folder),
        lock_file=lock,
        glossary=Glossary(paths.glossary),
        commands=CommandLog(paths.commands),
    )
    if rebuilt:
        on_rebuilt(sid, rebuilt, records)
    if sub.vm is not None:
        _wire_vm(sub, sub.vm)
    return sub


def _wire_vm(sub: SubjectRuntime, vm: Vm) -> None:
    """VM 사건을 화면 프레임과 실행 기록으로 잇는다 (SV-7, SV-8, VM-6, VM-16)."""
    vm.connection.capture.id_factory = sub.next_run_id  # SV-19 터미널을 쓰는 모드의 순번으로 센다

    def on_state(state: VmState, detail: Optional[str]) -> None:
        frame: dict[str, object] = {"t": "vm", "v": state.value}
        if detail is not None:
            frame["detail"] = detail
        sub.broadcast(frame)

    vm.connection.add_listener(
        VmListener(
            on_state=on_state,
            on_output=lambda d: sub.broadcast({"t": "out", "d": d}),
            on_run=sub.on_run,
            on_note=lambda d: sub.broadcast({"t": "note", "d": d}),
        )
    )
    sub.spawn(_start_vm(vm))


async def _start_vm(vm: Vm) -> None:
    """VM-15 꺼져 있으면 켜고 연결을 시작한다. vmrun이나 vmx가 없으면(absent) 연결 루프를 돌리지 않는다."""
    try:
        state = await vm.snapshot.ensure_running()
    except Exception:
        log.exception("VM 시작 확인에 실패함")
        state = VmState.RESET_FAILED
    if state is not VmState.ABSENT:
        vm.connection.start()
