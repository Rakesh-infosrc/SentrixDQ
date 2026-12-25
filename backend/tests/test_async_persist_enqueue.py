"""Async persistence path uses enqueue instead of inline PersistenceWriter."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.domain.schemas import ExecutionRequest, RunMode


@patch("app.services.persistence.persist_worker.enqueue_persist")
@patch("app.services.dq_runner.create_execution_engine")
@patch("app.services.dq_runner.load_table_config")
def test_run_table_checks_async_enqueue_persist(mock_load_cfg, mock_create_engine, mock_enqueue):
    from app.services.dq_runner import _RuleExecutionOutcome, run_table_checks

    cfg = TableConfig(
        datasource=DatasourceType.databricks,
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        execution_engine=ExecutionEngine.sql,
        rules=[
            RuleConfig(
                rule_id="R-1",
                expectation="expect_column_values_to_not_be_null",
                column="id",
                enabled=True,
                severity=Severity.LOW,
            )
        ],
    )
    mock_load_cfg.return_value = cfg
    engine = MagicMock()
    engine.prepare_batch.return_value = MagicMock(query="SELECT 1", physical_columns=())
    engine.get_total_count.return_value = 100
    mock_create_engine.return_value = engine

    with patch("app.services.dq_runner._execute_rule_with_routing") as mock_exec:
        mock_exec.return_value = _RuleExecutionOutcome(
            status="PASS",
            details={"execution_route": "sql"},
            unexpected_count=0,
            total_count=100,
        )
        with patch("app.services.dq_runner.get_settings") as mock_get_settings:
            mock_get_settings.return_value = MagicMock(
                dq_persist_async=True,
                dq_bulk_persist_enabled=True,
                dq_exec_metrics_enabled=False,
                enable_s3_history=False,
            )
            req = ExecutionRequest(
                table_name="cat.sch.tbl",
                datasource=DatasourceType.databricks,
                run_mode=RunMode.full,
                connection_id="conn-1",
            )
            result = run_table_checks(req)

    mock_enqueue.assert_called_once()
    assert result.persist_status == "in_progress"
    assert result.execution_lifecycle_state == "PERSISTING_RESULTS"
