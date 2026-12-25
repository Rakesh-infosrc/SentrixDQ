"""Integration-style tests for Phase 2a foundation (no live Databricks)."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.execution.engine_factory import create_execution_engine
from app.services.execution.rule_router import ExecutionRoute, resolve_execution_route
from app.services.execution.sql_engine import SqlExecutionEngine


def test_sql_engine_remains_default_factory_path(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("DQ_SPARK_EXECUTION_ENABLED", "false")

    cfg = TableConfig(
        table_name="workspace.synthetic_data.sample",
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.sql,
        connection_id="test-conn",
        rules=[],
    )

    class FakeSecretStore:
        def load_secret(self, datasource: str, connection_id: str):
            return {
                "host": "adb.example.net",
                "http_path": "/sql/1.0/warehouses/abc",
                "token": "pat",
            }

    monkeypatch.setattr(
        "app.services.execution.engine_factory.get_secret_store",
        lambda: FakeSecretStore(),
    )

    try:
        engine = create_execution_engine(cfg, connection_id="test-conn")
        assert isinstance(engine, SqlExecutionEngine)
    finally:
        get_settings.cache_clear()


def test_spark_engine_factory_returns_spark_execution_engine():
    from app.services.execution.spark_engine import SparkExecutionEngine

    cfg = TableConfig(
        table_name="workspace.synthetic_data.sample",
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.spark,
        rules=[],
    )
    engine = create_execution_engine(cfg, connection_id="conn-spark")
    assert isinstance(engine, SparkExecutionEngine)
    assert engine._connection_id == "conn-spark"


def test_phase2a_modules_import_cleanly():
    import app.services.databricks.connect_session  # noqa: F401
    import app.services.execution.ge_spark_validator  # noqa: F401
    import app.services.execution.rule_router  # noqa: F401


def test_no_rules_migrated_by_default_settings():
    settings = Settings.model_construct(
        dq_spark_execution_enabled=False,
        dq_spark_rule_allowlist="",
    )
    assert settings.dq_spark_execution_enabled is False

    route = resolve_execution_route(
        RuleConfig(rule_id="R", expectation="expect_column_to_exist", severity=Severity.LOW),
        TableConfig(
            table_name="t",
            datasource=DatasourceType.databricks,
            execution_engine=ExecutionEngine.sql,
            rules=[],
        ),
        settings=settings,
    )
    assert route == ExecutionRoute.sql
