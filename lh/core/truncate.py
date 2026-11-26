"""실행 기록 출력 잘림 (CO-22). 순수 함수다."""
from __future__ import annotations

from .types import RunsConfig

ELLIPSIS = "…"


def truncate_output(text: str, runs: RunsConfig) -> tuple[str, bool]:
    """(잘린 출력, truncated)를 돌려준다.

    1단계 줄마다 line_chars를 넘는 부분을 자른다.
    2단계 줄 수가 head_lines와 tail_lines의 합을 넘으면 가운데를 한 줄로 줄인다.
    3단계 전체가 max_chars를 넘으면 앞에서부터 자른다.
    """
    cut = False
    lines = text.split("\n")

    out_lines: list[str] = []
    for line in lines:
        if len(line) > runs.line_chars:
            out_lines.append(line[: runs.line_chars] + ELLIPSIS)
            cut = True
        else:
            out_lines.append(line)

    if len(out_lines) > runs.head_lines + runs.tail_lines:
        skipped = len(out_lines) - runs.head_lines - runs.tail_lines
        tail = out_lines[len(out_lines) - runs.tail_lines :] if runs.tail_lines else []
        out_lines = out_lines[: runs.head_lines] + [f"… ({skipped}줄 생략) …"] + tail
        cut = True

    result = "\n".join(out_lines)
    if len(result) > runs.max_chars:
        result = result[: runs.max_chars]
        cut = True
    return result, cut
