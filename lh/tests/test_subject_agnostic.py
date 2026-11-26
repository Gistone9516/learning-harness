"""IF-1 가드. 키트 코드(lh/, web/src/cycle)에 과목 리터럴이 없어야 한다.

bot/tests/test_subject_agnostic.py의 금지어를 그대로 옮겼다. 과목별 어휘는 config로만 들어와야 하므로
금지어를 더 넣고 싶으면 환경 변수 LH_DENY_EXTRA(쉼표로 나열)나 lh/tests/deny_extra.txt(한 줄에 하나)로 넣는다.
이 파일은 필요한 단어를 새로 만들어 내지 않는다.
"""
from __future__ import annotations

import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_LH = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_LH)

# 영어 과목 용어. 영어 이름 그대로인 English는 언어 이름으로도 쓰여 일부러 뺐다.
_DENY = ["영어", "영작", "토익", "토플", "단어", "문법", "숙어"]

_SCAN = [os.path.join(_LH), os.path.join(_ROOT, "web", "src", "cycle")]
_EXT = (".py", ".ts", ".txt")
_SKIP_DIRS = {"tests", "__pycache__", "node_modules"}
# web은 테스트 파일을 코드 옆에 둔다. 테스트 문장은 키트 코드가 아니므로 tests 폴더처럼 뺀다.
_SKIP_SUFFIX = (".test.ts",)


def _extra_deny() -> list[str]:
    words = [w.strip() for w in os.environ.get("LH_DENY_EXTRA", "").split(",") if w.strip()]
    path = os.path.join(_HERE, "deny_extra.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            words += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    return words


def _kit_files():
    for base in _SCAN:
        for dp, dn, fns in os.walk(base):
            dn[:] = [d for d in dn if d not in _SKIP_DIRS]
            for fn in fns:
                if fn.endswith(_EXT) and not fn.endswith(_SKIP_SUFFIX):
                    yield os.path.join(dp, fn)


def test_kit_code_has_no_subject_literal():
    deny = _DENY + _extra_deny()
    hits = []
    for path in _kit_files():
        with open(path, encoding="utf-8") as f:
            for i, line in enumerate(f.read().splitlines(), 1):
                for token in deny:
                    if token in line:
                        rel = os.path.relpath(path, _ROOT)
                        hits.append(f"{rel}:{i} [{token}] {line.strip()[:80]}")
    assert not hits, "subject literal leaked into kit code:\n" + "\n".join(hits)


def test_deny_list_matches_v5_guard():
    assert _DENY == ["영어", "영작", "토익", "토플", "단어", "문법", "숙어"]
