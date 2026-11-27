"""server 폴더의 키트 상수. 과목이 바꾸지 않는 값만 둔다."""
from __future__ import annotations

DEFAULT_BIND = "127.0.0.1"
DEFAULT_PORT = 8790

# SV-2 열면 안 되는 주소. 모든 인터페이스에 여는 주소다.
FORBIDDEN_BINDS = frozenset({"0.0.0.0", "::", "[::]", ""})

# SV-1 WebSocket 첫 메시지(auth)를 기다리는 시간(초)
WS_AUTH_TIMEOUT_S = 2.0
# 화면 하나에 쌓아 둘 수 있는 보낼 프레임 수. 넘으면 느린 화면으로 보고 끊는다.
WS_MAX_PENDING = 2000
# 화면에서 오는 터미널 입력 한 번의 최대 길이(글자)
WS_MAX_INPUT_CHARS = 65536
WS_MAX_COLS = 1000
WS_MAX_ROWS = 1000

# IF-24 과목 config에 prompts.fallback이 비어 있을 때 쓰는 기본 문구
DEFAULT_FALLBACK = "AI 응답을 받지 못했습니다. 잠시 뒤 다시 시도해 주세요."

# SV-12 AI 호출에 쓰는 설정 파일 범위. 운영자의 개인 hook이 답에 섞이지 않게 project와 local만 읽는다.
AI_SETTING_SOURCES = "project,local"
# 도구를 끈 claude는 그래도 에이전트처럼 굴 수 있어 시스템 프롬프트를 바꾼다.
# 명령줄 인자로 가므로 한 줄 ASCII로 둔다.
AI_TEXT_ONLY_SYSTEM = (
    "You are a non-interactive text service. You have no tools and no filesystem access. "
    "Never emit tool calls or blocks that imitate tool calls. "
    "Follow the instructions at the start of the user message exactly and reply with the requested content only."
)

# SV-8 트랙 시작 되돌리기 뒤 터미널이 붙기를 기다리는 최대 시간과 확인 간격(초)
VM_READY_WAIT_S = 15.0
VM_READY_POLL_S = 0.05

# ME-11 배경 작업자가 일감을 기다리는 단위(초)
JOBS_POLL_S = 0.2

# 과목 폴더 안의 위치
CONFIG_REL = ("config", "subject.json")
CATALOG_REL = ("config", "catalog.json")
STATE_DIR = "_state"
ARCHIVE_DIR = "_state_archive"
LOCK_FILE = ".lh-server.lock"
