"""낱말 집합 만들기 (ME-17의 형태소 겹침과 FTS5 대체 질의에 쓴다).

kiwipiepy는 쓰는 순간에만 가져온다. 없으면 정규식 낱말 분리로 대신하고 로그는 한 번만 남긴다.
"""
from __future__ import annotations

import logging
import re
import threading
from typing import Any, Optional

log = logging.getLogger("lh.memory.lexical")

_WORD = re.compile(r"[0-9A-Za-z가-힣]+")
_NOUN_TAGS = ("NNG", "NNP", "SL", "SN", "XR")
_VERB_TAGS = ("VV", "VA")

_lock = threading.Lock()
_kiwi: Optional[Any] = None
_state = "unset"  # unset, ready, missing


def _get_kiwi() -> Optional[Any]:
    global _kiwi, _state
    with _lock:
        if _state == "unset":
            try:
                from kiwipiepy import Kiwi

                _kiwi = Kiwi()
                _state = "ready"
            except Exception as e:  # 설치되지 않았거나 적재 실패
                _state = "missing"
                log.warning("kiwipiepy를 쓸 수 없어 정규식 낱말 분리로 대신한다: %s", e)
        return _kiwi


def reset_for_tests() -> None:
    """테스트가 적재 상태를 처음으로 돌린다."""
    global _kiwi, _state
    with _lock:
        _kiwi, _state = None, "unset"


def regex_tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)}


def tokens(text: str) -> set[str]:
    """명사와 동사(기본형)의 집합. 형태소 분석기가 없으면 정규식 낱말이다."""
    kiwi = _get_kiwi()
    if kiwi is None:
        return regex_tokens(text)
    out: set[str] = set()
    for tk in kiwi.tokenize(text):
        if tk.tag in _NOUN_TAGS:
            out.add(tk.form.lower())
        elif tk.tag in _VERB_TAGS:
            out.add(tk.form + "다")
    return out
