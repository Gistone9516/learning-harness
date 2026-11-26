"""처리기들이 요청마다 꺼내 쓰는 서버 전역 묶음."""
from __future__ import annotations

from dataclasses import dataclass, field

from aiohttp import web

from .jobs import BackgroundJobs
from .registry import Rejection
from .settings import Settings
from .subject import SubjectRuntime
from .turn import Engine


@dataclass
class ServerContext:
    settings: Settings
    engine: Engine
    jobs: BackgroundJobs
    subjects: dict[str, SubjectRuntime] = field(default_factory=dict)
    rejected: list[Rejection] = field(default_factory=list)


CTX_KEY: "web.AppKey[ServerContext]" = web.AppKey("lh_ctx", ServerContext)
