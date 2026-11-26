"""환경 변수 읽기 (SoT IF-25, SV-2). 잘못된 값은 서버를 시작하기 전에 거부한다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from .consts import DEFAULT_BIND, DEFAULT_PORT, FORBIDDEN_BINDS, WS_AUTH_TIMEOUT_S

# 키트 폴더 (lh/server/settings.py 에서 두 단계 위)
KIT_ROOT = Path(__file__).resolve().parents[2]


class SettingsError(ValueError):
    """환경 변수가 서버를 시작할 수 없는 값일 때."""


@dataclass(frozen=True)
class Settings:
    subjects: tuple[Path, ...]
    token: str
    bind: str = DEFAULT_BIND
    port: int = DEFAULT_PORT
    static: Optional[Path] = None
    log_dir: Path = KIT_ROOT / "logs"
    ai_fake: Optional[Path] = None
    vm_fake: bool = False
    ws_auth_timeout_s: float = WS_AUTH_TIMEOUT_S

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        raw = env.get("LH_SUBJECTS", "")
        subjects = tuple(Path(p.strip()) for p in raw.split(";") if p.strip())
        if not subjects:
            raise SettingsError("LH_SUBJECTS에 과목 폴더를 하나 이상 적어야 함 (구분자는 세미콜론)")
        token = env.get("LH_TOKEN", "")
        if not token:
            raise SettingsError("LH_TOKEN이 비어 있음")
        bind = env.get("LH_BIND", DEFAULT_BIND).strip()
        if bind in FORBIDDEN_BINDS:
            # SV-2 모든 인터페이스에 여는 주소는 거부한다. 원격 접속은 이 PC의 Tailscale 주소를 지정한다.
            raise SettingsError(f"LH_BIND={bind!r}는 거부됨. 주소 하나를 지정해야 함")
        try:
            port = int(env.get("LH_PORT", str(DEFAULT_PORT)))
        except ValueError as e:
            raise SettingsError("LH_PORT가 정수가 아님") from e
        if not 1 <= port <= 65535:
            raise SettingsError("LH_PORT는 1에서 65535 사이여야 함")
        static = env.get("LH_STATIC", "").strip()
        log_dir = env.get("LH_LOG_DIR", "").strip()
        ai_fake = env.get("LH_AI_FAKE", "").strip()
        return cls(
            subjects=subjects,
            token=token,
            bind=bind,
            port=port,
            static=Path(static) if static else None,
            log_dir=Path(log_dir) if log_dir else KIT_ROOT / "logs",
            ai_fake=Path(ai_fake) if ai_fake else None,
            vm_fake=env.get("LH_VM_FAKE", "") == "1",
        )
