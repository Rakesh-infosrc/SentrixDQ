"""Phase 3c: unit tests for multicolumn Spark expectations."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.data.spark_migration import (
    DEFERRED_SPARK_EXPECTATIONS,
    PHASE3C_RULE_SPECS,
    REMAINING_SQL_ONLY_GE_EXPECTATIONS,
    SPARK_MIGRATED_EXPECTATIONS,
    spark_allowlist_csv,
)
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.execution.rule_router import ExecutionRoute, resolve_execution_route
from app.services.execution.spark_native_expectations import SPARK_NATIVE_EXPECTATIONS
from app.services.execution.spark_rule_executor import execute_spark_rule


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


def test_remaining_sql_only_ge_is_empty_after_phase3c():
    assert REMAINING_SQL_ONLY_GE_EXPECTATIONS == frozenset()


@pytest.mark.parametrize("spec", PHASE3C_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase3c_expectation_routes_to_spark(spec: dict):
    rule = _rule_from_spec(spec)
    route = resolve_execution_route(
        rule,
        _table(),
        settings=_settings(),
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.spark


@pytest.mark.parametrize("spec", PHASE3C_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase3c_expectation_in_migrated_set(spec: dict):
    assert spec["expectation"] in SPARK_MIGRATED_EXPECTATIONS
    assert spec["expectation"] not in DEFERRED_SPARK_EXPECTATIONS


@pytest.mark.parametrize("spec", PHASE3C_RULE_SPECS, ids=lambda s: s["expectation"])
def test_phase3c_expectations_are_native(spec: dict):
    assert spec["expectation"] in SPARK_NATIVE_EXPECTATIONS


@pytest.mark.parametrize("spec", PHASE3C_RULE_SPECS, ids=lambda s: s["expectation"])
@patch("app.services.execution.spark_rule_executor.execute_native_spark_expectation")
@patch("app.services.execution.spark_rule_executor.build_spark_validator")
def test_execute_spark_rule_phase3c_uses_native_path(mock_build, mock_native, spec: dict):
    mock_native.return_value = {
        "success": True,
        "result": {"element_count": 10, "unexpected_count": 0},
    }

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
    mock_native.assert_called_once()
    mock_build.assert_not_called()
    assert result.details.get("ge_api_path") == "spark_native_dataframe"


def test_spark_preflight_rejects_single_column_within_record():
    rule = RuleConfig(
        rule_id="TEST-WITHIN",
        expectation="expect_select_column_values_to_be_unique_within_record",
        severity=Severity.LOW,
        columns=["USER_ID"],
        kwargs={},
    )
    ctx = MagicMock()
    ctx.get_batch.return_value = MagicMock(dataframe=MagicMock(), note=None)
    ctx.timings.to_dict.return_value = {}

    result = execute_spark_rule(rule, ctx, settings=_settings())
    assert result.status == "ERROR"
    assert "at least two columns" in result.details["error"]
