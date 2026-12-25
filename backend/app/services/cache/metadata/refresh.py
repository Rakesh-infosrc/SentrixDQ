"""Background refresh executor with queue, retry, cooldown, and single-flight."""

from __future__ import annotations

import logging
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from app.services.cache.metadata.service import MetadataCacheService

logger = logging.getLogger(__name__)


@dataclass
class _RefreshJob:
    key: str
    namespace: str
    loader: Callable[[], Any]
    started_version: int
    retry_count: int = 0


class BackgroundRefreshExecutor:
    def __init__(
        self,
        service: MetadataCacheService,
        *,
        max_workers: int = 4,
        timeout_sec: float = 60.0,
        retry_seconds: float = 30.0,
        max_retries: int = 3,
        queue_maxsize: int = 500,
    ) -> None:
        self._service = service
        self._timeout_sec = timeout_sec
        self._retry_seconds = retry_seconds
        self._max_retries = max_retries
        self._lock = threading.Lock()
        self._inflight: set[str] = set()
        self._cooldown_until: dict[str, float] = {}
        self._queue: queue.Queue[_RefreshJob | None] = queue.Queue(maxsize=queue_maxsize)
        self._executor = ThreadPoolExecutor(max_workers=max(1, max_workers), thread_name_prefix="meta-cache-refresh")
        self._worker_thread = threading.Thread(target=self._dispatch_loop, daemon=True, name="meta-cache-dispatch")
        self._worker_thread.start()

    def queue_length(self) -> int:
        return self._queue.qsize()

    def is_inflight(self, key: str) -> bool:
        with self._lock:
            return key in self._inflight

    def schedule(
        self,
        key: str,
        *,
        namespace: str,
        loader: Callable[[], Any],
        started_version: int,
    ) -> bool:
        now = time.monotonic()
        with self._lock:
            if key in self._inflight:
                return False
            cooldown = self._cooldown_until.get(key, 0.0)
            if now < cooldown:
                return False
            self._inflight.add(key)
        try:
            self._queue.put_nowait(
                _RefreshJob(
                    key=key,
                    namespace=namespace,
                    loader=loader,
                    started_version=started_version,
                )
            )
            return True
        except queue.Full:
            with self._lock:
                self._inflight.discard(key)
            logger.warning("[metadata_cache_refresh] queue full; skipping key=%s", key)
            return False

    def shutdown(self) -> None:
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _dispatch_loop(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                break
            self._executor.submit(self._run_refresh, job)

    def _run_refresh(self, job: _RefreshJob) -> None:
        started = time.perf_counter()
        namespace = job.namespace
        try:
            value = job.loader()
            duration_ms = (time.perf_counter() - started) * 1000
            applied = self._service.apply_refresh_result(
                job.key,
                value,
                namespace=namespace,
                started_version=job.started_version,
            )
            if applied:
                self._service.record_refresh_success(namespace, duration_ms)
                logger.info(
                    "[metadata_cache_refresh] success key=%s namespace=%s duration_ms=%.1f",
                    job.key,
                    namespace,
                    duration_ms,
                )
            else:
                logger.debug(
                    "[metadata_cache_refresh] discarded stale refresh key=%s version=%s",
                    job.key,
                    job.started_version,
                )
        except Exception as exc:
            self._service.record_refresh_failure(namespace)
            logger.warning(
                "[metadata_cache_refresh] failed key=%s namespace=%s error=%s",
                job.key,
                namespace,
                exc,
            )
            self._maybe_retry(job)
        finally:
            with self._lock:
                self._inflight.discard(job.key)

    def _maybe_retry(self, job: _RefreshJob) -> None:
        if job.retry_count >= self._max_retries:
            return
        with self._lock:
            self._cooldown_until[job.key] = time.monotonic() + self._retry_seconds
        retry_job = _RefreshJob(
            key=job.key,
            namespace=job.namespace,
            loader=job.loader,
            started_version=job.started_version,
            retry_count=job.retry_count + 1,
        )

        def _delayed_retry() -> None:
            time.sleep(self._retry_seconds)
            with self._lock:
                if retry_job.key in self._inflight:
                    return
                self._inflight.add(retry_job.key)
            try:
                self._queue.put_nowait(retry_job)
            except queue.Full:
                with self._lock:
                    self._inflight.discard(retry_job.key)

        threading.Thread(target=_delayed_retry, daemon=True).start()
