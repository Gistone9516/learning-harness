"""vm 폴더의 키트 상수. 기준 자료 상한과 시간 제한은 VM-11에 따라 lh/core/defaults.py에 있다."""
from __future__ import annotations

import re

# VM-9 토큰 형식
TOKEN_RE = re.compile(r"^[A-Za-z0-9._+-]+$")

# VM-18 path, script 형식의 토큰 (경로 글자 허용)
PATH_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+~/-]+$")

# VM-18, VM-19 과목 config에 없을 때 쓰는 형식별 기본 명령 (vm 폴더 안 기본값)
DEFAULT_EXISTS_PATH_CMD = "test -e -- {token}"
DEFAULT_EXISTS_SCRIPT_CMD = "test -f -- {token}"
DEFAULT_REFERENCE_CMDS = {
    "sql": ("sql \"HELP '{token}'\"",),
    "script": ("pydoc3 {token}",),
    "path": ("man 5 {basename}",),
}

# VM-14 SSH 대기
SSH_WAIT_INTERVAL_S = 2.0
SSH_WAIT_MAX_S = 90.0

# VM-16 재연결 간격(초). 마지막 값이 이후에도 계속 쓰인다.
RECONNECT_DELAYS_S = (1.0, 2.0, 4.0, 8.0)

# SV-7 새 화면에 보내줄 최근 터미널 출력 길이(글자)
RECENT_OUTPUT_CHARS = 65536

# VM-13 최종 검사 이유 길이
CHECK_REASON_CHARS = 120

# 스크립트와 vmrun 호출 시간 제한(초)
SCRIPT_TIMEOUT_S = 120.0
VMRUN_TIMEOUT_S = 180.0

# 사용자에게 보이는 한 줄 안내
NOTE_NO_INTEGRATION = "이 셸에서는 실행 기록이 남지 않음"
NOTE_SESSION_RESTARTED = "세션이 새로 시작됨"
