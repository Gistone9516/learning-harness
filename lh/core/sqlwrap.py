"""sql 감싸개 규칙 한 곳 (CO-29, VM-17). 감싸개 모양은 키트가 정하고 과목 config에는 두지 않는다."""
from __future__ import annotations

import re
from typing import Optional

# 명령 sql "..."와 화면이 큰따옴표 안에 붙인 \ 이스케이프(WB-36)
_SQL_WRAP = re.compile(r'sql "((?:[^"\\]|\\.)*)"')
_SQL_UNESCAPE = re.compile(r"\\(.)")


def unwrap_sql(cmd: str) -> Optional[str]:
    """명령이 sql 감싸개이면 따옴표와 이스케이프를 벗긴 문장을, 아니면 None을 돌려준다. 공백 정리는 부르는 쪽 몫이다."""
    m = _SQL_WRAP.fullmatch(cmd)
    if m is None:
        return None
    return _SQL_UNESCAPE.sub(r"\1", m.group(1))
