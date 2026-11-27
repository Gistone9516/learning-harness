"""카탈로그 후보 (SV-21, IF-31). 카탈로그에 없어 AI가 단위 정보를 낸 단위를 한 줄씩 남긴다."""
from __future__ import annotations

import json
from pathlib import Path

from lh.core.types import Challenge

from . import atomic


def _seen(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    out: set[tuple[str, str]] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
            out.add((d["form"], d["unit"]))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def append_candidate(path: Path, ch: Challenge, ts: str) -> bool:
    """AI가 meta를 낸 단위 과제 한 줄을 후보 파일에 더한다. 같은 (형식, 단위)가 이미 있으면 더하지 않는다."""
    meta = ch.meta
    if meta is None or meta.source != "ai" or ch.kind != "unit":
        return False
    if (ch.form, ch.text) in _seen(path):
        return False
    line = {
        "unit": ch.text,
        "form": ch.form,
        "area": ch.area,
        "stars": meta.stars,
        "usage": meta.usage,
        "files": [f.to_dict() for f in meta.files],
        "predict": meta.predict,
        "ts": ts,
    }
    atomic.append_line(path, json.dumps(line, ensure_ascii=False, separators=(",", ":")))
    return True
