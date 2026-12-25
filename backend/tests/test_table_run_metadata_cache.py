"""Tests for cached warehouse column type resolution."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.services.dq_runner import _fetch_warehouse_column_type


def test_fetch_warehouse_column_type_uses_cache_without_describe():
    engine = MagicMock()
    cached = {"amount": "decimal(18,2)"}
    observed = _fetch_warehouse_column_type(
        engine,
        "databricks",
        "cat.sch.tbl",
        "AMOUNT",
        cached_column_types=cached,
    )
    assert observed == "decimal(18,2)"
    engine.connect.assert_not_called()
