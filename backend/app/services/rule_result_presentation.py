"""
Human-readable rule execution results for every expectation family.

GE returns different shapes per expectation (row scans vs proportions vs aggregates).
This module classifies expectations, extracts counts correctly, and builds UI-friendly
metrics + explanations.
"""
from __future__ import annotations

from typing import Any

PROPORTION_EXPECTATIONS = frozenset(
    {
        "expect_column_proportion_of_non_null_values_to_be_between",
    }
)

AGGREGATE_METRIC_EXPECTATIONS = frozenset(
    {
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
        "expect_column_unique_value_count_to_be_between",
    }
)

TABLE_METRIC_EXPECTATIONS = frozenset(
    {
        "expect_table_row_count_to_be_between",
        "expect_table_row_count_to_equal",
        "expect_table_column_count_to_be_between",
        "expect_table_column_count_to_equal",
    }
)

SCHEMA_EXPECTATIONS = frozenset(
    {
        "expect_column_to_exist",
        "expect_table_columns_to_match_ordered_list",
        "expect_table_columns_to_match_set",
    }
)

# Native SQL on Databricks checks warehouse DDL type — not per-row value types.
TYPE_SCHEMA_EXPECTATIONS = frozenset(
    {
        "expect_column_values_to_be_of_type",
        "expect_column_values_to_be_in_type_list",
    }
)

DISTINCT_EXPECTATIONS = frozenset(
    {
        "expect_column_distinct_values_to_be_in_set",
        "expect_column_distinct_values_to_contain_set",
        "expect_column_distinct_values_to_equal_set",
    }
)

QUERY_EXPECTATIONS = frozenset({"QueryExpectations"})

_METRIC_LABELS: dict[str, str] = {
    "expect_column_min_to_be_between": "Observed minimum",
    "expect_column_max_to_be_between": "Observed maximum",
    "expect_column_mean_to_be_between": "Observed mean",
    "expect_column_median_to_be_between": "Observed median",
    "expect_column_stdev_to_be_between": "Observed standard deviation",
    "expect_column_sum_to_be_between": "Observed sum",
    "expect_column_unique_value_count_to_be_between": "Distinct value count",
    "expect_table_row_count_to_be_between": "Table row count",
    "expect_table_row_count_to_equal": "Table row count",
    "expect_table_column_count_to_be_between": "Column count",
    "expect_table_column_count_to_equal": "Column count",
}


def _safe_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt_num(n: int | float | None) -> str:
    if n is None:
        return "—"
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.4g}"
    return f"{int(n):,}"


def _fmt_percent(fraction: float | None) -> str:
    if fraction is None:
        return "—"
    return f"{fraction * 100:.2f}%"


def _fmt_range(min_v: Any, max_v: Any, *, as_percent: bool = False) -> str:
    lo = _safe_float(min_v)
    hi = _safe_float(max_v)
    if lo is None and hi is None:
        return "—"
    if as_percent:
        left = _fmt_percent(lo) if lo is not None else "—"
        right = _fmt_percent(hi) if hi is not None else "—"
        return f"{left} – {right}"
    left = _fmt_num(lo) if lo is not None else "—"
    right = _fmt_num(hi) if hi is not None else "—"
    return f"{left} – {right}"


def _result_inner_details(result: dict[str, Any]) -> dict[str, Any]:
    inner = result.get("details")
    return inner if isinstance(inner, dict) else {}


def is_warehouse_schema_validation(
    expectation: str | None,
    details: dict[str, Any] | None = None,
) -> bool:
    """True when the run validated catalog/schema metadata only (no data row scan)."""
    details = details or {}
    result = _result_dict(details)
    inner = _result_inner_details(result)
    if inner.get("validation_mode") == "warehouse_schema":
        return True
    exp = expectation or ""
    return exp in SCHEMA_EXPECTATIONS


