"""Unit tests for execution lifecycle states (Phase 3)."""

from __future__ import annotations

from app.services.persistence.execution_lifecycle import (
    ExecutionLifecycleState,
    PersistStatus,
    transition,
)


def test_lifecycle_transition_merges_fields():
    meta = transition(
        {"execution_lifecycle_state": ExecutionLifecycleState.RUNNING.value},
        state=ExecutionLifecycleState.PERSISTING_RESULTS,
        persist_status=PersistStatus.IN_PROGRESS,
        persist_attempt_count=1,
    )
    assert meta["execution_lifecycle_state"] == "PERSISTING_RESULTS"
    assert meta["persist_status"] == "in_progress"
    assert meta["persist_attempt_count"] == 1


def test_lifecycle_completed_sets_timestamp():
    meta = transition(
        None,
        state=ExecutionLifecycleState.COMPLETED,
        persist_status=PersistStatus.COMPLETED,
        persist_completed=True,
    )
    assert meta["execution_lifecycle_state"] == "COMPLETED"
    assert meta["persist_status"] == "completed"
    assert "persist_completed_at" in meta
