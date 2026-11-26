"""vm 폴더의 키트 상수.

명세 VM-11은 기준 자료 상한과 시간 제한을 lh/core/defaults.py에 두라고 하지만
이 작업은 core를 고치지 못한다. 합쳐 옮길 때까지 값은 여기 한 곳에만 둔다.
"""
from __future__ import annotations

import re

# VM-9 토큰 형식
TOKEN_RE = re.compile(r"^[A-Za-z0-9._+-]+$")

# VM-10, VM-11 기준 자료
REFERENCE_MAX_CHARS = 2500
REFERENCE_SECTIONS = 3
# SV-10 기준 자료 시간 제한(초)
REFERENCE_TIMEOUT_S = 3.0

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
