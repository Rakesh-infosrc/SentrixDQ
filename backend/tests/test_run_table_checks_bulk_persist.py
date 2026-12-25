"""Integration-style test: run_table_checks uses bundle without per-rule Delta writes."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.domain.schemas import ExecutionRequest, RunMode


@patch("app.services.dq_runner.PersistenceWriter")
@patch("app.services.persistence.persist_worker.enqueue_persist")
@patch("app.services.dq_runner.create_execution_engine")
@patch("app.services.dq_runner.load_table_config")
def test_run_table_checks_defers_delta_writes_to_persistence_writer(
    mock_load_cfg,
    mock_create_engine,
    mock_enqueue,
    mock_writer_cls,
):
    from app.services.dq_runner import run_table_checks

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

    mock_writer = MagicMock()
    mock_writer_cls.return_value = mock_writer

    with patch("app.services.dq_runner._execute_rule_with_routing") as mock_exec:
        from app.services.dq_runner import _RuleExecutionOutcome

        mock_exec.return_value = _RuleExecutionOutcome(
            status="PASS",
            details={},
            unexpected_count=0,
            total_count=100,
        )
        with patch("app.services.dq_runner.get_settings") as mock_get_settings:
            mock_get_settings.return_value = MagicMock(
                dq_persist_async=False,
                dq_bulk_persist_enabled=True,
                dq_exec_metrics_enabled=False,
                enable_s3_history=False,
            )
            with patch("app.services.history_store.save_history_entry") as mock_hist:
                with patch("app.services.results.rule_results_store.save_rule_result") as mock_save:
                    req = ExecutionRequest(
                        table_name="cat.sch.tbl",
                        datasource=DatasourceType.databricks,
                        run_mode=RunMode.full,
                        connection_id="conn-1",
                    )
                    result = run_table_checks(req)
                    mock_hist.assert_not_called()
                    mock_save.assert_not_called()
                    mock_writer.persist.assert_called_once()
                    assert result.bulk_persist_completed is True
