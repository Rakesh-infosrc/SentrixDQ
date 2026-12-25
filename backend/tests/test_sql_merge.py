"""Unit tests for SQL MERGE builder (Phase 1)."""

from __future__ import annotations

from app.providers.databricks.sql_merge import build_merge_upsert_sql, merge_row_parameters


def test_build_merge_upsert_sql_includes_key_and_columns():
    sql = build_merge_upsert_sql(
        "`cat`.`sch`.`tbl`",
        "doc_id",
        ["doc_id", "name", "value"],
    )
    upper = sql.upper()
    assert "MERGE INTO" in upper
    assert "WHEN MATCHED" in upper
    assert "WHEN NOT MATCHED" in upper
    assert "`DOC_ID`" in upper


def test_merge_row_parameters_order():
    row = {"doc_id": "a", "name": "n", "value": 1}
    params = merge_row_parameters(row, ["doc_id", "name", "value"])
    assert params == ("a", "n", 1)
