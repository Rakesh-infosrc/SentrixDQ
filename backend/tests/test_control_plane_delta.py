"""Tests for Delta-primary control plane stores."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def test_connections_store_reads_from_application_registry():
    from app.providers.databricks.legacy import connections_store

    registry_doc = {
        "id": "conn-1",
        "datasource": "databricks",
        "connection_name": "Prod",
        "catalog_name": "dq_gokul_dev",
        "environment": "DEV",
        "is_active": True,
    }
    with patch(
        "app.providers.databricks.legacy.connections_store.bootstrap_list_connections",
        return_value=[registry_doc],
    ):
        rows = connections_store.list_connections("databricks")
    assert len(rows) == 1
    assert rows[0]["id"] == "conn-1"
    assert rows[0]["catalog_name"] == "dq_gokul_dev"


def test_list_connections_delta_reads_application_registry():
    from app.providers.databricks.control_plane_store import list_connections_delta

    registry_doc = {
        "id": "conn-1",
        "datasource": "databricks",
        "connection_name": "Prod",
        "catalog_name": "dq_gokul_dev",
    }
    with patch(
        "app.providers.databricks.control_plane_store.bootstrap_list_connections",
        return_value=[registry_doc],
    ):
        rows = list_connections_delta("databricks")
    assert len(rows) == 1
    assert rows[0]["catalog_name"] == "dq_gokul_dev"


def test_config_store_persists_to_delta_and_bootstrap():
    from app.providers.databricks.legacy import config_store

    written: list[dict] = []
    with patch(
        "app.providers.databricks.legacy.config_store.write_table_config_delta",
        return_value=True,
    ) as delta_write:
        with patch(
            "app.providers.databricks.legacy.config_store.registry_put_table_config",
            side_effect=lambda d: written.append(d),
        ):
            out = config_store.upsert_table_config(
                "DEV",
                "databricks",
                "cat.schema.table",
                {"connection_id": "conn-1", "rules": []},
            )
    delta_write.assert_called_once()
    assert written
    assert out["table_name"] == "cat.schema.table"


def test_registry_put_connection_strips_scope_fields(tmp_path, monkeypatch):
    from app.providers.databricks import control_plane_store as cps

    conn_path = tmp_path / "databricks_connections.json"
    monkeypatch.setattr(cps, "CONNECTIONS_BOOTSTRAP_PATH", conn_path)

    cps.registry_put_connection(
        {
            "id": "conn-1",
            "datasource": "databricks",
            "connection_name": "Test",
            "catalog_name": "dq_data_abc123",
            "allowed_tables": ["cat.schema.table"],
            "scope_enabled": True,
        }
    )
    doc = cps.bootstrap_get_connection("conn-1")
    assert doc is not None
    assert "allowed_tables" not in doc
    assert doc["catalog_name"] == "dq_data_abc123"


def test_save_scope_writes_delta_not_local_registry(tmp_path, monkeypatch):
    from app.providers.databricks import control_plane_store as cps
    from app.providers.databricks.legacy import connections_store

    conn_path = tmp_path / "databricks_connections.json"
    monkeypatch.setattr(cps, "CONNECTIONS_BOOTSTRAP_PATH", conn_path)
    cps.registry_put_connection(
        {
            "id": "conn-1",
            "datasource": "databricks",
            "connection_name": "Test",
            "catalog_name": "dq_cat",
        }
    )
    scope_written: list[dict] = []
    with patch(
        "app.providers.databricks.legacy.connections_store.write_scope_delta",
        side_effect=lambda cid, cat, scope: scope_written.append(scope) or True,
    ):
        with patch(
            "app.providers.databricks.legacy.connections_store.write_connection_delta",
            return_value=True,
        ):
            out = connections_store.save_scope(
                "databricks",
                "conn-1",
                allowed_tables=["a.b.c"],
            )
    assert scope_written
    assert scope_written[0]["allowed_tables"] == ["a.b.c"]
    local = cps.bootstrap_get_connection("conn-1")
    assert "allowed_tables" not in local
    assert out is not None
    assert out["allowed_tables"] == ["a.b.c"]


def test_schedule_store_resolves_connection_id():
    from app.providers.databricks.legacy import schedule_store

    with patch(
        "app.providers.databricks.legacy.config_store.get_table_config",
        return_value=None,
    ):
        cid = schedule_store._resolve_connection_id(
            "databricks",
            "workspace.live_data.table",
            {},
        )
    assert cid is None


def test_control_plane_json_bootstrap_flag():
    from app.providers.databricks.control_plane_store import json_bootstrap_enabled

    assert json_bootstrap_enabled() is True


def test_connections_create_writes_bootstrap_when_delta_unavailable():
    from app.providers.databricks.legacy import connections_store

    with patch(
        "app.providers.databricks.legacy.connections_store.list_connections",
        return_value=[],
    ):
        with patch(
            "app.providers.databricks.legacy.connections_store.write_connection_delta",
            return_value=False,
        ):
            with patch(
                "app.providers.databricks.legacy.connections_store.registry_put_connection",
            ) as bootstrap_put:
                conn = connections_store.create_connection(
                    "databricks",
                    connection_name="Test Conn",
                    environment="DEV",
                )
    bootstrap_put.assert_called_once()
    assert conn["connection_name"] == "Test Conn"
    assert conn["catalog_name"].startswith("dq_data_")
