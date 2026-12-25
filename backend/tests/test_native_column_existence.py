from __future__ import annotations

from unittest.mock import MagicMock

from app.services.dq_runner import (
    _column_existence_validation_result,
    _execute_expectation_via_native_sql,
    _resolve_physical_column_name,
)


def test_resolve_physical_column_name_case_insensitive():
    cols = ["USER_ID", "ORDER_ID", "TENANT"]
    assert _resolve_physical_column_name(cols, "order_id") == "ORDER_ID"
    assert _resolve_physical_column_name(cols, "missing") is None


def test_column_existence_validation_result_fail_includes_missing_columns():
    payload = _column_existence_validation_result(success=False, column="order_id")
    assert payload["success"] is False
    assert payload["result"]["missing_columns"] == ["order_id"]


def test_native_expect_column_to_exist_uses_describe_only():
    engine = MagicMock()
    conn = MagicMock()
    engine.dialect.name = "databricks"
    engine.connect.return_value.__enter__.return_value = conn
    conn.execute.return_value.fetchall.return_value = [
        ("USER_ID", "bigint"),
        ("TENANT", "string"),
    ]

    result = _execute_expectation_via_native_sql(
        engine=engine,
        expectation="expect_column_to_exist",
        column="order_id",
        base_query="SELECT * FROM `workspace`.`synthetic_data`.`user_session_summary`",
        kwargs={},
        table_name="workspace.synthetic_data.user_session_summary",
        dialect_name="databricks",
        cached_column_names=["USER_ID", "TENANT"],
    )

    assert result is not None
    assert result["success"] is False
    assert result["result"]["missing_columns"] == ["order_id"]
    conn.execute.assert_not_called()


def test_native_expect_column_to_exist_falls_back_to_describe_without_cache():
    engine = MagicMock()
    conn = MagicMock()
    engine.dialect.name = "databricks"
    engine.connect.return_value.__enter__.return_value = conn
    conn.execute.return_value.fetchall.return_value = [("ORDER_ID", "bigint")]

    result = _execute_expectation_via_native_sql(
        engine=engine,
        expectation="expect_column_to_exist",
        column="order_id",
        base_query="SELECT * FROM `workspace`.`synthetic_data`.`user_session_summary`",
        kwargs={},
        table_name="workspace.synthetic_data.user_session_summary",
        dialect_name="databricks",
    )

    assert result is not None
    assert result["success"] is True
    sql = str(conn.execute.call_args[0][0])
    assert "DESCRIBE TABLE" in sql
