"""Fault-tolerant Spark/SQL rule execution tests."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.domain.schemas import ExecutionRequest, RunMode
from app.services.dq_runner import _RuleExecutionOutcome, _execute_rule_with_routing
from app.services.execution.fault_tolerance import enrich_execution_performance_summary, summarize_rule_results
from app.services.execution.run_metrics import ExecutionRunMetrics, build_execution_performance_summary
from app.services.execution.spark_rule_executor import SparkRuleExecutionResult

from app.data.spark_migration import spark_allowlist_csv


def _settings(**overrides) -> Settings:
    base = {
        "dq_spark_execution_enabled": True,
        "dq_spark_fallback_sql": True,
        "dq_spark_cache_df": False,
        "dq_spark_rule_allowlist": spark_allowlist_csv(),
    }
    base.update(overrides)
    return Settings.model_construct(**base)


def _table() -> TableConfig:
    return TableConfig(
        table_name="workspace.synthetic_data.user_video_stream_split_hb",
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.sql,
        rules=[],
    )


def _rule(expectation: str, rule_id: str = "R-test") -> RuleConfig:
    return RuleConfig(
        rule_id=rule_id,
        expectation=expectation,
        severity=Severity.LOW,
        column="TENANT" if "column" in expectation else None,
        kwargs={"min_value": 1, "max_value": 1_000_000} if "row_count" in expectation else {},
    )


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_unsupported_spark_expectation_falls_back_to_sql(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={
            "error": "Expectation parsing failed on Spark",
            "execution_route": "spark",
        },
        unexpected_count=None,
        total_count=None,
    )
    mock_ge.return_value = _RuleExecutionOutcome(
        status="PASS",
        details={"success": True, "result": {"element_count": 10}},
        unexpected_count=0,
        total_count=10,
    )

    rule = _rule("expect_column_to_exist", rule_id="R-unsupported-spark")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_spark.assert_called_once()
    mock_ge.assert_called_once()
    assert outcome.status == "PASS"
    assert outcome.details.get("execution_route") == "spark_fallback_sql"
    assert "spark_error" in outcome.details


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_sql_fallback_success_after_spark_error(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={"error": "Spark parsing failed", "execution_route": "spark"},
        unexpected_count=None,
        total_count=None,
    )
    mock_ge.return_value = _RuleExecutionOutcome(
        status="PASS",
        details={"success": True},
        unexpected_count=0,
        total_count=100,
    )

    rule = _rule("expect_table_row_count_to_be_between")
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {"spark_session_ms": 1.0}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    assert outcome.status == "PASS"
    assert outcome.details.get("execution_route") == "spark_fallback_sql"


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_sql_fallback_failure_returns_error_without_raising(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={"error": "unsupported expectation", "execution_route": "spark"},
        unexpected_count=None,
        total_count=None,
    )
    mock_ge.side_effect = RuntimeError("GE SQL compilation failed")

    rule = _rule("expect_column_to_exist", rule_id="R-fallback-fail")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    assert outcome.status == "ERROR"
    assert outcome.details.get("execution_route") == "spark_fallback_sql"
    assert "sql_error" in outcome.details
    assert "spark_error" in outcome.details


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_sql_fallback_error_status_returns_error_without_raising(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={"error": "Spark failed", "execution_route": "spark"},
        unexpected_count=None,
        total_count=None,
    )
    mock_ge.return_value = _RuleExecutionOutcome(
        status="ERROR",
        details={"error": "GE execution failed"},
        unexpected_count=None,
        total_count=None,
    )

    rule = _rule("expect_column_to_exist", rule_id="R-fallback-status")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    assert outcome.status == "ERROR"
    assert outcome.details.get("execution_route") == "spark_fallback_sql"


def test_execution_summary_counts_mixed_statuses():
    from app.domain.schemas import RuleResult, RuleStatus

    results = [
        RuleResult(rule_id="R-1", status=RuleStatus.PASS, details={"execution_route": "spark"}),
        RuleResult(rule_id="R-2", status=RuleStatus.FAIL, details={"execution_route": "sql"}),
        RuleResult(rule_id="R-3", status=RuleStatus.ERROR, details={"execution_route": "spark_fallback_sql"}),
        RuleResult(rule_id="R-4", status=RuleStatus.SKIPPED, details={}),
    ]
    summary = summarize_rule_results(results, spark_fallback_count=1, spark_execution_count=1)
    assert summary["rule_count"] == 4
    assert summary["passed"] == 1
    assert summary["failed"] == 1
    assert summary["error"] == 1
    assert summary["skipped"] == 1
    assert summary["spark_fallback_count"] == 1
    assert summary["spark_execution_count"] == 1
    assert summary["execution_status"] == "COMPLETED"


@patch("app.services.dq_runner.PersistenceWriter")
@patch("app.services.persistence.persist_worker.enqueue_persist")
@patch("app.services.dq_runner.create_execution_engine")
@patch("app.services.dq_runner.load_table_config")
def test_run_table_checks_continues_after_consecutive_rule_failures(
    mock_load_cfg,
    mock_create_engine,
    mock_enqueue_persist,
    mock_writer_cls,
):
    from app.services.dq_runner import run_table_checks

    rules = [
        RuleConfig(
            rule_id=f"R-{idx}",
            expectation="expect_column_values_to_not_be_null",
            column="id",
            enabled=True,
            severity=Severity.LOW,
        )
        for idx in range(4)
    ]
    cfg = TableConfig(
        datasource=DatasourceType.databricks,
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        execution_engine=ExecutionEngine.sql,
        rules=rules,
    )
    mock_load_cfg.return_value = cfg

    engine = MagicMock()
    engine.prepare_batch.return_value = MagicMock(query="SELECT 1", physical_columns=())
    engine.get_total_count.return_value = 100
    mock_create_engine.return_value = engine

    side_effects = [
        _RuleExecutionOutcome(status="ERROR", details={"error": "boom-1"}, unexpected_count=None, total_count=None),
        _RuleExecutionOutcome(status="ERROR", details={"error": "boom-2"}, unexpected_count=None, total_count=None),
        _RuleExecutionOutcome(status="ERROR", details={"error": "boom-3"}, unexpected_count=None, total_count=None),
        _RuleExecutionOutcome(status="PASS", details={"success": True}, unexpected_count=0, total_count=100),
    ]

    with patch("app.services.dq_runner._execute_rule_with_routing", side_effect=side_effects) as mock_exec:
        with patch("app.core.config.get_settings") as mock_get_settings:
            mock_get_settings.return_value = Settings.model_construct(
                dq_exec_metrics_enabled=True,
                dq_persist_async=True,
                enable_s3_history=False,
            )
            req = ExecutionRequest(
                table_name="cat.sch.tbl",
                datasource=DatasourceType.databricks,
                run_mode=RunMode.full,
                connection_id="conn-1",
            )
            result = run_table_checks(req)

    assert mock_exec.call_count == 4
    assert len(result.rule_results) == 4
    assert [r.status.value for r in result.rule_results] == ["ERROR", "ERROR", "ERROR", "PASS"]
    assert result.execution_performance is not None
    perf = result.execution_performance
    assert perf.execution_status == "COMPLETED"
    assert perf.passed == 1
    assert perf.error == 3
    assert perf.rule_count == 4


@patch("app.services.dq_runner.execute_spark_rule")
def test_spark_exception_is_isolated_when_not_system_level(mock_spark):
    mock_spark.side_effect = ValueError("Spark parsing exception")

    rule = _rule("expect_column_to_exist")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings(dq_spark_fallback_sql=False)):
        with patch("app.services.dq_runner._execute_rule_with_ge") as mock_ge:
            outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_ge.assert_not_called()
    assert outcome.status == "ERROR"
    assert "Spark parsing exception" in outcome.details.get("error", "")


def test_enrich_execution_performance_summary_merges_counts():
    from uuid import uuid4

    from app.domain.schemas import ExecutionPerformanceSummary, RuleResult, RuleStatus

    metrics = ExecutionRunMetrics(
        execution_id=uuid4(),
        table_name="t",
        connection_id="c1",
        rule_count=2,
        run_mode="full",
        is_fast_manual=False,
        total_ms=100.0,
        execution_route="mixed",
        spark_fallback_count=1,
        spark_execution_count=1,
    )
    base = build_execution_performance_summary(metrics)
    results = [
        RuleResult(rule_id="R-1", status=RuleStatus.PASS, details={"execution_route": "spark"}),
        RuleResult(rule_id="R-2", status=RuleStatus.ERROR, details={"execution_route": "spark_fallback_sql"}),
    ]
    enriched = enrich_execution_performance_summary(base, results, spark_execution_count=1)
    assert enriched.passed == 1
    assert enriched.error == 1
    assert enriched.spark_fallback_count == 1
    assert enriched.spark_execution_count == 1
    assert enriched.execution_status == "COMPLETED"
