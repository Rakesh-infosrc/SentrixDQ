"""Phase 2d: unit tests for datatype, length, and regex Spark expectations."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.data.spark_migration import (
    PHASE2D_RULE_SPECS,
    SPARK_MIGRATED_EXPECTATIONS,
    SPARK_MULTI_COLUMN_EXPECTATIONS,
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


@pytest.mark.parametrize("spec", PHASE2D_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2d_expectation_routes_to_spark(spec: dict):
    rule = _rule_from_spec(spec)
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.spark


@pytest.mark.parametrize("spec", PHASE2D_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2d_expectation_in_migrated_set(spec: dict):
    assert spec["expectation"] in SPARK_MIGRATED_EXPECTATIONS


@pytest.mark.parametrize("spec", PHASE2D_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase2d_ge_class_mapped(spec: dict):
    kwargs = dict(spec.get("kwargs") or {})
    if spec.get("column"):
        kwargs.setdefault("column", spec["column"])
    if spec.get("columns"):
        # GE 1.x match_regex expects singular column
        kwargs.setdefault("column", spec["columns"][0])
        kwargs.pop("columns", None)
    cls = expectation_class_for_name(spec["expectation"], **kwargs)
    assert cls is not None


@pytest.mark.parametrize("spec", PHASE2D_RULE_SPECS, ids=lambda s: s["expectation"])
@patch("app.services.execution.spark_rule_executor.build_spark_validator")
def test_execute_spark_rule_phase2d(mock_build, spec: dict):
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
    handle.run_expectation.assert_called_once()


def test_statistical_expectation_not_migrated():
    rule = RuleConfig(
        rule_id="KL",
        expectation="expect_column_kl_divergence_to_be_less_than",
        severity=Severity.LOW,
        column="TENANT",
        kwargs={"partition_object": {}, "threshold": 0.1},
    )
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.sql

    ctx = MagicMock()
    result = execute_spark_rule(rule, ctx, settings=_settings())
    assert result.status == "ERROR"


def test_match_regex_in_multi_column_set():
    assert "expect_column_values_to_match_regex" in SPARK_MULTI_COLUMN_EXPECTATIONS


def test_spark_type_normalization():
    from app.services.execution.ge_spark_validator import (
        normalize_spark_type_kwargs,
        normalize_spark_type_name,
    )

    assert normalize_spark_type_name("STRING") == "StringType"
    assert normalize_spark_type_name("DoubleType") == "DoubleType"
    normalized = normalize_spark_type_kwargs({"type_list": ["STRING", "DOUBLE", "LONG"]})
    assert normalized["type_list"] == ["StringType", "DoubleType", "LongType"]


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


@pytest.mark.parametrize("spec", PHASE2D_RULE_SPECS, ids=lambda s: s["expectation"])
@patch("app.services.dq_runner.execute_spark_rule")
@patch("app.services.dq_runner._execute_rule_with_ge")
def test_spark_sql_parity_shape_phase2d(mock_ge, mock_spark, spec: dict):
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
