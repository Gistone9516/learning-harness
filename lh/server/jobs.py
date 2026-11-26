"""배경 작업 대기열 (ME-8, ME-11, SV-13). 작업자는 서버 전체에서 하나다.

카드 기록 작업은 AI를 부르므로 대화 턴과 겹치지 않게 별도 스레드 하나가 차례로 처리한다.
대기열 자체와 재시도는 memory.writer가 맡고, 여기는 그것을 돌리는 스레드와 AI 호출 다리를 둔다.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Callable, Optional

from lh.core.types import SubjectConfig
from lh.memory.writer import Job, Writer

from .ai import AiBackend
from .consts import JOBS_POLL_S

log = logging.getLogger("lh.server.jobs")


class BackgroundAi:
    """writer가 부르는 동기 ai_call(role, prompt)을 AI 포트의 비동기 호출로 이어 준다.

    작업자 스레드에서만 불린다. 스레드마다 자기 이벤트 루프를 하나 갖는다.
    어느 과목의 모델 설정을 쓸지는 작업자가 일을 시작할 때 current로 알려 준다.
    """

    def __init__(self, ai: AiBackend, cfg_of: Callable[[str], SubjectConfig]) -> None:
        self._ai = ai
        self._cfg_of = cfg_of
        self.current: Optional[str] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def __call__(self, role: str, prompt: str) -> str:
        if self.current is None:
            raise RuntimeError("배경 AI 호출은 작업 안에서만 부를 수 있음")
        cfg = self._cfg_of(self.current).ai
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
        reply = self._loop.run_until_complete(
            self._ai.call(
                role,
                prompt,
                model=cfg.model_background,
                effort=cfg.effort_background,
                timeout_s=cfg.timeout_s,
            )
        )
        if not reply.ok:
            raise RuntimeError(f"AI 호출 실패: {reply.error}")
        return reply.text

    def close(self) -> None:
        if self._loop is not None:
            self._loop.close()
            self._loop = None


class BackgroundJobs:
    def __init__(self, writer: Writer, bg_ai: BackgroundAi) -> None:
        self.writer = writer
        self._bg = bg_ai
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._active = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="lh-jobs", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """남은 일감은 버린다. 카드 머리 필드는 턴마다 이미 맞춰져 있고 gist는 다음 시작 때 다시 대기열에 든다."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        self._bg.close()

    def idle(self) -> bool:
        with self._lock:
            return self.writer.pending() == 0 and not self._active

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                job = self.writer.next_job(timeout=JOBS_POLL_S)
                self._active = job is not None
            if job is None:
                continue
            try:
                self._run(job)
            finally:
                with self._lock:
                    self._active = False

    def _run(self, job: Job) -> None:
        self._bg.current = job.subject
        try:
            self.writer.process(job)
        except Exception:
            log.exception("배경 작업이 예외로 끝남: %s", job)
        finally:
            self._bg.current = None
