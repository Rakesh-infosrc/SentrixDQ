"""Unit tests for connection-scoped Databricks results persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.domain.history_models import HistoryStatus, LaunchType, RuleRunHistoryEntry
from app.providers.databricks.connection_runtime import ConnectionRuntime, parse_table_fqn
from app.providers.databricks.results_repository import DatabricksResultsRepository


class FakeSqlClient:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple | None]] = []
        self.rows: dict[str, list[dict]] = {}

    def execute(self, statement: str, parameters=None) -> None:
        self.statements.append((statement, tuple(parameters) if parameters is not None else None))

    def fetch_all(self, statement: str, parameters=None) -> list[dict]:
        self.statements.append((statement, tuple(parameters) if parameters is not None else None))
        if "execution_events" in statement:
            rows = list(self.rows.get("execution_events", []))
            params = tuple(parameters) if parameters is not None else ()
            if "rule_id" in statement and len(params) >= 2:
                run_id, rule_id = params[0], params[1]
                rows = [r for r in rows if r.get("run_id") == run_id and r.get("rule_id") == rule_id]
            elif len(params) == 1:
                run_id = params[0]
                rows = [r for r in rows if r.get("run_id") == run_id]
            return rows
        if "rule_results" in statement and "ORDER BY" in statement:
            rows = list(self.rows.get("rule_results", []))
            params = tuple(parameters) if parameters is not None else ()
            if "rule_id" in statement and len(params) >= 2:
                execution_id, rule_id = params[0], params[1]
                rows = [
                    r for r in rows
                    if r.get("execution_id") == execution_id and r.get("rule_id") == rule_id
                ]
            elif len(params) == 1:
                execution_id = params[0]
                rows = [r for r in rows if r.get("execution_id") == execution_id]
            return rows
        if "table_runs" in statement:
            return list(self.rows.get("table_runs", []))
        if "table_summaries" in statement:
            return list(self.rows.get("table_summaries", []))
        return []

    def fetch_one(self, statement: str, parameters=None) -> dict | None:
        rows = self.fetch_all(statement, parameters)
        return rows[0] if rows else None


@pytest.fixture
def runtime() -> ConnectionRuntime:
    return ConnectionRuntime(
        connection_id="conn-1",
        datasource="databricks",
        catalog_name="dq_customer_prod",
        client=FakeSqlClient(),  # type: ignore[arg-type]
    )


def test_parse_table_fqn_splits_catalog_schema_table():
    assert parse_table_fqn("workspace.live_data.ott_movie_ratings") == (
        "workspace",
        "live_data",
        "ott_movie_ratings",
    )


def test_save_rule_result_writes_to_rule_results_table(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    execution_id = str(uuid4())
    result = SimpleNamespace(
        execution_id=execution_id,
        datasource="databricks",
        table_name="workspace.live_data.ott_movie_ratings",
        connection_id="conn-1",
        rule_id="R-1",
        expectation="expect_column_values_to_not_be_null",
        status="PASS",
        unexpected_count=0,
        total_count=100,
        execution_ts=datetime.now(timezone.utc),
        execution_duration_ms=12.5,
        expected_value=None,
        actual_value=None,
        sample_failed_rows_uri=None,
        details_json={"column": "rating"},
        explanation=None,
    )
    repo.save_rule_result(result)
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    assert any("dq_customer_prod`.`results`.`rule_results`" in stmt for stmt, _ in client.statements)
    assert any("DELETE FROM" in stmt for stmt, _ in client.statements)
    assert any("INSERT INTO" in stmt for stmt, _ in client.statements)


def test_save_history_entry_appends_execution_event(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    entry = RuleRunHistoryEntry(
        run_id="run-1",
        rule_id="R-1",
        table_name="workspace.live_data.ott_movie_ratings",
        connection_id="conn-1",
        launch_type=LaunchType.MANUAL,
        status=HistoryStatus.RUNNING,
        warehouse_type="databricks",
    )
    repo.save_history_entry(entry)
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    assert any("dq_customer_prod`.`results`.`execution_events`" in stmt for stmt, _ in client.statements)


def test_fetch_table_execution_history_falls_back_to_rule_results(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    runtime.client.rows["rule_results"] = [  # type: ignore[attr-defined]
        {
            "execution_id": "exec-1",
            "rule_id": "R-1",
            "datasource": "databricks",
            "table_name": "workspace.live_data.ott_movie_ratings",
            "connection_id": "conn-1",
            "expectation": "expect_column_values_to_not_be_null",
            "status": "PASS",
            "unexpected_count": 0,
            "total_count": 10,
            "execution_ts": datetime.now(timezone.utc).isoformat(),
            "execution_time_ms": 20.0,
            "document_json": "",
            "details_json": "{}",
        }
    ]
    rows = repo.fetch_table_execution_history("workspace.live_data.ott_movie_ratings", limit=5)
    assert len(rows) == 1
    assert rows[0]["rule_id"] == "R-1"
    assert rows[0]["status"] == "success"


def test_save_score_history_writes_to_delta(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    ts = datetime.now(timezone.utc)
    repo.save_score_history(
        datasource="databricks",
        table_name="workspace.live_data.ott_movie_ratings",
        execution_id="exec-1",
        dq_score=95.5,
        recorded_at=ts,
    )
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    assert any("score_history" in stmt for stmt, _ in client.statements)


def test_fetch_all_latest_results_uses_row_number(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    repo.fetch_all_latest_results("databricks", "workspace.live_data.ott_movie_ratings", days=7)
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    assert any("ROW_NUMBER()" in stmt for stmt, _ in client.statements)


def test_fetch_run_details_filters_by_rule_id(runtime: ConnectionRuntime):
    repo = DatabricksResultsRepository(runtime)
    runtime.client.rows["execution_events"] = [  # type: ignore[attr-defined]
        {
            "run_id": "run-1",
            "rule_id": "R-pass",
            "event_timestamp": "2026-06-28T10:00:00Z",
            "document_json": '{"status":"success","rows_checked":10,"rows_failed":0,"rule_id":"R-pass"}',
        },
        {
            "run_id": "run-1",
            "rule_id": "R-fail",
            "event_timestamp": "2026-06-28T10:00:01Z",
            "document_json": '{"status":"failed","rows_checked":10,"rows_failed":3,"rule_id":"R-fail"}',
        },
    ]
    passed = repo.fetch_run_details("run-1", rule_id="R-pass")
    failed = repo.fetch_run_details("run-1", rule_id="R-fail")
    assert passed is not None
    assert failed is not None
    assert passed["status"] == "success"
    assert failed["status"] == "failed"
    client: FakeSqlClient = runtime.client  # type: ignore[assignment]
    rule_filtered = [
        params
        for stmt, params in client.statements
        if "execution_events" in stmt and params and "R-pass" in params
    ]
    assert rule_filtered
