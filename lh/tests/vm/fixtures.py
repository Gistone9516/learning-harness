"""녹화된 PTY 바이트 열. 셸 통합 신호는 lh-shell.sh가 내는 모양 그대로다."""
from __future__ import annotations

ESC = b"\x1b"
BEL = b"\x07"


def sig(kind: str, rest: str = "") -> bytes:
    body = f"633;{kind}" + (f";{rest}" if rest != "" else "")
    return ESC + b"]" + body.encode("utf-8") + BEL


PROMPT = sig("A") + b"learner@vm:~$ "

# echo hi
SIMPLE = sig("E", "echo hi") + sig("C") + b"hi\r\n" + sig("D", "0") + PROMPT

# 파이프
PIPE = (
    sig("E", "ls | wc -l")
    + sig("C")
    + b"3\r\n"
    + sig("D", "0")
    + PROMPT
)

# 실패 종료
FAIL = (
    sig("E", "cat nofile")
    + sig("C")
    + b"cat: nofile: No such file or directory\r\n"
    + sig("D", "1")
    + PROMPT
)

# 전체화면 프로그램
ALT = (
    sig("E", "less notes.txt")
    + sig("C")
    + ESC + b"[?1049h" + ESC + b"[H" + b"line one\r\nline two\r\n" + ESC + b"[?1049l"
    + sig("D", "0")
    + PROMPT
)

# 명령 문자열의 ; 와 \ 와 줄바꿈은 \xHH로 온다
ESCAPED = (
    sig("E", r'echo "a\x3bb" \x5c \x0ax')
    + sig("C")
    + b"a;b " + bytes([0x5C]) + b"\r\n"
    + sig("D", "0")
    + PROMPT
)

# 한글이 든 명령과 출력
KOREAN = (
    sig("E", "echo 한글 테스트")
    + sig("C")
    + "한글 테스트\r\n".encode("utf-8")
    + sig("D", "0")
    + PROMPT
)

# 색 제어 문자가 든 출력은 화면에는 남고 기록에서는 지워진다
COLORED = (
    sig("E", "ls --color")
    + sig("C")
    + ESC + b"[01;34mdir" + ESC + b"[0m  file\r\n"
    + sig("D", "0")
    + PROMPT
)

# NUL이 섞인 출력
WITH_NUL = sig("E", "printf x") + sig("C") + b"a\x00b\r\n" + sig("D", "0") + PROMPT

# 끝 신호가 없이 다음 명령이 시작된다
LOST_D = (
    sig("E", "first") + sig("C") + b"one\r\n"
    + sig("E", "second") + sig("C") + b"two\r\n" + sig("D", "0")
)

ALL_INTEGRATED = [SIMPLE, PIPE, FAIL, ALT, ESCAPED, KOREAN, COLORED, WITH_NUL, LOST_D]
