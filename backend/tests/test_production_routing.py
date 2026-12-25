"""Production auto-routing policy tests."""

from __future__ import annotations

from app.core.config import Settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.execution.rule_router import (
    ExecutionRoute,
    resolve_execution_route,
    resolve_table_spark_routing,
)


def _settings(**overrides) -> Settings:
    base = {
        "dq_spark_execution_enabled": True,
        "dq_spark_fallback_sql": True,
        "dq_spark_auto_routing_enabled": True,
        "dq_spark_auto_routing_min_rules": 5,
        "dq_spark_rule_allowlist": "expect_column_to_exist",
    }
    base.update(overrides)
    return Settings.model_construct(**base)


def _rule(expectation: str = "expect_column_to_exist") -> RuleConfig:
    return RuleConfig(rule_id="R-1", expectation=expectation, severity=Severity.LOW)


def _table() -> TableConfig:
    return TableConfig(
        table_name="workspace.synthetic_data.sample",
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.sql,
        rules=[],
    )


def test_table_routing_below_threshold_stays_sql():
    decision = resolve_table_spark_routing(
        datasource=DatasourceType.databricks,
        rule_count=4,
        settings=_settings(),
        connection_id="conn-1",
        spark_compute_available=True,
    )
    assert decision.spark_routing_active is False
    assert decision.execution_route == "sql"
    assert decision.reason == "below_rule_threshold"

    route = resolve_execution_route(
        _rule(),
        _table(),
        settings=_settings(),
        spark_compute_available=True,
        table_spark_routing_active=decision.spark_routing_active,
    )
    assert route == ExecutionRoute.sql


def test_table_routing_at_threshold_enables_spark():
    decision = resolve_table_spark_routing(
        datasource=DatasourceType.databricks,
        rule_count=5,
        settings=_settings(),
        connection_id="conn-1",
        spark_compute_available=True,
    )
    assert decision.spark_routing_active is True
    assert decision.execution_route == "spark"
    assert decision.reason == "auto_routing_policy"

    route = resolve_execution_route(
        _rule(),
        _table(),
        settings=_settings(),
        spark_compute_available=True,
        table_spark_routing_active=decision.spark_routing_active,
    )
    assert route == ExecutionRoute.spark


def test_auto_routing_disabled_skips_threshold():
    settings = _settings(dq_spark_auto_routing_enabled=False)
    decision = resolve_table_spark_routing(
        datasource=DatasourceType.databricks,
        rule_count=1,
        settings=settings,
        connection_id="conn-1",
        spark_compute_available=True,
    )
    assert decision.spark_routing_active is True
    assert decision.reason == "per_rule_routing"


def test_non_databricks_never_spark():
    decision = resolve_table_spark_routing(
        datasource="bigquery",
        rule_count=10,
        settings=_settings(),
        connection_id="conn-1",
        spark_compute_available=True,
    )
    assert decision.spark_routing_active is False
    assert decision.reason == "non_databricks_datasource"
