"""Phase 3 — Databricks native platform tests."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def native_prod_env(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.setenv("ENVIRONMENT", "PROD")
    monkeypatch.setenv("DATABRICKS_JSON_BOOTSTRAP", "false")
    monkeypatch.setenv("USE_LOCAL_SECRETS", "false")
    monkeypatch.setenv("ENABLE_BACKGROUND_SCHEDULER", "false")
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    yield
    get_settings.cache_clear()
    get_databricks_settings.cache_clear()


def test_native_mode_flags(native_prod_env):
    from app.services.platform.native_mode import (
        delta_only_mode,
        local_secrets_allowed,
        use_apscheduler,
        use_workflow_scheduler,
    )

    assert delta_only_mode() is True
    assert local_secrets_allowed() is False
    assert use_apscheduler() is False
    assert use_workflow_scheduler() is True


def test_registry_put_connection_skips_json_when_delta_only(native_prod_env, tmp_path, monkeypatch):
    from app.providers.databricks import control_plane_store as cps

    conn_path = tmp_path / "databricks_connections.json"
    monkeypatch.setattr(cps, "CONNECTIONS_BOOTSTRAP_PATH", conn_path)
    with patch.object(cps, "write_connection_delta_platform", return_value=True) as write_delta:
        cps.registry_put_connection(
            {
                "id": "workspace-native",
                "datasource": "databricks",
                "connection_name": "Workspace",
                "catalog_name": "dq_bootstrap",
            }
        )
    write_delta.assert_called_once()
    assert not conn_path.exists()


def test_bootstrap_save_credentials_blocked_in_prod(native_prod_env):
    from app.providers.databricks.control_plane_store import bootstrap_save_credentials, bootstrap_load_credentials

    bootstrap_save_credentials("databricks", "workspace-native", {"token": "secret"})
    assert bootstrap_load_credentials("databricks", "workspace-native") is None


def test_schedule_table_job_uses_workflow_path(native_prod_env):
    with patch(
        "app.services.databricks.workflow_scheduler.register_schedule_for_workflow",
    ) as register:
        from app.services.scheduler.table_scheduler import schedule_table_job

        schedule_table_job("databricks", "main.sales.orders", {"enabled": True, "frequency": "daily", "time": "08:00"})
    register.assert_called_once()


def test_list_connections_delta_reads_platform_catalog(native_prod_env):
    from app.providers.databricks import control_plane_store as cps

    doc = {"id": "workspace-native", "datasource": "databricks", "connection_name": "Workspace"}
    with patch.object(cps, "platform_catalog", return_value="dq_bootstrap"):
        with patch.object(cps, "platform_sql_client", return_value=MagicMock()):
            with patch.object(cps, "fetch_all_documents", return_value=[doc]):
                with patch.object(cps, "ensure_control_config_schema"):
                    rows = cps.list_connections_delta("databricks")
    assert rows and rows[0]["id"] == "workspace-native"
