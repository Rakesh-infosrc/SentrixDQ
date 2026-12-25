"""Tests for per-request Unity Catalog / DESCRIBE DETAIL deduplication."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.lineage.request_lineage_cache import (
    RequestLineageCache,
    request_lineage_cache_scope,
)


def test_request_cache_dedupes_upstream_queries():
    cache = RequestLineageCache()
    key = cache.upstream_key("conn-1", "catalog.schema.table")
    rows = [{"id": "catalog.schema.up", "type": "table"}]
    cache.set(key, rows)
    assert cache.get(key) == rows
    assert cache.get(key) == rows
    stats = cache.stats()
    assert stats["hits"] >= 1


def test_lineage_service_uses_request_cache_for_upstream():
    from app.services.lineage_service import LineageService

    with request_lineage_cache_scope() as cache:
        svc = LineageService("databricks", "conn-a")
        cursor = MagicMock()
        cursor.fetchall.return_value = [("parent.tbl", None, None)]

        first = svc._get_upstream_for_table(cursor, "child.tbl")
        second = svc._get_upstream_for_table(cursor, "child.tbl")

        assert first == second
        assert cursor.execute.call_count == 1
        assert cache.stats()["hits"] >= 1


def test_lineage_service_describe_detail_cached_once():
    from app.services.lineage_service import LineageService

    with request_lineage_cache_scope():
        svc = LineageService("databricks", "conn-b")
        cursor = MagicMock()
        cursor.fetchone.return_value = ("fmt", "name", "x", "y", "s3://loc", "c", "m", 0, 1, 2)

        row1 = svc._fetch_describe_detail_row(cursor, "cat.sch.t")
        row2 = svc._fetch_describe_detail_row(cursor, "cat.sch.t")

        assert row1 == row2
        assert cursor.execute.call_count == 1


def test_snapshot_materialize_called_from_build_lineage_graph():
    from app.services.lineage_service import LineageService

    with request_lineage_cache_scope():
        svc = LineageService("databricks", "conn-c")

        def fake_upstream(cur, table):
            if table == "anchor":
                return [{"id": "up.t", "type": "table"}]
            return []

        def fake_downstream(cur, table):
            if table == "anchor":
                return [{"id": "down.t", "type": "table"}]
            return []

        with patch.object(svc, "_get_credentials", return_value={"host": "h", "token": "t", "http_path": "/p"}):
            with patch("app.services.lineage_service.sql.connect") as mock_connect:
                mock_conn = MagicMock()
                mock_cur = MagicMock()
                mock_connect.return_value.__enter__.return_value = mock_conn
                mock_conn.cursor.return_value.__enter__.return_value = mock_cur
                with patch.object(svc, "_get_upstream_for_table", side_effect=fake_upstream):
                    with patch.object(svc, "_get_downstream_for_table", side_effect=fake_downstream):
                        with patch.object(svc, "_get_column_upstreams", return_value={}):
                            with patch.object(svc, "snapshot_cached_table_lineage") as snap:
                                svc.build_lineage_graph("anchor", max_depth=1, enrich_dq_stats=False)
                                snap.assert_called_once()
