"""앱 조립 (server.md 1절). 의존을 한곳에서 만들어 처리기들에 나눠 준다."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Callable, Optional

from aiohttp import web

from lh.core.types import SubjectConfig
from lh.memory.embed import SharedEmbedder, shared
from lh.memory.writer import RETRY_DELAY_SECONDS, Writer, WriterTarget

from . import ws as ws_module
from .ai import AiBackend, ClaudeCli
from .api import add_routes, error_middleware
from .auth import TOKEN_KEY, auth_middleware
from .context import CTX_KEY, ServerContext
from .fake import ScriptedAi
from .jobs import BackgroundAi, BackgroundJobs
from .registry import SubjectLocked, load_subjects, open_subject
from .settings import Settings
from .subject import SubjectRuntime
from .turn import Engine, now_iso
from .vmwire import VmFactory, fake_vm_factory, real_vm_factory

log = logging.getLogger("lh.server.app")


class NoSubjects(RuntimeError):
    """등록된 과목이 하나도 없어 시작하지 않을 때 (SV-16)."""


@dataclass
class AppDeps:
    """바깥 세계와 닿는 부분. 시험은 가짜로 바꿔 끼운다."""

    ai: AiBackend
    vm_factory: VmFactory
    embedder: SharedEmbedder
    clock: Callable[[], str] = now_iso
    retry_delay_s: float = RETRY_DELAY_SECONDS


def default_deps(settings: Settings) -> AppDeps:
    """LH_AI_FAKE와 LH_VM_FAKE가 있으면 가짜를, 없으면 운영 구현을 쓴다."""
    ai: AiBackend = ScriptedAi.from_dir(settings.ai_fake) if settings.ai_fake else ClaudeCli()
    vm_factory = fake_vm_factory() if settings.vm_fake else real_vm_factory()
    return AppDeps(ai=ai, vm_factory=vm_factory, embedder=shared())


def build_app(settings: Settings, deps: Optional[AppDeps] = None) -> web.Application:
    """과목 config를 읽어 등록 가능 여부를 정한다. 하나도 없으면 NoSubjects (SV-16)."""
    loaded, rejected = load_subjects(settings.subjects)
    for r in rejected:
        log.error("과목 등록 거부: %s (%s)", r.folder, r.reason)
    if not loaded:
        raise NoSubjects("등록된 과목이 하나도 없음")
    deps = deps or default_deps(settings)

    app = web.Application(middlewares=[error_middleware, auth_middleware])
    app[TOKEN_KEY] = settings.token
    runtimes: dict[str, SubjectRuntime] = {}

    def cfg_of(subject: str) -> SubjectConfig:
        return runtimes[subject].cfg

    def target_of(subject: str) -> WriterTarget:
        sub = runtimes[subject]
        return WriterTarget(
            paths=sub.paths,
            cfg=sub.cfg,
            store=sub.store,
            mark_dirty=sub.scheduler.mark,
            metrics=sub.metrics.write,
        )

    bg_ai = BackgroundAi(deps.ai, cfg_of)
    writer = Writer(bg_ai, target_of, retry_delay=deps.retry_delay_s)
    jobs = BackgroundJobs(writer, bg_ai)
    engine = Engine(deps.ai, writer.enqueue, deps.clock)
    ctx = ServerContext(settings=settings, engine=engine, jobs=jobs, subjects=runtimes, rejected=list(rejected))
    app[CTX_KEY] = ctx

    async def on_startup(_app: web.Application) -> None:
        for item in loaded:
            try:
                runtimes[item.id] = await open_subject(
                    item,
                    embedder=deps.embedder,
                    vm_factory=deps.vm_factory,
                    on_rebuilt=writer.enqueue_rebuilt,
                )
            except SubjectLocked as e:
                log.error("과목 등록 거부: %s (%s)", item.folder, e)
        if not runtimes:
            raise NoSubjects("등록된 과목이 하나도 없음")
        jobs.start()
        log.info("과목 %d개 등록: %s", len(runtimes), ", ".join(runtimes))

    async def on_cleanup(_app: web.Application) -> None:
        for sub in runtimes.values():
            await sub.close()
            if sub.lock_file is not None:
                sub.lock_file.release()
        await asyncio.to_thread(jobs.stop)

    app.on_startup.append(on_startup)
    app.on_shutdown.append(ws_module.close_all)
    app.on_cleanup.append(on_cleanup)
    app.router.add_get("/api/s/{id}/ws", ws_module.ws_handler)
    add_routes(app, settings.static)
    return app
