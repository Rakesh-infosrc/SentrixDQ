"""Unit tests for execution route resolution (Phase 2a)."""

from __future__ import annotations

from app.core.config import Settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.execution.rule_router import (
    ExecutionRoute,
    SQL_ONLY_EXPECTATIONS,
    parse_spark_allowlist,
    resolve_execution_route,
    routing_debug_info,
    should_fallback_to_sql,
)


def _rule(expectation: str, **meta) -> RuleConfig:
    return RuleConfig(
        rule_id="R-1",
        expectation=expectation,
        severity=Severity.LOW,
        meta=meta,
    )


def _table(execution_engine: ExecutionEngine = ExecutionEngine.sql) -> TableConfig:
    return TableConfig(
        table_name="workspace.synthetic_data.sample",
        datasource=DatasourceType.databricks,
        execution_engine=execution_engine,
        rules=[],
    )


def _settings(**overrides) -> Settings:
    base = {
        "dq_spark_execution_enabled": False,
        "dq_spark_fallback_sql": True,
        "dq_spark_cache_df": False,
        "dq_spark_rule_allowlist": "",
    }
    base.update(overrides)
    return Settings.model_construct(**base)


def test_default_route_is_sql_when_spark_disabled():
    route = resolve_execution_route(
        _rule("expect_column_values_to_not_be_null"),
        _table(ExecutionEngine.spark),
        settings=_settings(),
    )
    assert route == ExecutionRoute.sql


def test_sql_only_expectations_never_spark():
    for expectation in SQL_ONLY_EXPECTATIONS:
        route = resolve_execution_route(
            _rule(expectation),
            _table(ExecutionEngine.spark),
            settings=_settings(dq_spark_execution_enabled=True),
        )
        assert route == ExecutionRoute.sql


def test_rule_meta_override_spark():
    route = resolve_execution_route(
        _rule("expect_column_to_exist", execution_route="spark"),
        _table(),
        settings=_settings(),
    )
    assert route == ExecutionRoute.spark


def test_rule_meta_override_sql_on_spark_table():
    route = resolve_execution_route(
        _rule("expect_column_to_exist", execution_route="sql"),
        _table(ExecutionEngine.spark),
        settings=_settings(dq_spark_execution_enabled=True),
    )
    assert route == ExecutionRoute.sql


def test_spark_table_when_enabled_and_allowlisted():
    settings = _settings(
        dq_spark_execution_enabled=True,
        dq_spark_rule_allowlist="expect_column_to_exist",
    )
    route = resolve_execution_route(
        _rule("expect_column_to_exist"),
        _table(ExecutionEngine.spark),
        settings=settings,
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.spark


def test_spark_table_without_allowlist_stays_sql():
    settings = _settings(dq_spark_execution_enabled=True, dq_spark_rule_allowlist="")
    route = resolve_execution_route(
        _rule("expect_column_to_exist"),
        _table(ExecutionEngine.spark),
        settings=settings,
        spark_compute_available=True,
    )
    assert route == ExecutionRoute.sql


def test_allowlist_restricts_spark_routes():
    settings = _settings(
        dq_spark_execution_enabled=True,
        dq_spark_rule_allowlist="expect_column_to_exist,expect_column_values_to_not_be_null",
    )
    allowed = resolve_execution_route(
        _rule("expect_column_to_exist"),
        _table(ExecutionEngine.sql),
        settings=settings,
        spark_compute_available=True,
    )
    blocked_phase2b = resolve_execution_route(
        _rule("expect_column_median_to_be_between"),
        _table(ExecutionEngine.sql),
        settings=settings,
        spark_compute_available=True,
    )
    blocked_not_in_allowlist = resolve_execution_route(
        _rule("expect_table_row_count_to_be_between"),
        _table(ExecutionEngine.sql),
        settings=settings,
        spark_compute_available=True,
    )
    assert allowed == ExecutionRoute.spark
    assert blocked_phase2b == ExecutionRoute.sql
    assert blocked_not_in_allowlist == ExecutionRoute.sql


def test_spark_compute_unavailable_falls_back_to_sql_route():
    route = resolve_execution_route(
        _rule("expect_column_to_exist"),
        _table(ExecutionEngine.spark),
        settings=_settings(dq_spark_execution_enabled=True),
        spark_compute_available=False,
    )
    assert route == ExecutionRoute.sql


def test_parse_spark_allowlist():
    assert parse_spark_allowlist("") == frozenset()
    assert parse_spark_allowlist("a, b ,c") == frozenset({"a", "b", "c"})


def test_should_fallback_to_sql_default_true():
    assert should_fallback_to_sql(settings=_settings(), spark_error=RuntimeError("x")) is True
    assert should_fallback_to_sql(settings=_settings(dq_spark_fallback_sql=False), spark_error=RuntimeError("x")) is False
    assert should_fallback_to_sql(settings=_settings(), spark_error=None) is False


def test_routing_debug_info_shape():
    info = routing_debug_info(
        _rule("expect_column_to_exist"),
        _table(),
        settings=_settings(),
    )
    assert info["execution_route"] == "sql"
    assert info["dq_spark_execution_enabled"] is False


def test_table_spark_routing_active_false_blocks_spark():
    settings = _settings(
        dq_spark_execution_enabled=True,
        dq_spark_rule_allowlist="expect_column_to_exist",
    )
    route = resolve_execution_route(
        _rule("expect_column_to_exist"),
        _table(ExecutionEngine.sql),
        settings=settings,
        spark_compute_available=True,
        table_spark_routing_active=False,
    )
    assert route == ExecutionRoute.sql

