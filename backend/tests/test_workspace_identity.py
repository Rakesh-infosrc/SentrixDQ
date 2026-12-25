"""Tests for Databricks workspace identity (Phase 2)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.domain.auth_models import User, UserRole
from app.main import create_app
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    extract_user_access_token,
    is_workspace_identity_active,
    resolve_workspace_user_identity,
)


@pytest.fixture
def workspace_env(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.setenv("ENVIRONMENT", "PROD")
    monkeypatch.setenv("DISABLE_AUTH", "false")
    monkeypatch.setenv("WORKSPACE_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("WORKSPACE_IDENTITY_DEV_SIMULATE", "true")
    monkeypatch.setenv("DATABRICKS_JSON_BOOTSTRAP", "true")
    monkeypatch.setenv("DATABRICKS_HOST", "adb-test.azuredatabricks.net")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/abc123")
    monkeypatch.setenv("WORKSPACE_DEV_USERNAME", "native.tester@example.com")
    monkeypatch.setenv("WORKSPACE_DEV_EMAIL", "native.tester@example.com")
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    yield
    get_settings.cache_clear()
    get_databricks_settings.cache_clear()


@pytest.fixture
def admin_workspace_user():
    return User(
        user_id="admin-ws",
        username="native.tester@example.com",
        email="native.tester@example.com",
        password_hash="",
        name="Native Tester",
        role=UserRole.SUPER_ADMIN,
        allowed_datasources=["databricks"],
        allowed_connections=["*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


@pytest.fixture
def admin_client(workspace_env, admin_workspace_user, monkeypatch):
    monkeypatch.setattr(
        "app.services.databricks.workspace_user_service.resolve_or_provision_workspace_user",
        lambda request, background_tasks=None: admin_workspace_user,
    )
    return TestClient(create_app())


def test_is_workspace_identity_active_with_explicit_flag(workspace_env):
    assert is_workspace_identity_active() is True


def test_extract_user_access_token_from_forwarded_header(workspace_env):
    headers = {"x-forwarded-access-token": "obo-token-123"}
    assert extract_user_access_token(headers) == "obo-token-123"


def test_resolve_workspace_user_identity_dev_simulate(workspace_env):
    identity = resolve_workspace_user_identity({})
    assert identity["username"] == "native.tester@example.com"
    assert identity["email"] == "native.tester@example.com"


def test_workspace_config_endpoint(workspace_env):
    client = TestClient(create_app())
    response = client.get("/api/workspace/config")
    assert response.status_code == 200
    payload = response.json()
    assert payload["native"] is True
    assert payload["connection_id"] == WORKSPACE_CONNECTION_ID


def test_auth_me_without_jwt_in_native_mode(workspace_env):
    client = TestClient(create_app())
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "native.tester@example.com"
    assert body["role"] in ("USER", "SUPER_ADMIN", "ADMIN")


def test_ensure_workspace_connection_binds_native_id(workspace_env):
    from app.services.databricks.workspace_connection_service import ensure_workspace_connection

    conn = ensure_workspace_connection()
    assert conn is not None
    assert conn["id"] == WORKSPACE_CONNECTION_ID
    assert conn.get("test_status") == "connected"


def test_manual_credential_save_blocked(admin_client):
    response = admin_client.post(
        f"/api/integrations/databricks/connections/{WORKSPACE_CONNECTION_ID}/credentials",
        json={"payload": {"host": "https://x", "http_path": "/sql/1.0/warehouses/x", "token": "dapi"}},
    )
    assert response.status_code == 403


def test_create_connection_blocked_in_native_mode(admin_client):
    response = admin_client.post(
        "/api/integrations/databricks/connections",
        json={"connection_name": "Manual", "environment": "DEV"},
    )
    assert response.status_code == 403


@patch("app.services.databricks.workspace_identity.get_service_principal_token", return_value="sp-token")
@patch("app.services.databricks.workspace_identity.requests.get")
def test_list_unity_catalogs(mock_get, _mock_sp, workspace_env):
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = {
        "catalogs": [{"name": "main"}, {"name": "system"}],
    }
    from app.services.databricks.workspace_identity import list_unity_catalogs

    catalogs = list_unity_catalogs(access_token="obo")
    assert catalogs == ["main"]
