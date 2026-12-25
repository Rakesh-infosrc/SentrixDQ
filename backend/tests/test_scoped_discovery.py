"""Tests for scoped table discovery."""

from __future__ import annotations

from unittest.mock import patch


def test_scoped_discovery_targets_individual_schemas():
    from app.services.catalog.scoped_discovery_service import discover_tables_for_connection

    conn = {
        "id": "conn-1",
        "scope_enabled": True,
        "allowed_databases": [],
        "allowed_schemas": ["sales_medallian.bronze", "sales_medallian.gold"],
        "allowed_tables": [],
    }
    calls: list[tuple] = []

    def fake_discover(ds, creds, schema, database=None, cache_key=None):
        calls.append((database, schema))
        return {
            "tables": [
                {
                    "table_name": f"{database}.{schema}.tbl_{schema}",
                    "catalog": database,
                    "schema": schema,
                }
            ]
        }

    with patch(
        "app.api.routes_integrations_connections._discover_tables",
        side_effect=fake_discover,
    ):
        rows = discover_tables_for_connection("databricks", {"token": "x"}, conn)

    assert ("sales_medallian", "bronze") in calls
    assert ("sales_medallian", "gold") in calls
    assert len(rows) == 2
    assert all("sales_medallian" in r["table_name"] for r in rows)


def test_scope_filter_is_case_insensitive():
    from app.services.catalog.connection_scope_filter import filter_discovered_tables_by_connection_scope

    conn = {
        "scope_enabled": True,
        "allowed_databases": [],
        "allowed_schemas": ["Sales_Medallian.Gold"],
        "allowed_tables": [],
    }
    tables = [
        {
            "catalog": "sales_medallian",
            "schema": "gold",
            "table_name": "sales_medallian.gold.fact_sales",
        }
    ]
    out = filter_discovered_tables_by_connection_scope(tables, conn)
    assert len(out) == 1
