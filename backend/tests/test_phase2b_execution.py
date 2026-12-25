"""Phase 2b: Spark routing, fallback, and SQL parity tests."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.core.config import Settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.dq_runner import _RuleExecutionOutcome, _execute_rule_with_routing
from app.services.execution.rule_router import ExecutionRoute, resolve_execution_route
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


def _rule(expectation: str) -> RuleConfig:
    return RuleConfig(
        rule_id="R-test",
        expectation=expectation,
        severity=Severity.LOW,
        column="TENANT" if "column" in expectation else None,
        kwargs={"min_value": 1, "max_value": 1_000_000} if "row_count" in expectation else {},
    )


def _normalize_details(details: dict) -> dict:
    """Strip routing metadata for SQL vs Spark parity comparison."""
    out = dict(details)
    for key in (
        "execution_route",
        "ge_api_path",
        "spark_timings",
        "spark_error",
        "dq_spark_execution_enabled",
        "dq_spark_rule_allowlist",
        "sql_only",
        "spark_compute_available",
        "table_execution_engine",
        "expectation",
    ):
        out.pop(key, None)
    return out


def test_query_expectations_stays_sql_with_spark_enabled():
    settings = _settings()
    rule = RuleConfig(
        rule_id="Q1",
        expectation="QueryExpectations",
        severity=Severity.LOW,
        kwargs={"sql": "SELECT 1", "datasource": "databricks"},
    )
    route = resolve_execution_route(rule, _table(), settings=settings, spark_compute_available=True)
    assert route == ExecutionRoute.sql


@patch("app.services.dq_runner._execute_rule_with_ge")
def test_non_allowlisted_rule_uses_sql(mock_ge):
    mock_ge.return_value = _RuleExecutionOutcome(
        status="PASS",
        details={"success": True, "result": {"observed_value": 1}},
        unexpected_count=0,
        total_count=100,
    )
    rule = _rule("expect_column_kl_divergence_to_be_less_than")
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True

    outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_ge.assert_called_once()
    assert outcome.details.get("execution_route") == "sql"


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_spark_success_skips_sql(mock_ge, mock_spark):
    spark_details = {"success": True, "result": {"element_count": 450000}}
    mock_spark.return_value = SparkRuleExecutionResult(
        status="PASS",
        details={**spark_details, "execution_route": "spark"},
        unexpected_count=0,
        total_count=450000,
    )
    rule = _rule("expect_column_to_exist")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_spark.assert_called_once()
    mock_ge.assert_not_called()
    assert outcome.status == "PASS"
    assert outcome.details.get("execution_route") == "spark"


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_spark_failure_falls_back_to_sql(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={"error": "Connect unavailable", "execution_route": "spark"},
        unexpected_count=None,
        total_count=None,
    )
    sql_details = {"success": True, "result": {"element_count": 450000}}
    mock_ge.return_value = _RuleExecutionOutcome(
        status="PASS",
        details=sql_details,
        unexpected_count=0,
        total_count=450000,
    )

    rule = _rule("expect_table_row_count_to_be_between")
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {"spark_session_ms": 10.0}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_ge.assert_called_once()
    assert outcome.details.get("execution_route") == "spark_fallback_sql"
    assert outcome.status == "PASS"


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_spark_and_sql_core_result_parity_shape(mock_ge, mock_spark):
    """Spark and SQL paths should produce equivalent GE result payloads (ignoring routing metadata)."""
    core = {"success": True, "result": {"element_count": 450000, "unexpected_count": 0}}
    mock_spark.return_value = SparkRuleExecutionResult(
        status="PASS",
        details={**core, "execution_route": "spark", "ge_api_path": "test"},
        unexpected_count=0,
        total_count=450000,
    )
    mock_ge.return_value = _RuleExecutionOutcome(
        status="PASS",
        details={**core, "execution_route": "sql"},
        unexpected_count=0,
        total_count=450000,
    )

    rule = _rule("expect_table_row_count_to_be_between")
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        spark_outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    with patch("app.services.dq_runner.get_settings", return_value=_settings(dq_spark_execution_enabled=False)):
        sql_outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    assert _normalize_details(spark_outcome.details) == _normalize_details(sql_outcome.details)
    assert spark_outcome.status == sql_outcome.status
    assert spark_outcome.unexpected_count == sql_outcome.unexpected_count
    assert spark_outcome.total_count == sql_outcome.total_count


@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_fallback_disabled_returns_spark_error(mock_ge, mock_spark):
    mock_spark.return_value = SparkRuleExecutionResult(
        status="ERROR",
        details={"error": "boom"},
        unexpected_count=None,
        total_count=None,
    )
    rule = _rule("expect_column_to_exist")
    rule = rule.model_copy(update={"column": "TENANT", "kwargs": {"column": "TENANT"}})
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True

    with patch(
        "app.services.dq_runner.get_settings",
        return_value=_settings(dq_spark_fallback_sql=False),
    ):
        outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    mock_ge.assert_not_called()
    assert outcome.status == "ERROR"
