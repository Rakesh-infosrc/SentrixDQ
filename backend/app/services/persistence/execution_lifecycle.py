"""Execution lifecycle states for DQ table runs (Phase 3)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ExecutionLifecycleState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    RULE_EXECUTION_COMPLETED = "RULE_EXECUTION_COMPLETED"
    PERSISTING_RESULTS = "PERSISTING_RESULTS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PersistStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def lifecycle_metadata(
    *,
    state: ExecutionLifecycleState,
    persist_status: PersistStatus | None = None,
    persist_attempt_count: int = 0,
    persist_error: str | None = None,
    persist_completed_at: str | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "execution_lifecycle_state": state.value,
    }
    if persist_status is not None:
        meta["persist_status"] = persist_status.value
    if persist_attempt_count:
        meta["persist_attempt_count"] = persist_attempt_count
    if persist_error:
        meta["persist_error"] = persist_error
    if persist_completed_at:
        meta["persist_completed_at"] = persist_completed_at
    return meta


def transition(
    current: dict[str, Any] | None,
    *,
    state: ExecutionLifecycleState,
    persist_status: PersistStatus | None = None,
    persist_attempt_count: int | None = None,
    persist_error: str | None = None,
    persist_completed: bool = False,
    background_persist_ms: float | None = None,
) -> dict[str, Any]:
    base = dict(current or {})
    base["execution_lifecycle_state"] = state.value
    if persist_status is not None:
        base["persist_status"] = persist_status.value
    if persist_attempt_count is not None:
        base["persist_attempt_count"] = persist_attempt_count
    if persist_error is not None:
        base["persist_error"] = persist_error
    if persist_completed:
        base["persist_completed_at"] = _utc_now_iso()
    if background_persist_ms is not None:
        base["background_persist_ms"] = round(background_persist_ms, 2)
    return base


def merge_lifecycle_into_table_run_metadata(
    table_run: Any,
    lifecycle: dict[str, Any] | None = None,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build Delta table_runs metadata_json payload including lifecycle fields."""
    metadata: dict[str, Any] = dict(extra or {})
    lifecycle_meta = dict(lifecycle or {})
    for key in (
        "execution_lifecycle_state",
        "persist_status",
        "persist_attempt_count",
        "persist_error",
        "persist_completed_at",
        "background_persist_ms",
    ):
        value = lifecycle_meta.get(key)
        if value is None:
            value = getattr(table_run, key, None)
        if value is not None:
            metadata[key] = value
    perf = getattr(table_run, "execution_performance", None)
    if perf is not None:
        metadata["execution_performance"] = perf.model_dump()
    return metadata


def apply_lifecycle_to_table_run(table_run: Any, lifecycle: dict[str, Any]) -> Any:
    """Return a copy of table_run with lifecycle fields synced from metadata."""
    updates: dict[str, Any] = {}
    for key in (
        "execution_lifecycle_state",
        "persist_status",
        "persist_attempt_count",
        "persist_error",
    ):
        if key in lifecycle:
            updates[key] = lifecycle[key]
    if not updates:
        return table_run
    return table_run.model_copy(update=updates)