def resolve_display_mode(expectation: str | None, details: dict[str, Any] | None = None) -> str:
    """Classify how results should be shown; respects native schema-only validation payloads."""
    exp = expectation or ""
    details = details or {}
    if is_warehouse_schema_validation(exp, details):
        if exp in TYPE_SCHEMA_EXPECTATIONS:
            return "column_type_schema"
        return "schema"
    return classify_display_mode(exp)


def classify_display_mode(expectation: str | None) -> str:
    exp = expectation or ""
    if exp in PROPORTION_EXPECTATIONS:
        return "proportion"
    if exp in AGGREGATE_METRIC_EXPECTATIONS:
        return "aggregate"
    if exp in TABLE_METRIC_EXPECTATIONS:
        return "table_metric"
    if exp in SCHEMA_EXPECTATIONS:
        return "schema"
    if exp in DISTINCT_EXPECTATIONS:
        return "distinct"
    if exp in QUERY_EXPECTATIONS:
        return "query"
    if exp.startswith("expect_table_"):
        return "table_metric"
    return "row_scan"


def extract_counts(
    details: dict[str, Any],
    expectation: str | None = None,
) -> tuple[int | None, int | None]:
    """
    Extract (unexpected_count, total_count) from a GE result-like structure.

    Never treats proportion/aggregate observed_value (e.g. 1.0 = 100%) as row count.
    """
    result = details.get("result")
    if not isinstance(result, dict):
        return None, None

    exp = (
        expectation
        or details.get("expectation")
        or (details.get("expectation_config") or {}).get("expectation_type")
    )
    if is_warehouse_schema_validation(exp, details):
        unexp = _safe_int(result.get("unexpected_count"))
        if unexp is None and details.get("success"):
            unexp = 0
        return unexp, None

    mode = classify_display_mode(exp)
    unexpected_count = _safe_int(result.get("unexpected_count"))
    observed = result.get("observed_value")

    if mode == "proportion" or mode == "aggregate":
        total_count = _safe_int(result.get("element_count") or result.get("row_count"))
    elif mode == "table_metric" and exp in (
        "expect_table_row_count_to_be_between",
        "expect_table_row_count_to_equal",
    ):
        total_count = _safe_int(observed) if _safe_int(observed) is not None else _safe_int(
            result.get("element_count") or result.get("row_count")
        )
    elif mode == "schema":
        total_count = None
    elif mode == "query":
        total_count = _safe_int(result.get("element_count") or observed)
    else:
        total_count = _safe_int(
            result.get("element_count") or result.get("row_count") or result.get("column_count")
        )

    if unexpected_count is None and details.get("success") is True:
        unexpected_count = 0

    return unexpected_count, total_count


