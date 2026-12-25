"""Unit tests for bulk Delta persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.domain.history_models import HistoryStatus, LaunchType, RuleRunHistoryEntry
from app.domain.models import DatasourceType, ExecutionEngine, TableConfig
from app.providers.databricks.connection_runtime import ConnectionRuntime
from app.providers.databricks.results_repository import DatabricksResultsRepository
from app.services.persistence.bundle import ExecutionBundle, ExecutionInfo, FailedSampleBatch
from app.services.persistence.writer import PersistenceWriter
from app.services.results.rule_results_store import RuleExecutionResult


class FakeSqlClient:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple | None]] = []

    def execute(self, statement: str, parameters=None) -> None:
        self.statements.append((statement, tuple(parameters) if parameters is not None else None))

    def fetch_all(self, statement: str, parameters=None) -> list[dict]:
        self.statements.append((statement, tuple(parameters) if parameters is not None else None))
        return []

    def fetch_one(self, statement: str, parameters=None) -> dict | None:
        return None


@pytest.fixture
def runtime() -> ConnectionRuntime:
    return ConnectionRuntime(
        connection_id="conn-1",
        datasource="databricks",
        catalog_name="dq_customer_prod",
        client=FakeSqlClient(),  # type: ignore[arg-type]
    )


def _table_config() -> TableConfig:
    return TableConfig(
        datasource=DatasourceType.databricks,
        table_name="workspace.live_data.tbl",
        connection_id="conn-1",
        execution_engine=ExecutionEngine.sql,
        rules=[],
    )


def test_save_rule_results_bulk_uses_delete_then_multi_insert(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    execution_id = str(uuid4())
    results = [
        SimpleNamespace(
            execution_id=execution_id,
            datasource="databricks",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            rule_id=f"R-{i}",
            expectation="expect_column_values_to_not_be_null",
            status="PASS",
            unexpected_count=0,
            total_count=10,
            execution_ts=datetime.now(timezone.utc),
            execution_duration_ms=5.0,
            expected_value=None,
            actual_value=None,
            sample_failed_rows_uri=None,
            details_json={},
            explanation=None,
        )
        for i in range(3)
    ]
    count = repo.save_rule_results_bulk(results)
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    deletes = [s for s, _ in client.statements if "DELETE FROM" in s and "rule_results" in s]
    inserts = [s for s, _ in client.statements if "INSERT INTO" in s and "rule_results" in s]
    assert count == 3
    assert len(deletes) == 1
    assert len(inserts) == 1
    assert "VALUES (?, ?, ?" in inserts[0] or "VALUES (?" in inserts[0]


def test_save_execution_events_bulk_single_insert(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    entries = [
        RuleRunHistoryEntry(
            run_id="run-1",
            rule_id="R-1",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            launch_type=LaunchType.MANUAL,
            status=HistoryStatus.RUNNING,
            warehouse_type="databricks",
        ),
        RuleRunHistoryEntry(
            run_id="run-1",
            rule_id="R-1",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            launch_type=LaunchType.MANUAL,
            status=HistoryStatus.SUCCESS,
            warehouse_type="databricks",
            end_time=datetime.now(timezone.utc),
        ),
    ]
    count = repo.save_execution_events_bulk(entries)
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    inserts = [s for s, _ in client.statements if "INSERT INTO" in s and "execution_events" in s]
    assert count == 2
    assert len(inserts) == 1


def test_persistence_writer_bulk_path(monkeypatch, runtime: ConnectionRuntime):
    execution_id = uuid4()
    info = ExecutionInfo(
        execution_id=execution_id,
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="workspace.live_data.tbl",
        connection_id="conn-1",
        run_mode="full",
        run_as="system",
    )
    bundle = ExecutionBundle(execution_info=info, table_config=_table_config())
    bundle.record_final_event(
        RuleRunHistoryEntry(
            run_id=str(execution_id),
            rule_id="R-1",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            status=HistoryStatus.SUCCESS,
        )
    )
    from app.domain.schemas import RuleResult, TableRunResult

    bundle.record_rule_result(
        RuleResult(rule_id="R-1", status="PASS"),
        RuleExecutionResult(
            execution_id=execution_id,
            datasource="databricks",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            rule_id="R-1",
            expectation="expect_column_values_to_not_be_null",
            status="PASS",
        ),
    )
    bundle.attach_table_run(
        TableRunResult(
            execution_id=execution_id,
            execution_ts=info.execution_ts,
            datasource="databricks",
            table_name="workspace.live_data.tbl",
            connection_id="conn-1",
            dq_score=100.0,
            rule_results=[],
            table_score=100.0,
            metric_scores={},
            severity_scores={},
            score_denominators={},
        )
    )

    calls: list[str] = []

    class FakeRepo:
        def save_rule_results_bulk(self, results):
            calls.append("rule_results")
            return len(results)

        def save_execution_events_bulk(self, entries):
            calls.append("events")
            return len(entries)

        def save_failed_samples_bulk(self, batches):
            calls.append("samples")
            return 0

    monkeypatch.setattr(
        "app.providers.databricks.results_repository.DatabricksResultsRepository.for_connection",
        lambda *a, **k: FakeRepo(),
    )
    monkeypatch.setattr(
        "app.services.persistence.writer.persist_rule_metadata",
        lambda *a, **k: calls.append("metadata"),
    )
    monkeypatch.setattr(
        "app.services.persistence.writer.PersistenceWriter._write_table_run",
        lambda self, result: calls.append("table_run"),
    )
    from app.services.persistence import writer as writer_mod

    monkeypatch.setattr(
        writer_mod,
        "get_settings",
        lambda: SimpleNamespace(dq_bulk_persist_enabled=True, platform="databricks"),
    )

    PersistenceWriter().persist(bundle)
    assert calls == ["rule_results", "events", "metadata", "table_run"]
