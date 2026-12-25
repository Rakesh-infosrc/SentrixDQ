"""Native Spark DataFrame implementations for GE expectations unsupported on Databricks Connect."""

from __future__ import annotations

from typing import Any

# GE 1.18 + Spark Connect lacks map metrics for LIKE patterns and RDD-backed distinct checks.
# Phase 3a table schema rules use df.columns only (no row scan).
SPARK_NATIVE_EXPECTATIONS: frozenset[str] = frozenset(
    {
        "expect_column_values_to_match_like_pattern",
        "expect_column_values_to_match_like_pattern_list",
        "expect_column_values_to_not_match_like_pattern",
        "expect_column_values_to_not_match_like_pattern_list",
        "expect_column_distinct_values_to_be_in_set",
        "expect_column_distinct_values_to_contain_set",
        "expect_column_distinct_values_to_equal_set",
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
        "expect_column_proportion_of_non_null_values_to_be_between",
        "expect_table_column_count_to_equal",
        "expect_table_columns_to_match_ordered_list",
        "expect_table_columns_to_match_set",
        "expect_select_column_values_to_be_unique_within_record",
        "expect_column_pair_values_A_to_be_greater_than_B",
        "expect_multicolumn_sum_to_equal",
    }
)

_TABLE_SCHEMA_NATIVE: frozenset[str] = frozenset(
    {
        "expect_table_column_count_to_equal",
        "expect_table_columns_to_match_ordered_list",
        "expect_table_columns_to_match_set",
    }
)

_AGGREGATE_BETWEEN_NATIVE: frozenset[str] = frozenset(
    {
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
    }
)

_MULTICOLUMN_NATIVE: frozenset[str] = frozenset(
    {
        "expect_select_column_values_to_be_unique_within_record",
        "expect_column_pair_values_A_to_be_greater_than_B",
        "expect_multicolumn_sum_to_equal",
    }
)


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _normalize_value_set(value_set: Any) -> set[str]:
    if not isinstance(value_set, (list, tuple, set, frozenset)):
        return set()
    return {str(v) for v in value_set}


def _distinct_values(df: Any, column: str) -> set[str]:
    from pyspark.sql import functions as F

    rows = df.select(column).where(F.col(column).isNotNull()).distinct().limit(10_000).collect()
    return {str(row[0]) for row in rows}


def _ge_result(success: bool, *, element_count: int = 0, unexpected_count: int = 0, **extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "element_count": element_count,
        "unexpected_count": unexpected_count,
    }
    result.update(extra)
    return {"success": success, "result": result}


def _value_in_bounds(
    observed_num: float | None,
    min_bound: float | None,
    max_bound: float | None,
) -> bool:
    if observed_num is None:
        return False
    if min_bound is not None and max_bound is not None:
        return min_bound <= observed_num <= max_bound
    if min_bound is not None:
        return observed_num >= min_bound
    if max_bound is not None:
        return observed_num <= max_bound
    return True


def _aggregate_between_result(observed_num: float | None, kwargs: dict[str, Any]) -> dict[str, Any]:
    success = _value_in_bounds(
        observed_num,
        _coerce_float(kwargs.get("min_value")),
        _coerce_float(kwargs.get("max_value")),
    )
    return _ge_result(
        success,
        observed_value=observed_num,
        element_count=1,
        unexpected_count=0 if success else 1,
    )


def _aggregate_observed(df: Any, column: str, expectation: str) -> float | None:
    from pyspark.sql import functions as F

    col = F.col(column)
    if expectation == "expect_column_min_to_be_between":
        expr = F.min(col)
    elif expectation == "expect_column_max_to_be_between":
        expr = F.max(col)
    elif expectation == "expect_column_mean_to_be_between":
        expr = F.avg(col)
    elif expectation == "expect_column_median_to_be_between":
        expr = F.percentile_approx(col, 0.5)
    elif expectation == "expect_column_stdev_to_be_between":
        expr = F.stddev(col)
    elif expectation == "expect_column_sum_to_be_between":
        expr = F.sum(col)
    else:
        raise ValueError(f"No aggregate observed helper for {expectation!r}")
    observed = df.agg(expr.alias("observed")).collect()[0]["observed"]
    return _coerce_float(observed)


def _resolve_column_list(kwargs: dict[str, Any]) -> list[str]:
    raw = kwargs.get("column_list") or kwargs.get("columns") or []
    if not isinstance(raw, list):
        raw = [raw] if raw else []
    return [str(c).strip() for c in raw if c is not None and str(c).strip()]


