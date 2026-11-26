"""python -m lh.server. 환경 변수를 읽어 서버를 시작한다 (SoT IF-25)."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from typing import Mapping, Optional, Sequence

from aiohttp import web

from .app import NoSubjects, build_app
from .settings import Settings, SettingsError

log = logging.getLogger("lh.server")


def configure_logging(settings: Settings) -> None:
    """표준 logging. 파일은 LH_LOG_DIR(기본 키트 logs/)에 둔다 (SV-14)."""
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                settings.log_dir / "lh-server.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"
            )
        )
    except OSError as e:
        print(f"로그 폴더를 만들 수 없어 콘솔에만 남김: {e}", file=sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
        force=True,
    )


def main(argv: Optional[Sequence[str]] = None, env: Optional[Mapping[str, str]] = None) -> int:
    try:
        settings = Settings.from_env(env if env is not None else os.environ)
    except SettingsError as e:
        print(f"시작하지 않음: {e}", file=sys.stderr)
        return 2
    configure_logging(settings)
    try:
        app = build_app(settings)
    except NoSubjects as e:
        log.error("시작하지 않음: %s", e)
        return 3
    web.run_app(app, host=settings.bind, port=settings.port, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
