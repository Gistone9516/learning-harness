"""복습 가중, 워밍업 대상, 조합 후보 (CO-6, CO-7, CO-19..CO-21). 순수 함수다."""
from __future__ import annotations

from datetime import timedelta
from typing import Iterable, Optional

from .types import Card, CardKind, CardStatus, CatalogEntry, SubjectConfig, UnitMeta, parse_ts

# CO-19 상태별 기본값
_BASE: dict[CardStatus, float] = {
    CardStatus.FAILED: 3.0,
    CardStatus.HELD: 2.5,
    CardStatus.PARTIAL: 2.0,
    CardStatus.EXPLAINED: 1.5,
    CardStatus.VERIFIED: 1.0,
    CardStatus.PRESENTED: 0.0,
}

_AGE_CAP_DAYS = 30
_FAILS_CAP = 4


def elapsed_days(since: str, now: str) -> int:
    """UTC 기준 경과 일수. 하루 미만은 버리고 음수는 0으로 본다."""
    delta = parse_ts(now) - parse_ts(since)
    return max(delta.days, 0)


def review_score(card: Card, now: str, cfg: SubjectConfig) -> float:
    """CO-19 복습 점수."""
    if card.status is CardStatus.VERIFIED:
        # 검증 시각이 없으면 마지막으로 본 시각을 기준으로 삼는다.
        basis = card.last_verified or card.last_seen
        if parse_ts(now) - parse_ts(basis) <= timedelta(days=cfg.review_age_days):
            return 0.0
    days = min(elapsed_days(card.last_seen, now), _AGE_CAP_DAYS)
    return _BASE[card.status] * (1 + days / _AGE_CAP_DAYS) + 0.5 * min(card.fails, _FAILS_CAP)


def _best(cards: Iterable[Card], now: str, cfg: SubjectConfig) -> Optional[Card]:
    """점수가 0보다 큰 카드 중 최고점. 동점이면 last_seen이 오래된 것, 그다음은 키 순서."""
    scored = [(review_score(c, now, cfg), c) for c in cards]
    scored = [(s, c) for s, c in scored if s > 0]
    if not scored:
        return None
    scored.sort(key=lambda sc: (-sc[0], parse_ts(sc[1].last_seen), sc[1].key))
    return scored[0][1]


def warmup_target(cards: Iterable[Card], now: str, cfg: SubjectConfig) -> Optional[Card]:
    """CO-20 워밍업 대상."""
    return _best((c for c in cards if c.kind is CardKind.UNIT), now, cfg)


def review_pick(
    cards: Iterable[Card], now: str, cfg: SubjectConfig, area_current: str
) -> Optional[Card]:
    """CO-21 현재 영역이나 지난 영역에서 점수가 가장 높은 단위 카드."""
    ids = cfg.area_ids()
    if area_current not in ids:
        return None
    reach = set(ids[: ids.index(area_current) + 1])
    return _best((c for c in cards if c.kind is CardKind.UNIT and c.area in reach), now, cfg)


def unconsumed_units(cards: Iterable[Card], area: str) -> tuple[Card, ...]:
    """CO-6 현재 영역에서 verified이면서 verified 조합 카드의 neighbors에 없는 단위."""
    cards = tuple(cards)
    used: set[str] = set()
    for c in cards:
        if c.kind is CardKind.COMBO and c.status is CardStatus.VERIFIED:
            used.update(c.neighbors)
    return tuple(
        c
        for c in cards
        if c.kind is CardKind.UNIT
        and c.area == area
        and c.status is CardStatus.VERIFIED
        and c.key not in used
    )


def combo_ready(cards: Iterable[Card], area: str, cfg: SubjectConfig) -> bool:
    """CO-6 조합 조건."""
    return len(unconsumed_units(cards, area)) >= cfg.units_per_combo


def area_done(cards: Iterable[Card], area: str, cfg: SubjectConfig) -> bool:
    """CO-7 영역 완료."""
    n = sum(
        1
        for c in cards
        if c.kind is CardKind.COMBO and c.status is CardStatus.VERIFIED and c.area == area
    )
    return n >= cfg.combos_per_area


def allowed_keys(
    cards: Iterable[Card], now: str, cfg: SubjectConfig, area_current: str
) -> tuple[str, ...]:
    """CO-21 조합 재료. 미조합 검증 단위 전부와 review_pick 하나. 키 순서로 정렬해 중복을 뺀다."""
    cards = tuple(cards)
    keys = [c.key for c in unconsumed_units(cards, area_current)]
    pick = review_pick(cards, now, cfg, area_current)
    if pick is not None:
        keys.append(pick.key)
    return tuple(sorted(set(keys)))


def review_pick_key(
    cards: Iterable[Card], now: str, cfg: SubjectConfig, area_current: str
) -> Optional[str]:
    pick = review_pick(cards, now, cfg, area_current)
    return pick.key if pick else None


def last_turn_ts(cards: Iterable[Card]) -> Optional[str]:
    """마지막 턴의 시각. 모든 턴이 카드 하나의 last_seen을 갱신하므로 그 최댓값으로 본다."""
    best: Optional[str] = None
    for c in cards:
        if best is None or parse_ts(c.last_seen) > parse_ts(best):
            best = c.last_seen
    return best


# ---------------------------------------------------------------- 카탈로그 (IF-31, CO-26)

CATALOG_HINT_MAX = 10  # CO-26 프롬프트에 싣는 카탈로그 단위 수


def catalog_meta(cfg: SubjectConfig, key: str) -> Optional[UnitMeta]:
    """카탈로그에 있는 단위의 meta (source는 catalog). 없으면 None."""
    entry = cfg.catalog_entry(key)
    return entry.meta() if entry is not None else None


def meta_required(cfg: SubjectConfig, key: str) -> bool:
    """CO-24 unit 응답이 meta를 내야 하는가. 단위 정보를 쓰는 과목(카탈로그나 형식별 규칙이 있는 과목)에서
    카탈로그에 없는 단위일 때만 필요하다. 둘 다 없는 과목(리눅스)은 meta 없이 지금처럼 돈다."""
    return bool(cfg.catalog or cfg.unit_rules) and cfg.catalog_entry(key) is None


def catalog_picks(
    cfg: SubjectConfig, area: str, verified_keys: Iterable[str], limit: int = CATALOG_HINT_MAX
) -> tuple[CatalogEntry, ...]:
    """CO-26 현재 영역의 카탈로그 단위 중 아직 verified가 아닌 것, 중요도 높은 순(같으면 카탈로그 순서)."""
    done = set(verified_keys)
    rest = [e for e in cfg.catalog if e.area == area and e.key() not in done]
    rest.sort(key=lambda e: -e.stars)  # 안정 정렬이라 같은 별 수는 카탈로그 순서가 남는다
    return tuple(rest[:limit])
