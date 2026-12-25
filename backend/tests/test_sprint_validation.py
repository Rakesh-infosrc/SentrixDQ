"""Production Validation Sprint harness tests."""

from __future__ import annotations

import pytest


@pytest.fixture()
def sprint_env(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.setenv("ENVIRONMENT", "PROD")
    monkeypatch.setenv("DATABRICKS_JSON_BOOTSTRAP", "false")
    monkeypatch.setenv("USE_LOCAL_SECRETS", "false")
    monkeypatch.setenv("ENABLE_BACKGROUND_SCHEDULER", "false")
    monkeypatch.setenv("WORKSPACE_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("WORKSPACE_IDENTITY_DEV_SIMULATE", "true")
    monkeypatch.setenv("DISABLE_AUTH", "false")
    monkeypatch.setenv("DATABRICKS_HOST", "adb-test.azuredatabricks.net")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/validation")
    monkeypatch.setenv("DQ_CACHE_WARM_ON_STARTUP", "false")
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()


def test_sprint_local_runs_15_checks(sprint_env):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.services.platform.sprint_validation import run_sprint_local

    report = run_sprint_local(client=TestClient(create_app()))
    assert len(report.checks) == 15
    assert report.passed_count >= 8
    assert report.p0_failed == []
