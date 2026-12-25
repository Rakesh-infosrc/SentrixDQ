"""Background persistence worker with retry (Phase 3)."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.core.config import get_settings
from app.services.persistence.bundle import ExecutionBundle
from app.services.persistence.execution_lifecycle import (
    ExecutionLifecycleState,
    PersistStatus,
    apply_lifecycle_to_table_run,
    transition,
)
from app.services.persistence.writer import PersistenceWriter

logger = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()
_PATCH_RETRY_ATTEMPTS = 3


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dq-persist")
        return _executor


def _patch_run_lifecycle_with_retry(
    bundle: ExecutionBundle,
    lifecycle: dict[str, Any],
) -> bool:
    if not lifecycle:
        return False
    info = bundle.execution_info
    try:
        from app.providers.databricks.results_repository import DatabricksResultsRepository

        repo = DatabricksResultsRepository.for_connection(
            info.connection_id,
            info.datasource,
            table_name=info.table_name,
        )
    except Exception as exc:
        logger.warning("[DQ_PERSIST_ASYNC] lifecycle patch unavailable: %s", exc)
        return False

    exec_id = str(info.execution_id)
    for attempt in range(1, _PATCH_RETRY_ATTEMPTS + 1):
        try:
            repo.patch_run_lifecycle(exec_id, lifecycle)
            logger.info(
                "[DQ_PERSIST_ASYNC] lifecycle patched execution_id=%s state=%s attempt=%d",
                exec_id,
                lifecycle.get("execution_lifecycle_state"),
                attempt,
            )
            return True
        except Exception as exc:
            logger.warning(
                "[DQ_PERSIST_ASYNC] lifecycle patch attempt %d/%d failed execution_id=%s: %s",
                attempt,
                _PATCH_RETRY_ATTEMPTS,
                exec_id,
                exc,
            )
            if attempt < _PATCH_RETRY_ATTEMPTS:
                time.sleep(0.25 * attempt)
    return False


def _update_lifecycle(
    bundle: ExecutionBundle,
    *,
    state: ExecutionLifecycleState,
    persist_status: PersistStatus | None = None,
    persist_attempt_count: int | None = None,
    persist_error: str | None = None,
    persist_completed: bool = False,
    background_persist_ms: float | None = None,
    patch_delta: bool = False,
) -> None:
    bundle.lifecycle_metadata = transition(
        getattr(bundle, "lifecycle_metadata", None),
        state=state,
        persist_status=persist_status,
        persist_attempt_count=persist_attempt_count,
        persist_error=persist_error,
        persist_completed=persist_completed,
        background_persist_ms=background_persist_ms,
    )
    if bundle.table_run is not None:
        bundle.table_run = apply_lifecycle_to_table_run(bundle.table_run, bundle.lifecycle_metadata)
    if patch_delta:
        _patch_run_lifecycle_with_retry(bundle, bundle.lifecycle_metadata)


def _persist_with_retry(bundle: ExecutionBundle) -> None:
    settings = get_settings()
    max_attempts = int(getattr(settings, "dq_persist_retry_max", 3))
    base_ms = int(getattr(settings, "dq_persist_retry_base_ms", 500))
    exec_id = str(bundle.execution_info.execution_id)
    persist_started = time.perf_counter()

    _update_lifecycle(
        bundle,
        state=ExecutionLifecycleState.PERSISTING_RESULTS,
        persist_status=PersistStatus.IN_PROGRESS,
        persist_attempt_count=0,
    )

    last_error: str | None = None
    for attempt in range(1, max_attempts + 1):
        _update_lifecycle(
            bundle,
            state=ExecutionLifecycleState.PERSISTING_RESULTS,
            persist_status=PersistStatus.IN_PROGRESS,
            persist_attempt_count=attempt,
        )
        try:
            logger.info(
                "[DQ_PERSIST_ASYNC] attempt=%d/%d execution_id=%s",
                attempt,
                max_attempts,
                exec_id,
            )
            if getattr(settings, "dq_spark_result_persist_enabled", False):
                from app.providers.databricks.spark_delta_writer import SparkDeltaWriter

                SparkDeltaWriter().persist(bundle)
            else:
                PersistenceWriter().persist(bundle)
            background_persist_ms = (time.perf_counter() - persist_started) * 1000.0
            _update_lifecycle(
                bundle,
                state=ExecutionLifecycleState.COMPLETED,
                persist_status=PersistStatus.COMPLETED,
                persist_attempt_count=attempt,
                persist_completed=True,
                background_persist_ms=background_persist_ms,
                patch_delta=True,
            )
            logger.info(
                "[DQ_PERSIST_ASYNC] completed execution_id=%s background_persist_ms=%.2f",
                exec_id,
                background_persist_ms,
            )
            return
        except Exception as exc:
            last_error = str(exc)
            logger.warning(
                "[DQ_PERSIST_ASYNC] attempt %d failed execution_id=%s: %s",
                attempt,
                exec_id,
                exc,
            )
            if attempt < max_attempts:
                time.sleep((base_ms * (2 ** (attempt - 1))) / 1000.0)

    background_persist_ms = (time.perf_counter() - persist_started) * 1000.0
    _update_lifecycle(
        bundle,
        state=ExecutionLifecycleState.FAILED,
        persist_status=PersistStatus.FAILED,
        persist_attempt_count=max_attempts,
        persist_error=last_error,
        background_persist_ms=background_persist_ms,
        patch_delta=True,
    )
    logger.error(
        "[DQ_PERSIST_ASYNC] exhausted retries execution_id=%s error=%s",
        exec_id,
        last_error,
    )


def enqueue_persist(bundle: ExecutionBundle) -> None:
    """Schedule async persistence on a background thread."""
    _get_executor().submit(_persist_with_retry, bundle)


def shutdown_persist_worker() -> None:
    global _executor
    with _executor_lock:
        if _executor is not None:
            _executor.shutdown(wait=False, cancel_futures=True)
            _executor = None
