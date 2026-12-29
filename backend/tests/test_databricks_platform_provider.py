"""Databricks-native platform provider contract tests."""

from __future__ import annotations


def test_platform_factory_selects_databricks_provider(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.setenv("DATABRICKS_DQ_CATALOG", "dq_test")
    monkeypatch.setenv("DATABRICKS_HOST", "adb.example.databricks.com")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/abc")
    monkeypatch.setenv("DATABRICKS_TOKEN", "token")

    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings
    from app.platform.factory import clear_platform_container_cache, get_platform_container
    from app.providers.databricks.container import DatabricksPlatformContainer

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    clear_platform_container_cache()
    try:
        container = get_platform_container()
        assert isinstance(container, DatabricksPlatformContainer)
        assert hasattr(container, "legacy_config_store")
        assert hasattr(container.repositories, "snapshots")
    finally:
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        clear_platform_container_cache()


def test_databricks_ddl_contains_required_schemas_and_tables():
    from app.providers.databricks.ddl import SCHEMAS, TABLE_SPECS, create_catalog_statement

    assert set(SCHEMAS) >= {
        "control",
        "config",
        "catalog",
        "results",
        "snapshots",
        "scheduler",
        "audit",
        "artifacts",
    }
    tables = {(spec.schema, spec.name) for spec in TABLE_SPECS}
    assert ("control", "connections") in tables
    assert ("control", "connection_secrets") in tables
    assert ("config", "table_configs") in tables
    assert ("results", "rule_results") in tables
    assert ("results", "execution_events") in tables
    assert ("results", "table_summaries") in tables
    assert ("snapshots", "widget_snapshots") in tables
    assert ("scheduler", "queue") in tables
    assert ("audit", "audit_logs") in tables
    assert "MANAGED LOCATION 's3://bucket/dq/'" in create_catalog_statement(
        "dq_client",
        "s3://bucket/dq/",
    )


def test_provisioner_emits_catalog_schema_table_and_volume_statements():
    from app.providers.databricks.ddl import PRODUCT_SCHEMAS, PRODUCT_VOLUMES, product_table_specs
    from app.providers.databricks.provisioner import DatabricksProvisioner

    class FakeCursor:
        def __init__(self, statements: list[str]):
            self._statements = statements
            self._last_rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement, parameters=None):
            self._statements.append(statement)
            self._last_rows = []
            if statement.startswith("USE CATALOG "):
                raise RuntimeError("Catalog does not exist yet")

        def fetchall(self):
            return list(self._last_rows)

    class FakeConnection:
        def __init__(self, statements: list[str]):
            self._statements = statements

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def cursor(self):
            return FakeCursor(self._statements)

    class FakeClient:
        def __init__(self):
            self.statements: list[str] = []

        def connect(self):
            return FakeConnection(self.statements)

        def execute(self, statement, parameters=None):
            self.statements.append(statement)

        def execute_many(self, statements):
            self.statements.extend(list(statements))

    fake = FakeClient()
    specs = product_table_specs()
    result = DatabricksProvisioner(client=fake).provision_catalog(
        "dq_client",
        managed_location="s3://bucket/dq/",
    )

    assert result.catalog == "dq_client"
    assert result.schemas_created == len(PRODUCT_SCHEMAS)
    assert result.tables_created == len(specs)
    assert result.volumes_created == len(PRODUCT_VOLUMES)
    assert any("CREATE CATALOG IF NOT EXISTS" in stmt for stmt in fake.statements)
    assert any("MANAGED LOCATION 's3://bucket/dq/'" in stmt for stmt in fake.statements)
    assert any("CREATE TABLE IF NOT EXISTS `dq_client`.`results`.`rule_results`" in stmt for stmt in fake.statements)
    assert any("CREATE VOLUME IF NOT EXISTS `dq_client`.`artifacts`.`failed_samples_volume`" in stmt for stmt in fake.statements)
    # Governance tables excluded from slim product provisioning
    assert not any("`.`control`.`teams`" in stmt for stmt in fake.statements)
    assert not any("`.`results`.`incidents`" in stmt for stmt in fake.statements)
    assert not any("`.`audit`.`audit_logs`" in stmt for stmt in fake.statements)


def test_product_table_specs_covers_slim_product_tabs():
    from app.providers.databricks.ddl import PRODUCT_TABLE_KEYS, product_table_specs

    tables = {(s.schema, s.name) for s in product_table_specs()}
    assert tables == PRODUCT_TABLE_KEYS
    assert ("control", "connections") in tables
    assert ("config", "schedules") in tables
    assert ("results", "table_runs") in tables
    assert ("snapshots", "widget_snapshots") in tables
    assert ("catalog", "assets") in tables
    assert ("control", "teams") not in tables
    assert ("results", "incidents") not in tables


def test_connection_credential_provisioning_uses_saved_payload(monkeypatch):
    from app.providers.databricks import provisioner

    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeProvisioner:
        def __init__(self, client):
            self.client = client

        def provision_for_connection(self, connection_id, *, catalog_name=None, s3_root=None):
            captured["connection_id"] = connection_id
            captured["catalog_name"] = catalog_name
            captured["s3_root"] = s3_root
            return "ok"

    monkeypatch.setattr(provisioner, "DatabricksSqlClient", FakeClient)
    monkeypatch.setattr(provisioner, "DatabricksProvisioner", FakeProvisioner)

    result = provisioner.provision_catalog_with_connection_credentials(
        connection_id="2372d13c-22f6-4851-83d3-fb70665da25a",
        credentials={
            "host": "adb.example.databricks.com",
            "http_path": "/sql/1.0/warehouses/abc",
            "token": "pat",
        },
        s3_root="s3://client-dq-root/",
        catalog_name="dq_data_2372d13c22f6",
    )

    assert result == "ok"
    assert captured["server_hostname"] == "adb.example.databricks.com"
    assert captured["http_path"] == "/sql/1.0/warehouses/abc"
    assert captured["access_token"] == "pat"
    assert captured["connection_id"] == "2372d13c-22f6-4851-83d3-fb70665da25a"
    assert captured["catalog_name"] == "dq_data_2372d13c22f6"
    assert captured["s3_root"] == "s3://client-dq-root/"


def test_catalog_name_for_connection_is_unique_without_display_name(monkeypatch):
    monkeypatch.setenv("DATABRICKS_DQ_CATALOG_STEM", "dq_data")

    from app.core.databricks_config import get_databricks_settings
    from app.providers.databricks.provisioner import catalog_name_for_connection

    get_databricks_settings.cache_clear()
    try:
        cid = "2372d13c-22f6-4851-83d3-fb70665da25a"
        name = catalog_name_for_connection(cid)
        assert name == "dq_data_2372d13c22f6"
        assert "gokul" not in name
        other = catalog_name_for_connection("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
        assert other == "dq_data_aaaaaaaabbbb"
        assert other != name
    finally:
        get_databricks_settings.cache_clear()


def test_databricks_queue_config_uses_logical_queue(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")

    from app.core.config import get_settings
    from app.platform.factory import clear_platform_container_cache
    from app.platform.queue_config import (
        is_queue_publish_configured,
        resolve_publish_target,
        resolve_worker_subscription,
    )

    get_settings.cache_clear()
    clear_platform_container_cache()
    try:
        assert is_queue_publish_configured(topic_id="dq-drilldown-refresh") is True
        assert resolve_publish_target("dq-drilldown-refresh") == "drilldown_refresh"
        assert resolve_worker_subscription("scheduler") == "scheduler"
    finally:
        get_settings.cache_clear()
        clear_platform_container_cache()
