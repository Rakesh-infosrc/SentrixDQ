"""Unit tests for async persistence lifecycle (Task 1)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.domain.schemas import TableRunResult
from app.services.persistence.bundle import ExecutionBundle, ExecutionInfo
from app.services.persistence.execution_lifecycle import (
    ExecutionLifecycleState,
    PersistStatus,
    apply_lifecycle_to_table_run,
    merge_lifecycle_into_table_run_metadata,
    transition,
)
from app.services.persistence.persist_worker import _persist_with_retry


def _bundle() -> ExecutionBundle:
    exec_id = uuid4()
    info = ExecutionInfo(
        execution_id=exec_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        run_mode="full",
        run_as="system",
    )
    bundle = ExecutionBundle(
        execution_info=info,
        table_config=MagicMock(table_name="cat.sch.tbl", connection_id="conn-1"),
    )
    bundle.attach_table_run(
        TableRunResult(
            execution_id=exec_id,
            execution_ts=info.execution_ts,
            datasource="databricks",
            table_name="cat.sch.tbl",
            connection_id="conn-1",
            dq_score=100.0,
            rule_results=[],
            execution_lifecycle_state=ExecutionLifecycleState.PERSISTING_RESULTS.value,
            persist_status=PersistStatus.IN_PROGRESS.value,
        )
    )
    bundle.lifecycle_metadata = transition(
        None,
        state=ExecutionLifecycleState.PERSISTING_RESULTS,
        persist_status=PersistStatus.IN_PROGRESS,
    )
    return bundle


def test_transition_completed_sets_timestamp_and_background_ms():
    meta = transition(
        None,
        state=ExecutionLifecycleState.COMPLETED,
        persist_status=PersistStatus.COMPLETED,
        persist_completed=True,
        background_persist_ms=1234.5,
    )
    assert meta["execution_lifecycle_state"] == "COMPLETED"
    assert meta["persist_status"] == "completed"
    assert "persist_completed_at" in meta
    assert meta["background_persist_ms"] == 1234.5


def test_merge_lifecycle_into_table_run_metadata():
    exec_id = uuid4()
    table_run = TableRunResult(
        execution_id=exec_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        dq_score=90.0,
        rule_results=[],
        execution_lifecycle_state="PERSISTING_RESULTS",
        persist_status="in_progress",
    )
    lifecycle = {"execution_lifecycle_state": "COMPLETED", "persist_status": "completed"}
    meta = merge_lifecycle_into_table_run_metadata(table_run, lifecycle)
    assert meta["execution_lifecycle_state"] == "COMPLETED"
    assert meta["persist_status"] == "completed"


def test_apply_lifecycle_to_table_run():
    exec_id = uuid4()
    table_run = TableRunResult(
        execution_id=exec_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        dq_score=90.0,
        rule_results=[],
    )
    updated = apply_lifecycle_to_table_run(
        table_run,
        {
            "execution_lifecycle_state": "COMPLETED",
            "persist_status": "completed",
        },
    )
    assert updated.execution_lifecycle_state == "COMPLETED"
    assert updated.persist_status == "completed"


@patch("app.services.persistence.persist_worker._patch_run_lifecycle_with_retry", return_value=True)
@patch("app.services.persistence.persist_worker.PersistenceWriter")
def test_persist_worker_success_reaches_completed(mock_writer_cls, mock_patch):
    mock_writer_cls.return_value.persist.return_value = None
    bundle = _bundle()

    _persist_with_retry(bundle)

    assert bundle.lifecycle_metadata["execution_lifecycle_state"] == "COMPLETED"
    assert bundle.lifecycle_metadata["persist_status"] == "completed"
    assert bundle.table_run is not None
    assert bundle.table_run.execution_lifecycle_state == "COMPLETED"
    assert bundle.table_run.persist_status == "completed"
    assert "background_persist_ms" in bundle.lifecycle_metadata
    mock_patch.assert_called_once()


@patch("app.services.persistence.persist_worker._patch_run_lifecycle_with_retry", return_value=True)
@patch("app.services.persistence.persist_worker.PersistenceWriter")
def test_persist_worker_failure_reaches_failed(mock_writer_cls, mock_patch):
    mock_writer_cls.return_value.persist.side_effect = RuntimeError("delta write failed")
    bundle = _bundle()

    with patch("app.services.persistence.persist_worker.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(
            dq_persist_retry_max=2,
            dq_persist_retry_base_ms=1,
            dq_spark_result_persist_enabled=False,
        )
        _persist_with_retry(bundle)

    assert bundle.lifecycle_metadata["execution_lifecycle_state"] == "FAILED"
    assert bundle.lifecycle_metadata["persist_status"] == "failed"
    assert "persist_error" in bundle.lifecycle_metadata
    mock_patch.assert_called_once()
