"""Phase 2e: unit tests for LIKE, distinct-value, and min/max Spark expectations."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.data.spark_migration import (
    DEFERRED_SPARK_EXPECTATIONS,
    PHASE2E_RULE_SPECS,
    SPARK_MIGRATED_EXPECTATIONS,
    spark_allowlist_csv,
)
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.execution.ge_spark_validator import expectation_class_for_name
from app.services.execution.rule_router import ExecutionRoute, resolve_execution_route
from app.services.execution.spark_rule_executor import SparkRuleExecutionResult, execute_spark_rule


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


def _rule_from_spec(spec: dict) -> RuleConfig:
    return RuleConfig(
        rule_id=f"TEST-{spec['rule_id_prefix']}",
        expectation=spec["expectation"],
        severity=Severity.LOW,
        column=spec.get("column"),
        columns=spec.get("columns"),
        kwargs=dict(spec.get("kwargs") or {}),
    )


@pytest.mark.parametrize("spec", PHASE2E_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2e_expectation_routes_to_spark(spec: dict):
    rule = _rule_from_spec(spec)
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.spark


@pytest.mark.parametrize("spec", PHASE2E_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2e_expectation_in_migrated_set(spec: dict):
    assert spec["expectation"] in SPARK_MIGRATED_EXPECTATIONS


@pytest.mark.parametrize("spec", PHASE2E_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2e_ge_class_mapped(spec: dict):
    kwargs = dict(spec.get("kwargs") or {})
    if spec.get("column"):
        kwargs.setdefault("column", spec["column"])
    cls = expectation_class_for_name(spec["expectation"], **kwargs)
    assert cls is not None


@pytest.mark.parametrize("spec", PHASE2E_RULE_SPECS, ids=lambda s: s["expectation"])
@patch("app.services.execution.spark_rule_executor.execute_native_spark_expectation")
@patch("app.services.execution.spark_rule_executor.build_spark_validator")
def test_execute_spark_rule_phase2e(mock_build, mock_native, spec: dict):
    from app.services.execution.spark_native_expectations import SPARK_NATIVE_EXPECTATIONS

    if spec["expectation"] in SPARK_NATIVE_EXPECTATIONS:
        mock_native.return_value = {"success": True, "result": {"element_count": 1}}
    else:
        handle = MagicMock()
        handle.api_path = "test"
        handle.run_expectation.return_value = {"success": True, "result": {"element_count": 1}}
        mock_build.return_value = handle

    batch = MagicMock()
    batch.dataframe = MagicMock()
    batch.note = None

    ctx = MagicMock()
    ctx.get_batch.return_value = batch
    ctx.timings.to_dict.return_value = {"spark_session_ms": 1.0}

    rule = _rule_from_spec(spec)
    result = execute_spark_rule(rule, ctx, settings=_settings())
    assert result.status in ("PASS", "FAIL")
    assert result.status != "ERROR"
    if spec["expectation"] in SPARK_NATIVE_EXPECTATIONS:
        mock_native.assert_called_once()
        mock_build.assert_not_called()
    else:
        mock_build.assert_called_once()


@pytest.mark.parametrize("expectation", sorted(DEFERRED_SPARK_EXPECTATIONS))
def test_deferred_statistical_expectations_stay_sql(expectation: str):
    rule = RuleConfig(
        rule_id="STAT",
        expectation=expectation,
        severity=Severity.LOW,
        column="CONTENT_SECONDS_WATCHED",
        kwargs={"min_value": 0, "max_value": 100, "threshold": 3},
    )
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.sql


def test_query_expectations_stays_sql():
    rule = RuleConfig(
        rule_id="Q",
        expectation="QueryExpectations",
        severity=Severity.LOW,
        kwargs={"sql": "SELECT 1", "datasource": "databricks"},
    )
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.sql


def _normalize_details(details: dict) -> dict:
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
        "column",
        "columns",
    ):
        out.pop(key, None)
    return out


@pytest.mark.parametrize("spec", PHASE2E_RULE_SPECS, ids=lambda s: s["expectation"])
@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_spark_sql_parity_shape_phase2e(mock_ge, mock_spark, spec: dict):
    from app.services.dq_runner import _RuleExecutionOutcome, _execute_rule_with_routing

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

    rule = _rule_from_spec(spec)
    spark_ctx = MagicMock()
    spark_ctx.is_compute_available.return_value = True
    spark_ctx.timings.to_dict.return_value = {}

    with patch("app.services.dq_runner.get_settings", return_value=_settings()):
        spark_outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    with patch(
        "app.services.dq_runner.get_settings",
        return_value=_settings(dq_spark_execution_enabled=False),
    ):
        sql_outcome = _execute_rule_with_routing(rule, MagicMock(), _table(), spark_ctx)

    assert spark_outcome.status == sql_outcome.status
    assert _normalize_details(spark_outcome.details) == _normalize_details(sql_outcome.details)
