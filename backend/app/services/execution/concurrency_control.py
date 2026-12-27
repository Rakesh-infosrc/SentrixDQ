"""
Execution concurrency controls and bounded async execution pool (Phase 9).
Author: Bijjam Rakesh Reddy | Powered by Info Services (https://www.infoservices.com/)
"""

from __future__ import annotations

import concurrent.futures
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator


class ConcurrencyLimitExceeded(RuntimeError):
    """Raised when global or per-table concurrent execution capacity is exhausted."""

    def __init__(self, message: str, *, scope: str, retry_after_seconds: int = 5) -> None:
        super().__init__(message)
        self.scope = scope
        self.retry_after_seconds = retry_after_seconds


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int = 64) -> int:
    try:
        val = int(os.getenv(name, str(default)))
    except Exception:
        val = default
    return max(minimum, min(val, maximum))


def _env_float(name: str, default: float, *, minimum: float = 0.0, maximum: float = 60.0) -> float:
    try:
        val = float(os.getenv(name, str(default)))
    except Exception:
        val = default
    return max(minimum, min(val, maximum))


class ExecutionConcurrencyController:
    """
    Bounded concurrency guard across synchronous and asynchronous DQ table/rule runs.

    Enforces:
    - Global max concurrent executions (``DQ_MAX_CONCURRENT_EXECUTIONS``, default 6)
    - Per-table max concurrent executions (``DQ_MAX_CONCURRENT_PER_TABLE``, default 2)
    - Bounded ThreadPoolExecutor for ``POST /api/execute/table/async`` jobs
    """

    def __init__(
        self,
        *,
        max_concurrent: int | None = None,
        max_per_table: int | None = None,
        acquire_timeout_sec: float | None = None,
    ) -> None:
        self._max_concurrent = max_concurrent or _env_int("DQ_MAX_CONCURRENT_EXECUTIONS", 6)
        self._max_per_table = max_per_table or _env_int("DQ_MAX_CONCURRENT_PER_TABLE", 2)
        self._acquire_timeout_sec = (
            acquire_timeout_sec
            if acquire_timeout_sec is not None
            else _env_float("DQ_EXECUTION_ACQUIRE_TIMEOUT_SEC", 5.0)
        )
        self._cond = threading.Condition()
        self._active_total = 0
        self._active_by_table: dict[str, int] = {}
        self._total_accepted = 0
        self._total_rejected = 0
        self._total_completed = 0
        self._total_failed = 0
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self._max_concurrent,
            thread_name_prefix="dq_async_exec",
        )

    def _table_key(self, datasource: str, table_name: str) -> str:
        return f"{(datasource or '').strip().lower()}:{(table_name or '').strip().lower()}"

    def configure(
        self,
        *,
        max_concurrent: int | None = None,
        max_per_table: int | None = None,
        acquire_timeout_sec: float | None = None,
    ) -> None:
        with self._cond:
            if max_concurrent is not None:
                self._max_concurrent = max(1, int(max_concurrent))
            if max_per_table is not None:
                self._max_per_table = max(1, int(max_per_table))
            if acquire_timeout_sec is not None:
                self._acquire_timeout_sec = max(0.0, float(acquire_timeout_sec))
            self._cond.notify_all()

    @contextmanager
    def execution_slot(self, datasource: str, table_name: str) -> Iterator[None]:
        tkey = self._table_key(datasource, table_name)
        deadline = time.monotonic() + self._acquire_timeout_sec

        with self._cond:
            while True:
                per_tbl = self._active_by_table.get(tkey, 0)
                if self._active_total < self._max_concurrent and per_tbl < self._max_per_table:
                    self._active_total += 1
                    self._active_by_table[tkey] = per_tbl + 1
                    self._total_accepted += 1
                    break

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._total_rejected += 1
                    scope = "table" if per_tbl >= self._max_per_table else "global"
                    raise ConcurrencyLimitExceeded(
                        f"Execution capacity reached ({scope} limit: "
                        f"active={self._active_total}/{self._max_concurrent}, "
                        f"table={per_tbl}/{self._max_per_table}). Please retry shortly.",
                        scope=scope,
                        retry_after_seconds=5,
                    )
                self._cond.wait(timeout=min(remaining, 0.25))

        ok = False
        try:
            yield
            ok = True
        finally:
            with self._cond:
                self._active_total = max(0, self._active_total - 1)
                cur = self._active_by_table.get(tkey, 0)
                if cur <= 1:
                    self._active_by_table.pop(tkey, None)
                else:
                    self._active_by_table[tkey] = cur - 1
                if ok:
                    self._total_completed += 1
                else:
                    self._total_failed += 1
                self._cond.notify_all()

    def submit_async_execution(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> concurrent.futures.Future:
        return self._executor.submit(fn, *args, **kwargs)

    def stats(self) -> dict[str, Any]:
        with self._cond:
            return {
                "max_concurrent_executions": self._max_concurrent,
                "max_concurrent_per_table": self._max_per_table,
                "acquire_timeout_sec": self._acquire_timeout_sec,
                "active_executions": self._active_total,
                "active_tables": dict(self._active_by_table),
                "total_accepted": self._total_accepted,
                "total_rejected": self._total_rejected,
                "total_completed": self._total_completed,
                "total_failed": self._total_failed,
            }


_CONTROLLER = ExecutionConcurrencyController()


def get_concurrency_controller() -> ExecutionConcurrencyController:
    return _CONTROLLER
