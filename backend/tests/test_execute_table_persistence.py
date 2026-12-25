"""Tests that /execute/table does not duplicate save_rule_result."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.domain.models import DatasourceType
from app.domain.schemas import ExecutionRequest, RunMode, TableRunResult


@patch("app.services.post_run_queue.run_post_table_execution_tasks_sync")
@patch("app.api.routes_results.run_table_checks")
def test_execute_table_does_not_duplicate_save_rule_result(mock_run, mock_post_run):
    from app.api.routes_results import execute_table

    mock_run.return_value = TableRunResult(
        execution_id=uuid4(),
        execution_ts=datetime.now(timezone.utc),
        datasource="databricks",
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        dq_score=100.0,
        rule_results=[],
        table_score=100.0,
        metric_scores={},
        severity_scores={},
        score_denominators={},
    )

    req = ExecutionRequest(
        table_name="cat.sch.tbl",
        datasource=DatasourceType.databricks,
        run_mode=RunMode.full,
        connection_id="conn-1",
    )

    with patch("app.api.routes_results.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(dq_async_post_run=False)
        with patch("app.api.routes_results.RbacScopeService") as mock_rbac:
            mock_rbac.is_super_admin.return_value = True
            with patch("app.services.results.rule_results_store.save_rule_result") as mock_save:
                execute_table(req, MagicMock(), current_user=MagicMock())
                mock_save.assert_not_called()

    mock_post_run.assert_called_once()
