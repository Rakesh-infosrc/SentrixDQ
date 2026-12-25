"""Unit tests for Connect-safe native Spark expectation implementations."""

from app.services.execution.spark_native_expectations import (
    SPARK_NATIVE_EXPECTATIONS,
    _coerce_float,
    _normalize_value_set,
    execute_native_spark_expectation,
)


def test_native_expectation_registry_count():
    assert len(SPARK_NATIVE_EXPECTATIONS) == 20


def test_coerce_float_handles_strings():
    assert _coerce_float("86400") == 86400.0


def test_normalize_value_set():
    assert _normalize_value_set(["beam", 1]) == {"beam", "1"}


def test_distinct_values_in_set_logic():
    class _Row:
        def __init__(self, value):
            self._value = value

        def __getitem__(self, idx):
            return self._value

    class _DF:
        def select(self, *_cols):
            return self

        def where(self, *_args):
            return self

        def distinct(self):
            return self

        def limit(self, _n):
            return self

        def collect(self):
            return [_Row("beam")]

    result = execute_native_spark_expectation(
        "expect_column_distinct_values_to_be_in_set",
        _DF(),
        {"column": "TENANT", "value_set": ["beam"]},
    )
    assert result["success"] is True


def test_min_between_logic():
    class _DF:
        def agg(self, _expr):
            return self

        def collect(self):
            return [{"observed": "12.5"}]

    result = execute_native_spark_expectation(
        "expect_column_min_to_be_between",
        _DF(),
        {"column": "CONTENT_SECONDS_WATCHED", "min_value": 0, "max_value": 86400},
    )
    assert result["success"] is True
    assert result["result"]["observed_value"] == 12.5


def test_table_column_count_equal_uses_schema_only():
    class _DF:
        columns = ["a", "b", "c"]

    result = execute_native_spark_expectation(
        "expect_table_column_count_to_equal",
        _DF(),
        {"value": 3},
    )
    assert result["success"] is True
    assert result["result"]["observed_value"] == 3


def test_table_columns_match_set_detects_missing_and_extra():
    class _DF:
        columns = ["a", "b", "extra"]

    result = execute_native_spark_expectation(
        "expect_table_columns_to_match_set",
        _DF(),
        {"column_set": ["a", "b", "c"]},
    )
    assert result["success"] is False
    assert result["result"]["missing_columns"] == ["c"]
    assert result["result"]["partial_unexpected_list"] == ["extra"]
    assert result["result"]["details"]["validation_mode"] == "warehouse_schema"


def test_table_columns_match_ordered_list():
    class _DF:
        columns = ["a", "b"]

    pass_result = execute_native_spark_expectation(
        "expect_table_columns_to_match_ordered_list",
        _DF(),
        {"column_list": ["a", "b"]},
    )
    fail_result = execute_native_spark_expectation(
        "expect_table_columns_to_match_ordered_list",
        _DF(),
        {"column_list": ["b", "a"]},
    )
    assert pass_result["success"] is True
    assert fail_result["success"] is False


def test_proportion_non_null_logic():
    class _DF:
        def agg(self, *_exprs):
            return self

        def collect(self):
            return [{"total": 100, "non_null": 95}]

    result = execute_native_spark_expectation(
        "expect_column_proportion_of_non_null_values_to_be_between",
        _DF(),
        {"column": "TENANT", "min_value": 0.9, "max_value": 1.0},
    )
    assert result["success"] is True
    assert result["result"]["observed_value"] == 0.95
    assert result["result"]["element_count"] == 100


def test_mean_between_logic():
    class _DF:
        def agg(self, _expr):
            return self

        def collect(self):
            return [{"observed": "42.0"}]

    result = execute_native_spark_expectation(
        "expect_column_mean_to_be_between",
        _DF(),
        {"column": "CONTENT_SECONDS_WATCHED", "min_value": 0, "max_value": 100},
    )
    assert result["success"] is True
    assert result["result"]["observed_value"] == 42.0


def test_within_record_unique_logic():
    class _DF:
        def __init__(self):
            self._invalid = False

        def filter(self, _expr):
            self._invalid = True
            return self

        def count(self):
            return 3 if not self._invalid else 1

    df = _DF()
    result = execute_native_spark_expectation(
        "expect_select_column_values_to_be_unique_within_record",
        df,
        {"column_list": ["USER_ID", "USER_ID_STR"]},
    )
    assert result["success"] is False
    assert result["result"]["element_count"] == 3
    assert result["result"]["unexpected_count"] == 1


def test_pair_greater_than_logic():
    class _DF:
        def __init__(self):
            self._invalid = False

        def filter(self, _expr):
            self._invalid = True
            return self

        def count(self):
            return 10 if not self._invalid else 2

    result = execute_native_spark_expectation(
        "expect_column_pair_values_A_to_be_greater_than_B",
        _DF(),
        {"column_A": "CONTENT_SECONDS_WATCHED", "column_B": "AD_SECONDS_WATCHED"},
    )
    assert result["success"] is False
    assert result["result"]["unexpected_count"] == 2


def test_multicolumn_sum_logic():
    class _DF:
        def __init__(self):
            self._invalid = False

        def filter(self, _expr):
            self._invalid = True
            return self

        def count(self):
            return 5 if not self._invalid else 1

    result = execute_native_spark_expectation(
        "expect_multicolumn_sum_to_equal",
        _DF(),
        {"columns": ["A", "B"], "sum_total": 100},
    )
    assert result["success"] is False
    assert result["result"]["unexpected_count"] == 1
