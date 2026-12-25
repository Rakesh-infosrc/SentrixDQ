"""Unit tests for ExecutionBundle collection."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.domain.history_models import HistoryStatus, LaunchType, RuleRunHistoryEntry
from app.domain.models import DatasourceType, ExecutionEngine, Severity, TableConfig
from app.domain.schemas import RuleResult
from app.services.persistence.bundle import ExecutionBundle, ExecutionInfo, FailedSampleBatch
from app.services.results.rule_results_store import RuleExecutionResult


def _table_config() -> TableConfig:
    return TableConfig(
        datasource=DatasourceType.databricks,
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        execution_engine=ExecutionEngine.sql,
        rules=[],
    )


def test_bundle_collects_running_and_final_events():
    execution_id = uuid4()
    info = ExecutionInfo(
        execution_id=execution_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        run_mode="full",
        run_as="system",
    )
    bundle = ExecutionBundle(execution_info=info, table_config=_table_config())

    running = RuleRunHistoryEntry(
        run_id=str(execution_id),
        rule_id="R-1",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        status=HistoryStatus.RUNNING,
        launch_type=LaunchType.MANUAL,
        warehouse_type="databricks",
    )
    bundle.record_running_event(running)
    assert len(bundle.history_entries) == 1
    assert bundle.history_entries[0].status == HistoryStatus.RUNNING

    final = running.model_copy(
        update={"status": HistoryStatus.SUCCESS, "end_time": datetime.now(timezone.utc)}
    )
    bundle.record_final_event(final)
    assert len(bundle.history_entries) == 2


def test_bundle_skips_running_when_flag_set():
    info = ExecutionInfo(
        execution_id=uuid4(),
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        run_mode="full",
        run_as="system",
        skip_running_history=True,
    )
    bundle = ExecutionBundle(execution_info=info, table_config=_table_config())
    running = RuleRunHistoryEntry(
        run_id="run-1",
        rule_id="R-1",
        table_name="cat.sch.tbl",
        status=HistoryStatus.RUNNING,
    )
    bundle.record_running_event(running)
    assert bundle.history_entries == []


def test_bundle_records_rule_result_and_failed_samples():
    execution_id = uuid4()
    info = ExecutionInfo(
        execution_id=execution_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        run_mode="full",
        run_as="system",
    )
    bundle = ExecutionBundle(execution_info=info, table_config=_table_config())
    rule_result = RuleResult(rule_id="R-1", status="FAIL", unexpected_count=1, total_count=10)
    exec_result = RuleExecutionResult(
        execution_id=execution_id,
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        rule_id="R-1",
        expectation="expect_column_values_to_not_be_null",
        status="FAIL",
    )
    bundle.record_rule_result(rule_result, exec_result)
    bundle.record_failed_samples(
        FailedSampleBatch(
            execution_id=str(execution_id),
            rule_id="R-1",
            table_name="cat.sch.tbl",
            rows=[{"col": "bad"}],
            artifact_uri="s3://bucket/sample.json",
        )
    )
    assert len(bundle.rule_execution_results) == 1
    assert len(bundle.failed_samples) == 1
    assert bundle.result_write_count == 1
