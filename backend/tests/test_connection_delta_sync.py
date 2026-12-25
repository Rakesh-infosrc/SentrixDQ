"""Tests for post-provision Delta sync (connection_secrets + connections)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def test_registry_put_connection_always_writes(tmp_path, monkeypatch):
    from app.providers.databricks import control_plane_store as cps

    conn_path = tmp_path / "databricks_connections.json"
    monkeypatch.setattr(cps, "CONNECTIONS_BOOTSTRAP_PATH", conn_path)
    monkeypatch.setenv("DATABRICKS_JSON_BOOTSTRAP", "false")

    cps.registry_put_connection(
        {
            "id": "conn-1",
            "datasource": "databricks",
            "connection_name": "Test",
            "catalog_name": "dq_data_abc123",
        }
    )
    assert conn_path.exists()
    docs = cps.bootstrap_list_connections("databricks")
    assert len(docs) == 1
    assert docs[0]["catalog_name"] == "dq_data_abc123"


def test_sync_connection_credentials_to_delta_calls_persist_helpers():
    from app.providers.databricks.connection_registry import sync_connection_credentials_to_delta

    meta = {
        "id": "conn-1",
        "datasource": "databricks",
        "connection_name": "Test",
        "catalog_name": "dq_data_abc123",
    }
    creds = {
        "server_hostname": "adb.example.com",
        "http_path": "/sql/1.0/warehouses/x",
        "access_token": "pat",
    }
    with patch(
        "app.providers.databricks.connection_registry.persist_connection_secret_ref"
    ) as secret_mock:
        with patch(
            "app.providers.databricks.connection_registry.persist_connection_metadata"
        ) as meta_mock:
            with patch(
                "app.providers.databricks.connection_registry.get_connection_metadata",
                return_value=meta,
            ):
                with patch(
                    "app.providers.databricks.control_plane_store.registry_put_connection"
                ) as reg_mock:
                    with patch(
                        "app.providers.databricks.control_plane_store.clear_discovery_cache"
                    ):
                        sync_connection_credentials_to_delta(
                            connection_id="conn-1",
                            connector="databricks",
                            credentials=creds,
                            metadata=meta,
                            catalog="dq_data_abc123",
                        )
    secret_mock.assert_called_once()
    meta_mock.assert_called_once()
    reg_mock.assert_called_once()
