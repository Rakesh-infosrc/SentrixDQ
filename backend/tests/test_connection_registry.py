"""Tests for connection-scoped Databricks credential resolution."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def test_list_databricks_connection_ids_reads_store():
    from app.providers.databricks.connection_registry import list_databricks_connection_ids

    with patch(
        "app.providers.databricks.connection_registry.store_list_connections",
        return_value=[
            {"id": "conn-a", "is_active": True},
            {"id": "conn-b", "is_active": False},
        ],
    ):
        assert list_databricks_connection_ids() == ["conn-a"]


def test_normalize_scope_connection_ids_requires_explicit_ids():
    from app.providers.databricks.connection_registry import normalize_scope_connection_ids

    assert normalize_scope_connection_ids(None) == []
    assert normalize_scope_connection_ids(["conn-a"]) == ["conn-a"]


def test_resolve_connection_credentials_uses_local_file_first():
    from app.providers.databricks.connection_registry import resolve_connection_credentials

    local = {
        "host": "adb.example.databricks.com",
        "http_path": "/sql/1.0/warehouses/abc",
        "token": "pat-token",
    }
    metadata = MagicMock()
    with patch(
        "app.providers.databricks.connection_registry.get_connection_metadata",
        metadata,
    ):
        with patch(
            "app.providers.databricks.connection_registry._local_credentials",
            return_value=local,
        ):
            creds = resolve_connection_credentials("conn-1")
    metadata.assert_not_called()
    assert creds["server_hostname"] == "adb.example.databricks.com"
    assert creds["http_path"] == "/sql/1.0/warehouses/abc"
    assert creds["access_token"] == "pat-token"


def test_summary_store_list_summaries_requires_connection_scope(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")

    from app.providers.databricks.legacy import summary_store

    rows = summary_store.list_summaries("DEV", connection_id=None)
    assert rows == []


def test_dashboard_query_connection_ids_requires_explicit_scope(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")

    from app.core.config import get_settings
    from app.api.routes_dashboard import _dashboard_query_connection_ids

    get_settings.cache_clear()
    try:
        assert _dashboard_query_connection_ids(None) == []
        assert _dashboard_query_connection_ids(["conn-b"]) == ["conn-b"]
    finally:
        get_settings.cache_clear()