def _result_dict(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    result = details.get("result")
    return result if isinstance(result, dict) else details


def _column_label(rule_column: str | None, rule_columns: list[str] | None) -> str | None:
    if rule_column:
        return rule_column
    if rule_columns:
        return ", ".join(rule_columns)
    return None


def _metric(key: str, label: str, value: str, raw_value: Any = None) -> dict[str, Any]:
    item: dict[str, Any] = {"key": key, "label": label, "value": value}
    if raw_value is not None:
        item["raw_value"] = raw_value
    return item


def build_result_presentation(
    *,
    expectation: str,
    status: str,
    kwargs: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    unexpected_count: int | None = None,
    total_count: int | None = None,
    column: str | None = None,
    columns: list[str] | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    """Build UI-friendly metrics and explanation for a rule run."""
    kwargs = kwargs or {}
    details = details or {}
    result = _result_dict(details)
    inner_details = _result_inner_details(result)
    mode = resolve_display_mode(expectation, details)
    col = _column_label(column, columns) or _column_label(
        details.get("column"),
        details.get("columns") if isinstance(details.get("columns"), list) else None,
    )
    observed = result.get("observed_value", details.get("observed_value"))
    status_u = (status or "").upper()

    metrics: list[dict[str, Any]] = []
    explanation = ""
    show_row_counts = mode == "row_scan"
    rows_checked = total_count
    rows_failed = unexpected_count
    rows_passed: int | None = None
    if rows_checked is not None and rows_failed is not None:
        rows_passed = max(rows_checked - rows_failed, 0)

    if status_u == "ERROR":
        explanation = f"Error — rule execution failed: {error_message or 'unknown error'}"
        return {
            "display_mode": mode,
            "metrics": metrics,
            "explanation": explanation,
            "show_row_counts": False,
        }

    if status_u == "SKIPPED":
        explanation = (
            "Skipped — the job did not run in the warehouse, so this rule was not evaluated."
        )
        return {
            "display_mode": mode,
            "metrics": metrics,
            "explanation": explanation,
            "show_row_counts": False,
        }

    if mode == "proportion":
        show_row_counts = False
        prop = _safe_float(observed)
        min_v = kwargs.get("min_value")
        max_v = kwargs.get("max_value")
        values_n = _safe_int(result.get("element_count")) or total_count
        metrics = [
            _metric("observed_proportion", "Non-null proportion", _fmt_percent(prop), prop),
            _metric("expected_range", "Required range", _fmt_range(min_v, max_v, as_percent=True)),
        ]
        if values_n is not None:
            metrics.append(_metric("values_evaluated", "Values evaluated", _fmt_num(values_n), values_n))
        col_part = f" in column '{col}'" if col else ""
        if status_u == "PASS":
            explanation = (
                f"PASSED: {_fmt_percent(prop)} of values{col_part} are non-null"
                + (f" ({_fmt_num(values_n)} values evaluated)." if values_n else ".")
                + f" Required range: {_fmt_range(min_v, max_v, as_percent=True)}."
            )
        else:
            explanation = (
                f"FAILED: {_fmt_percent(prop)} of values{col_part} are non-null"
                + (f" ({_fmt_num(values_n)} values evaluated)." if values_n else ".")
                + f" Required range: {_fmt_range(min_v, max_v, as_percent=True)}."
            )

    elif mode == "aggregate":
        show_row_counts = False
        min_v = kwargs.get("min_value")
        max_v = kwargs.get("max_value")
        metric_label = _METRIC_LABELS.get(expectation, "Observed value")
        obs_display = _fmt_num(_safe_float(observed)) if observed is not None else "—"
        values_n = _safe_int(result.get("element_count")) or total_count
        metrics = [
            _metric("observed_metric", metric_label, obs_display, observed),
            _metric("expected_range", "Required range", _fmt_range(min_v, max_v)),
        ]
        if values_n is not None:
            metrics.append(_metric("values_evaluated", "Values used", _fmt_num(values_n), values_n))
        col_part = f" for column '{col}'" if col else ""
        verb = "PASSED" if status_u == "PASS" else "FAILED"
        explanation = (
            f"{verb}: {metric_label.lower()}{col_part} is {obs_display}. "
            f"Required range: {_fmt_range(min_v, max_v)}."
        )

    elif mode == "table_metric":
        show_row_counts = False
        min_v = kwargs.get("min_value")
        max_v = kwargs.get("max_value")
        exact = kwargs.get("value")
        metric_label = _METRIC_LABELS.get(expectation, "Observed value")
        obs_display = _fmt_num(_safe_int(observed) if _safe_int(observed) is not None else _safe_float(observed))
        metrics = [_metric("observed_metric", metric_label, obs_display, observed)]
        if expectation.endswith("_to_equal") and exact is not None:
            metrics.append(_metric("expected_value", "Expected value", _fmt_num(_safe_int(exact) or exact)))
        elif min_v is not None or max_v is not None:
            metrics.append(_metric("expected_range", "Required range", _fmt_range(min_v, max_v)))
        verb = "PASSED" if status_u == "PASS" else "FAILED"
        if expectation.endswith("_to_equal") and exact is not None:
            explanation = f"{verb}: {metric_label.lower()} is {obs_display} (expected {_fmt_num(exact)})."
        else:
            explanation = (
                f"{verb}: {metric_label.lower()} is {obs_display}. "
                f"Required range: {_fmt_range(min_v, max_v)}."
            )

    elif mode == "column_type_schema":
        show_row_counts = False
        rows_checked = None
        rows_failed = None
        rows_passed = None
        col_name = col or inner_details.get("column") or kwargs.get("column") or "column"
        observed_type = observed if observed is not None else inner_details.get("observed_type")
        expected_type = inner_details.get("expected_type") or kwargs.get("type_")
        if expectation == "expect_column_values_to_be_in_type_list":
            tl = kwargs.get("type_list")
            if tl is not None:
                expected_type = ", ".join(str(t) for t in tl) if isinstance(tl, list) else str(tl)
        obs_display = str(observed_type) if observed_type is not None else "—"
        exp_display = str(expected_type) if expected_type is not None else "—"
        metrics = [
            _metric("column", "Column", str(col_name)),
            _metric("observed_type", "Warehouse type", obs_display, observed_type),
            _metric("expected_type", "Expected type(s)", exp_display, expected_type),
            _metric("check_type", "Check type", "Schema metadata (no row scan)"),
        ]
        row_cond = kwargs.get("row_condition")
        filter_note = ""
        if row_cond and str(row_cond).strip():
            filter_note = (
                " Row filter was not applied — this rule checks the warehouse column type only, not filtered rows."
            )
        verb = "PASSED" if status_u == "PASS" else "FAILED"
        if status_u == "PASS":
            explanation = (
                f"{verb}: Column '{col_name}' has warehouse type {obs_display!r} "
                f"(expected {exp_display!r}). No data rows were scanned.{filter_note}"
            )
        else:
            explanation = (
                f"{verb}: Column '{col_name}' has warehouse type {obs_display!r}, "
                f"but the rule expects {exp_display!r}.{filter_note}"
            )

    elif mode == "schema":
        show_row_counts = False
        rows_checked = None
        rows_failed = None
        rows_passed = None
        if expectation == "expect_column_to_exist":
            col_name = col or kwargs.get("column") or inner_details.get("column") or "column"
            physical = inner_details.get("physical_column")
            metrics = [_metric("column", "Column checked", str(col_name))]
            if physical and str(physical) != str(col_name):
                metrics.append(_metric("physical_column", "Physical name", str(physical), physical))
            metrics.append(_metric("check_type", "Check type", "Schema metadata (no row scan)"))
            if status_u == "PASS":
                explanation = (
                    f"PASSED: Column '{col_name}' exists in the table schema (metadata check — no data rows scanned)."
                )
            else:
                missing = result.get("missing_columns") or details.get("missing_columns") or [col_name]
                explanation = f"FAILED: Column '{col_name}' is missing from the table schema. Missing: {missing}."
        else:
            metrics = [_metric("check_type", "Check type", "Column list match (schema metadata)")]
            if status_u == "PASS":
                explanation = "PASSED: Table columns match the expected list (schema metadata check — no data rows scanned)."
            else:
                explanation = "FAILED: Table columns do not match the expected list."

    elif mode == "distinct":
        show_row_counts = False
        distinct_n = _safe_int(observed) if _safe_int(observed) is not None else None
        if distinct_n is not None:
            metrics.append(_metric("distinct_count", "Distinct values", _fmt_num(distinct_n), distinct_n))
        value_set = kwargs.get("value_set")
        if value_set is not None:
            preview = value_set if isinstance(value_set, list) else [value_set]
            shown = ", ".join(str(v) for v in preview[:8])
            if len(preview) > 8:
                shown += f", … (+{len(preview) - 8} more)"
            metrics.append(_metric("expected_set", "Expected set", shown))
        col_part = f" in column '{col}'" if col else ""
        verb = "PASSED" if status_u == "PASS" else "FAILED"
        explanation = f"{verb}: Distinct values{col_part} satisfy the set rule."

    elif mode == "query":
        show_row_counts = False
        assert_mode = (kwargs.get("assertion") or {}).get("assertMode") or kwargs.get("assert_mode")
        obs_display = _fmt_num(_safe_int(observed) if _safe_int(observed) is not None else observed)
        metrics = [_metric("query_result", "Query result", obs_display, observed)]
        if assert_mode:
            metrics.append(_metric("assert_mode", "Assertion mode", str(assert_mode)))
        verb = "PASSED" if status_u == "PASS" else "FAILED"
        explanation = f"{verb}: Custom SQL query returned {obs_display}."

    else:
        # row_scan — per-value expectations
        show_row_counts = True
        mostly = kwargs.get("mostly")
        if rows_checked is not None:
            metrics.append(_metric("rows_checked", "Rows checked", _fmt_num(rows_checked), rows_checked))
        if rows_failed is not None:
            metrics.append(_metric("rows_failed", "Rows failed", _fmt_num(rows_failed), rows_failed))
        if rows_passed is not None:
            metrics.append(_metric("rows_passed", "Rows passed", _fmt_num(rows_passed), rows_passed))

        detail_hints = {
            "expect_column_values_to_not_be_null": "no null values",
            "expect_column_values_to_be_null": "all values were null",
            "expect_column_values_to_be_unique": "no duplicate values",
            "expect_column_values_to_be_between": "values within range",
            "expect_column_values_to_be_in_set": "values in allowed set",
            "expect_column_values_to_match_regex": "values matched regex",
            "expect_column_values_to_match_like_pattern": "values matched pattern",
            "expect_column_values_to_be_of_type": "values matched expected type",
            "expect_column_values_to_be_in_type_list": "values matched expected types",
        }
        hint = detail_hints.get(expectation, "rule conditions")
        col_part = f" in column '{col}'" if col else ""

        if status_u == "PASS" and rows_checked and rows_failed and mostly is not None:
            try:
                mostly_val = float(mostly)
                allowed_fail_pct = (1.0 - mostly_val) * 100.0
                observed_fail_pct = (rows_failed / rows_checked) * 100.0
                explanation = (
                    f"PASSED: Out of {_fmt_num(rows_checked)} rows, {_fmt_num(rows_failed)} failed{col_part} "
                    f"({observed_fail_pct:.2f}% failure rate). Allowed threshold: {allowed_fail_pct:g}% — within limit."
                )
            except (TypeError, ValueError):
                explanation = (
                    f"PASSED: All {_fmt_num(rows_checked)} rows satisfied the rule ({hint}){col_part}."
                )
        elif status_u == "PASS":
            if rows_checked == 0:
                explanation = (
                    f"PASSED: No rows matched the row filter{col_part}; the rule had no rows to evaluate ({hint})."
                )
            elif rows_checked:
                explanation = (
                    f"PASSED: All {_fmt_num(rows_checked)} rows satisfied the rule ({hint}){col_part}."
                )
            else:
                explanation = f"PASSED: All rows satisfied the rule ({hint}){col_part}."
        elif rows_checked is not None and rows_failed is not None:
            explanation = (
                f"FAILED: Out of {_fmt_num(rows_checked)} rows, {_fmt_num(rows_failed)} failed the rule ({hint}){col_part}."
            )
        else:
            explanation = f"FAILED: Some rows did not satisfy the rule ({hint}){col_part}."

        # Type mismatch — clearer message
        if expectation in (
            "expect_column_values_to_be_of_type",
            "expect_column_values_to_be_in_type_list",
        ) and status_u == "FAIL":
            expected = kwargs.get("type_")
            if expectation == "expect_column_values_to_be_in_type_list":
                tl = kwargs.get("type_list")
                expected = ", ".join(str(t) for t in tl) if isinstance(tl, list) else expected
            if observed is not None:
                explanation = (
                    f"FAILED: Column {col!r} is {observed!r} in the catalog, but the rule expects {expected!r}."
                )

    return {
        "display_mode": mode,
        "metrics": metrics,
        "explanation": explanation,
        "show_row_counts": show_row_counts,
        "rows_checked": rows_checked if show_row_counts else None,
        "rows_failed": rows_failed if show_row_counts else None,
        "rows_passed": rows_passed if show_row_counts else None,
    }
