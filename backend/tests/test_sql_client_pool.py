"""Unit tests for DatabricksSqlClient pooling and MERGE (Phase 1)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.providers.databricks.sql_client import DatabricksSqlClient


def test_merge_row_uses_merge_when_enabled(monkeypatch):
    client = DatabricksSqlClient(
        server_hostname="host",
        http_path="/sql/1.0/warehouses/x",
        access_token="token",
    )
    executed: list[str] = []

    def fake_execute(statement, parameters=None):
        executed.append(statement.strip().upper()[:20])

    monkeypatch.setattr(client, "execute", fake_execute)
    monkeypatch.setattr(
        "app.providers.databricks.sql_client._merge_enabled",
        lambda: True,
    )
    client.merge_row(
        "`cat`.`sch`.`tbl`",
        "doc_id",
        {"doc_id": "a", "name": "n"},
    )
    assert executed
    assert executed[0].startswith("MERGE INTO")


def test_pooling_reuses_connection(monkeypatch):
    from app.providers.databricks import sql_client as mod

    mod._POOLS.clear()
    monkeypatch.setattr(mod, "_pooling_enabled", lambda: True)

    connections = []

    class FakeConn:
        def close(self):
            pass

        def cursor(self):
            return MagicMock(__enter__=lambda s: s, __exit__=lambda *a: None)

    def fake_open():
        c = FakeConn()
        connections.append(c)
        return c

    client = DatabricksSqlClient(
        server_hostname="host",
        http_path="/sql/1.0/warehouses/x",
        access_token="token",
    )
    monkeypatch.setattr(client, "_open_connection", fake_open)
    monkeypatch.setattr(client, "validate_configured", lambda: None)

    with client.connect():
        pass
    with client.connect():
        pass
    assert len(connections) == 1
    mod._POOLS.clear()
