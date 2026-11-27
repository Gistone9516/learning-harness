"""cycle.json 쓰기와 되살리기 (ME-3, ME-3a)."""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from typing import Optional, Sequence

from lh.core import select as sel
from lh.core.machine import new_sandbox_state, new_state
from lh.core.types import (
    SCHEMA,
    Action,
    AreaStatus,
    Card,
    CycleState,
    Mode,
    SubjectConfig,
    Topic,
    TurnRecord,
    VerdictReply,
    VmState,
    EVENT_SYSTEM,
)

from . import atomic
from .paths import StatePaths
from .timeutil import local_date
from .turnlog import TurnLog

log = logging.getLogger("lh.memory.cycle")

# 저장하지 않는 필드 (IF-13). 읽을 때 busy는 거짓, vm은 server가 채운다.
# dirs_seen은 두 모드가 함께 쓰는 dirs_seen.json이 정본이라 상태 파일에는 두지 않는다 (ME-28).
_NOT_STORED = ("busy", "vm", "dirs_seen")


def write_cycle(paths: StatePaths, state: CycleState) -> None:
    """ME-3 상태 파일은 atomic.write로만 쓴다. 턴 기록을 먼저 쓰고 이것을 나중에 쓴다.

    파일은 상태의 모드가 정한다 (practice는 cycle.json, sandbox는 sandbox.json, IF-28).
    """
    data = {k: v for k, v in state.to_dict().items() if k not in _NOT_STORED}
    atomic.write(paths.cycle_for(state.mode), json.dumps(data, ensure_ascii=False, indent=2))


def read_cycle(paths: StatePaths, mode: Mode = Mode.PRACTICE) -> Optional[CycleState]:
    """없거나 깨졌으면 None."""
    path = paths.cycle_for(mode)
    if not path.exists():
        return None
    try:
        return CycleState.from_dict(json.loads(path.read_bytes().decode("utf-8")))
    except (ValueError, KeyError, TypeError) as e:
        log.warning("%s이 깨져 있음: %s", path.name, type(e).__name__)
        return None


def _last_verdict(records: Sequence[TurnRecord]) -> Optional[VerdictReply]:
    """마지막 기록에서 거꾸로 올라가며 이번 과제의 마지막 판정을 찾는다.

    힌트 기록처럼 verdict가 비어 있어도 상태에는 앞선 판정이 남아 있다. 과제를 새로 낸
    기록(next, system)에 닿으면 그 앞 판정은 이전 과제 것이다.
    """
    for rec in reversed(records):
        if rec.verdict is not None:
            return rec.verdict
        if rec.action in (Action.NEXT.value, EVENT_SYSTEM):
            return None
    return None


def _area_current(records: Sequence[TurnRecord], cfg: SubjectConfig) -> str:
    """워밍업 과제는 현재 영역을 바꾸지 않으므로 워밍업이 아닌 마지막 과제의 영역을 쓴다."""
    ids = cfg.area_ids()
    for rec in reversed(records):
        ch = rec.challenge
        if ch is not None and ch.kind != "warmup" and ch.area in ids:
            return ch.area
    return ids[0]


def _topic(records: Sequence[TurnRecord], cfg: SubjectConfig) -> Optional[Topic]:
    """IF-35 마지막 topic 행동 기록에서 오늘 수업을 되살린다. 빈 문장이면 지운 것이다."""
    for rec in reversed(records):
        if rec.action == Action.TOPIC.value:
            text = (rec.learner_text or "").strip()
            return Topic(text, local_date(rec.ts, cfg.timezone)) if text else None
    return None


def recover_state(
    records: Sequence[TurnRecord],
    cfg: SubjectConfig,
    subject: str,
    cards: Sequence[Card],
    mode: Mode = Mode.PRACTICE,
) -> CycleState:
    """ME-3a 마지막 기록의 값으로 상태를 다시 만든다. core.machine에 재생하지 않는다.

    턴 순번은 모드마다 따로 세므로 그 모드의 기록만 본다 (SV-19).
    """
    records = [r for r in records if r.mode is mode]
    if mode is Mode.SANDBOX:
        return _recover_sandbox(records, cfg, subject)
    if not records:
        return new_state(subject, cfg)
    last = records[-1]
    notice = last.check.reason if last.check is not None and not last.check.ok else None
    return CycleState(
        schema=SCHEMA,
        subject=subject,
        config_hash=cfg.config_hash,
        seq=last.seq,
        phase=last.phase_after,
        challenge=last.challenge,
        prediction=last.prediction,
        arrival=last.arrival,
        last_verdict=_last_verdict(records),
        notice=notice,
        hint_rung=last.hint_rung,
        hint_text=last.hint_text,
        hint_terms=last.hint_terms,
        disputed=last.disputed,
        runs=(),
        areas=tuple(AreaStatus(a.id, a.label, sel.area_done(cards, a.id, cfg)) for a in cfg.areas),
        area_current=_area_current(records, cfg),
        busy=False,
        fallback=None,
        vm=VmState.ABSENT,
        topic=_topic(records, cfg),
    )


def _recover_sandbox(records: Sequence[TurnRecord], cfg: SubjectConfig, subject: str) -> CycleState:
    """샌드박스는 언제나 sandbox 단계이고 과제가 없다 (IF-36). 마지막 보기의 판정이나 도착지 설명만 남는다."""
    base = new_sandbox_state(subject, cfg)
    if not records:
        return base
    last = records[-1]
    return replace(base, seq=last.seq, last_verdict=last.verdict, arrival=last.arrival)


def load_or_recover(
    paths: StatePaths,
    cfg: SubjectConfig,
    subject: str,
    cards: Sequence[Card],
    mode: Mode = Mode.PRACTICE,
) -> CycleState:
    """서버 시작 때 모드 하나의 상태를 읽는다. 파일이 없거나 깨졌거나 seq가 그 모드의 로그보다 작으면 되살린다."""
    records = [r for r in TurnLog(paths.turns).read() if r.mode is mode]
    current = read_cycle(paths, mode)
    log_seq = records[-1].seq if records else 0
    if current is not None and current.seq >= log_seq:
        return current
    if current is not None:
        log.warning("%s seq %d가 턴 로그 %d보다 작아 되살림", paths.cycle_for(mode).name, current.seq, log_seq)
    state = recover_state(records, cfg, subject, cards, mode)
    write_cycle(paths, state)
    return state