def _finish_row_scan(df: Any, invalid_expr: Any, mostly: float) -> dict[str, Any]:
    element_count = df.count()
    unexpected = df.filter(invalid_expr).count()
    if mostly < 1.0:
        success = ((element_count - unexpected) / max(element_count, 1)) >= mostly
    else:
        success = unexpected == 0
    return _ge_result(
        success,
        element_count=element_count,
        unexpected_count=unexpected,
    )


def _execute_multicolumn_native(
    expectation: str,
    df: Any,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    from pyspark.sql import functions as F

    mostly = float(kwargs.get("mostly", 1.0))

    if expectation == "expect_select_column_values_to_be_unique_within_record":
        column_list = _resolve_column_list(kwargs)
        if len(column_list) < 2:
            raise ValueError(
                "expect_select_column_values_to_be_unique_within_record requires "
                "at least two columns in column_list."
            )
        values = F.array(*[F.col(c) for c in column_list])
        invalid = F.size(F.array_distinct(values)) < F.size(values)
        return _finish_row_scan(df, invalid, mostly)

    if expectation == "expect_column_pair_values_A_to_be_greater_than_B":
        column_a = str(kwargs.get("column_A") or "")
        column_b = str(kwargs.get("column_B") or "")
        if not column_a or not column_b:
            raise ValueError("column_A and column_B are required.")
        a = F.col(column_a)
        b = F.col(column_b)
        if bool(kwargs.get("or_equal", False)):
            invalid = a < b
        else:
            invalid = a <= b
        return _finish_row_scan(df, invalid, mostly)

    if expectation == "expect_multicolumn_sum_to_equal":
        column_list = _resolve_column_list(kwargs)
        if not column_list:
            raise ValueError("expect_multicolumn_sum_to_equal requires at least one column.")
        sum_total = _coerce_float(kwargs.get("sum_total"))
        if sum_total is None:
            raise ValueError("sum_total is required.")
        sum_expr = F.lit(0.0)
        for col_name in column_list:
            sum_expr = sum_expr + F.coalesce(F.col(col_name).cast("double"), F.lit(0.0))
        invalid = sum_expr != F.lit(sum_total)
        return _finish_row_scan(df, invalid, mostly)

    raise ValueError(f"No multicolumn native implementation for {expectation!r}")


def _table_columns(df: Any) -> list[str]:
    columns = getattr(df, "columns", None)
    if columns is None:
        raise ValueError("Spark DataFrame has no columns metadata.")
    return [str(c) for c in columns]


def _execute_table_schema_native(
    expectation: str,
    df: Any,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    observed_cols = _table_columns(df)

    if expectation == "expect_table_column_count_to_equal":
        expected = int(kwargs["value"])
        observed = len(observed_cols)
        success = observed == expected
        return _ge_result(
            success,
            observed_value=observed,
            element_count=1,
            unexpected_count=0 if success else 1,
        )

    if expectation == "expect_table_columns_to_match_set":
        expected_set = {str(c) for c in (kwargs.get("column_set") or [])}
        observed_set = set(observed_cols)
        missing = sorted(expected_set - observed_set)
        extra = sorted(observed_set - expected_set)
        success = not missing and not extra
        result_extra: dict[str, Any] = {
            "observed_value": observed_cols,
            "details": {"validation_mode": "warehouse_schema"},
        }
        if missing:
            result_extra["missing_columns"] = missing
        if extra:
            result_extra["partial_unexpected_list"] = extra
        return _ge_result(
            success,
            element_count=len(observed_cols),
            unexpected_count=len(missing) + len(extra),
            **result_extra,
        )

    if expectation == "expect_table_columns_to_match_ordered_list":
        expected_list = [str(c) for c in (kwargs.get("column_list") or [])]
        success = observed_cols == expected_list
        result_extra = {
            "observed_value": observed_cols,
            "details": {"validation_mode": "warehouse_schema"},
        }
        if not success:
            result_extra["partial_unexpected_list"] = observed_cols
        return _ge_result(
            success,
            element_count=len(observed_cols),
            unexpected_count=0 if success else 1,
            **result_extra,
        )

    raise ValueError(f"No table-schema native implementation for {expectation!r}")


def execute_native_spark_expectation(
    expectation: str,
    df: Any,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Run a Connect-safe Spark implementation returning a GE-compatible result dict."""
    from pyspark.sql import functions as F

    if expectation in _TABLE_SCHEMA_NATIVE:
        return _execute_table_schema_native(expectation, df, kwargs)

    if expectation in _MULTICOLUMN_NATIVE:
        return _execute_multicolumn_native(expectation, df, kwargs)

    column = str(kwargs.get("column") or "")
    if not column:
        raise ValueError(f"{expectation} requires a column.")

    mostly = float(kwargs.get("mostly", 1.0))

    if expectation == "expect_column_values_to_match_like_pattern":
        pattern = str(kwargs.get("like_pattern") or "")
        valid = F.col(column).isNotNull() & F.col(column).like(pattern)
        unexpected = df.filter(~valid).count()
        element_count = df.count()
    elif expectation == "expect_column_values_to_not_match_like_pattern":
        pattern = str(kwargs.get("like_pattern") or "")
        unexpected = df.filter(F.col(column).like(pattern)).count()
        element_count = df.count()
    elif expectation == "expect_column_values_to_match_like_pattern_list":
        patterns = list(kwargs.get("like_pattern_list") or [])
        if not patterns:
            raise ValueError("like_pattern_list is required.")
        match_expr = None
        for pattern in patterns:
            expr = F.col(column).like(str(pattern))
            match_expr = expr if match_expr is None else (match_expr | expr)
        valid = F.col(column).isNotNull() & match_expr
        unexpected = df.filter(~valid).count()
        element_count = df.count()
    elif expectation == "expect_column_values_to_not_match_like_pattern_list":
        patterns = list(kwargs.get("like_pattern_list") or [])
        if not patterns:
            raise ValueError("like_pattern_list is required.")
        match_expr = None
        for pattern in patterns:
            expr = F.col(column).like(str(pattern))
            match_expr = expr if match_expr is None else (match_expr | expr)
        unexpected = df.filter(match_expr).count()
        element_count = df.count()
    elif expectation == "expect_column_distinct_values_to_be_in_set":
        allowed = _normalize_value_set(kwargs.get("value_set"))
        observed = _distinct_values(df, column)
        unexpected_values = sorted(observed - allowed)
        success = len(unexpected_values) == 0
        return _ge_result(
            success,
            observed_value=sorted(observed),
            element_count=len(observed),
            unexpected_count=len(unexpected_values),
            partial_unexpected_list=unexpected_values[:20],
        )
    elif expectation == "expect_column_distinct_values_to_contain_set":
        required = _normalize_value_set(kwargs.get("value_set"))
        observed = _distinct_values(df, column)
        missing = sorted(required - observed)
        success = len(missing) == 0
        return _ge_result(
            success,
            observed_value=sorted(observed),
            element_count=len(observed),
            unexpected_count=len(missing),
            partial_unexpected_list=missing[:20],
        )
    elif expectation == "expect_column_distinct_values_to_equal_set":
        expected = _normalize_value_set(kwargs.get("value_set"))
        observed = _distinct_values(df, column)
        symmetric_diff = observed ^ expected
        success = len(symmetric_diff) == 0
        return _ge_result(
            success,
            observed_value=sorted(observed),
            element_count=len(observed),
            unexpected_count=len(symmetric_diff),
            partial_unexpected_list=sorted(symmetric_diff)[:20],
        )
    elif expectation == "expect_column_proportion_of_non_null_values_to_be_between":
        row = df.agg(
            F.count(F.lit(1)).alias("total"),
            F.count(F.col(column)).alias("non_null"),
        ).collect()[0]
        total = int(row["total"] or 0)
        non_null = int(row["non_null"] or 0)
        observed = (non_null / total) if total > 0 else None
        success = _value_in_bounds(
            observed,
            _coerce_float(kwargs.get("min_value")),
            _coerce_float(kwargs.get("max_value")),
        )
        return _ge_result(
            success,
            observed_value=observed,
            element_count=total,
            unexpected_count=0 if success else 1,
        )
    elif expectation in _AGGREGATE_BETWEEN_NATIVE:
        observed_num = _aggregate_observed(df, column, expectation)
        return _aggregate_between_result(observed_num, kwargs)
    else:
        raise ValueError(f"No native Spark implementation for {expectation!r}")

    if mostly < 1.0:
        success = ((element_count - unexpected) / max(element_count, 1)) >= mostly
    else:
        success = unexpected == 0
    return _ge_result(
        success,
        element_count=element_count,
        unexpected_count=unexpected,
    )
