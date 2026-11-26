"""SoT IF-23 오류 코드와 HTTP 상태. 오류 응답을 만드는 곳은 여기 하나다."""
from __future__ import annotations

from typing import Any, Optional

E_AUTH = "E_AUTH"
E_SUBJECT = "E_SUBJECT"
E_STALE = "E_STALE"
E_BUSY = "E_BUSY"
E_PHASE = "E_PHASE"
E_NO_RUN = "E_NO_RUN"
E_BAD_INPUT = "E_BAD_INPUT"
E_VM = "E_VM"
E_INTERNAL = "E_INTERNAL"

HTTP_STATUS: dict[str, int] = {
    E_AUTH: 401,
    E_SUBJECT: 404,
    E_STALE: 409,
    E_BUSY: 409,
    E_PHASE: 409,
    E_NO_RUN: 422,
    E_BAD_INPUT: 422,
    E_VM: 503,
    E_INTERNAL: 500,
}


class ApiError(Exception):
    """처리기 어디서든 던지면 api 계층이 JSON 오류 응답으로 바꾼다."""

    def __init__(self, code: str, detail: str = "", extra: Optional[dict[str, Any]] = None) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.extra = extra or {}

    @property
    def status(self) -> int:
        return HTTP_STATUS[self.code]

    def body(self) -> dict[str, Any]:
        return {"error": self.code, "detail": self.detail, **self.extra}
