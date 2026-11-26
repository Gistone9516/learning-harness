"""cycle.json 쓰기와 되살리기 (ME-3, ME-3a)."""
from __future__ import annotations

import json
import logging
from typing import Optional, Sequence

from lh.core import select as sel
from lh.core.machine import new_state
from lh.core.types import (
    SCHEMA,
    Action,
    AreaStatus,
    Card,
    CycleState,
    SubjectConfig,
    TurnRecord,
    VerdictReply,
    VmState,
    EVENT_SYSTEM,
)

from . import atomic
from .paths import StatePaths
from .turnlog import TurnLog

log = logging.getLogger("lh.memory.cycle")

# 저장하지 않는 필드 (IF-13). 읽을 때 busy는 거짓, vm은 server가 채운다.
_NOT_STORED = ("busy", "vm")


def write_cycle(paths: StatePaths, state: CycleState) -> None:
    """ME-3 cycle.json은 atomic.write로만 쓴다. 턴 기록을 먼저 쓰고 이것을 나중에 쓴다."""
    data = {k: v for k, v in state.to_dict().items() if k not in _NOT_STORED}
    atomic.write(paths.cycle, json.dumps(data, ensure_ascii=False, indent=2))


def read_cycle(paths: StatePaths) -> Optional[CycleState]:
    """없거나 깨졌으면 None."""
    if not paths.cycle.exists():
        return None
    try:
        return CycleState.from_dict(json.loads(paths.cycle.read_bytes().decode("utf-8")))
    except (ValueError, KeyError, TypeError) as e:
        log.warning("cycle.json이 깨져 있음: %s", type(e).__name__)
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


def recover_state(
    records: Sequence[TurnRecord], cfg: SubjectConfig, subject: str, cards: Sequence[Card]
) -> CycleState:
    """ME-3a 마지막 기록의 값으로 상태를 다시 만든다. core.machine에 재생하지 않는다."""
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
    )


def load_or_recover(
    paths: StatePaths, cfg: SubjectConfig, subject: str, cards: Sequence[Card]
) -> CycleState:
    """서버 시작 때 상태를 읽는다. cycle.json이 없거나 깨졌거나 seq가 로그보다 작으면 되살린다."""
    records = TurnLog(paths.turns).read()
    current = read_cycle(paths)
    log_seq = records[-1].seq if records else 0
    if current is not None and current.seq >= log_seq:
        return current
    if current is not None:
        log.warning("cycle.json seq %d가 턴 로그 %d보다 작아 되살림", current.seq, log_seq)
    state = recover_state(records, cfg, subject, cards)
    write_cycle(paths, state)
    return state
