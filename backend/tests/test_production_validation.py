"""Phase 4 readiness checks."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def prod_env(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.setenv("ENVIRONMENT", "PROD")
    monkeypatch.setenv("WORKSPACE_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("WORKSPACE_IDENTITY_DEV_SIMULATE", "true")
    monkeypatch.setenv("DATABRICKS_HOST", "adb-test.azuredatabricks.net")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/test")
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    yield
    get_settings.cache_clear()
    get_databricks_settings.cache_clear()


def test_readiness_includes_workspace_identity(prod_env):
    from app.services.platform.readiness import check_readiness

    with patch("app.services.platform.readiness._warehouse_client", return_value=None):
        payload = check_readiness()
    names = [c["name"] for c in payload["checks"]]
    assert "workspace_identity" in names
    assert payload["status"] == "ready"


def test_readiness_sql_check_uses_workspace_client(prod_env):
    from app.services.platform.readiness import _check_sql_warehouse_connectivity
    from app.core.databricks_config import get_databricks_settings

    mock_client = type("C", (), {})()
    mock_client.fetch_one = lambda sql: {"ok": 1}
    mock_client.server_hostname = "adb-test.azuredatabricks.net"

    with patch("app.services.platform.readiness._warehouse_client", return_value=mock_client):
        result = _check_sql_warehouse_connectivity(get_databricks_settings())
    assert result["status"] == "ok"


def test_production_validation_local_runs(prod_env):
    from app.main import create_app
    from app.services.platform.production_validation import run_local_validation
    from fastapi.testclient import TestClient

    client = TestClient(create_app())
    report = run_local_validation(client=client)
    assert report.passed > 0
    assert report.failed == 0 or all(c.id not in {"app_package"} for c in report.p0_open)
