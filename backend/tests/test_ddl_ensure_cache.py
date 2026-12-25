"""Tests for in-process DDL ensure memoization."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.providers.databricks.ddl import clear_ddl_ensure_cache, ensure_table, mark_catalog_ddl_ensured


def test_ensure_table_runs_ddl_once_per_process():
    clear_ddl_ensure_cache()
    client = MagicMock()
    ensure_table(client, "dq_test", "snapshots", "lineage_snapshots")
    ensure_table(client, "dq_test", "snapshots", "lineage_snapshots")
    assert client.execute.call_count == 2  # schema + table once


def test_mark_catalog_ddl_ensured_skips_subsequent_ensure():
    clear_ddl_ensure_cache()
    client = MagicMock()
    mark_catalog_ddl_ensured("dq_test")
    ensure_table(client, "dq_test", "snapshots", "lineage_snapshots")
    client.execute.assert_not_called()
