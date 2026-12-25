"""Execute Spark-migrated GE expectations on Spark via Databricks Connect."""

from __future__ import annotations

import logging
import traceback
import warnings
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.data.spark_migration import SPARK_MIGRATED_EXPECTATIONS, SPARK_MULTI_COLUMN_EXPECTATIONS
from app.domain.models import RuleConfig
from app.services.execution.ge_spark_validator import (
    apply_row_condition_filter,
    build_spark_validator,
    normalize_spark_type_kwargs,
    normalize_validation_result,
)
from app.services.execution.spark_native_expectations import (
    SPARK_NATIVE_EXPECTATIONS,
    execute_native_spark_expectation,
)
from app.services.execution.spark_run_context import SparkRunContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SparkRuleExecutionResult:
    status: str  # PASS|FAIL|ERROR
    details: dict[str, Any]
    unexpected_count: int | None
    total_count: int | None
    actual_value: dict[str, Any] | None = None


def _status_from_success(success: bool) -> str:
    return "PASS" if success else "FAIL"


def _extract_actual_value(details: dict[str, Any]) -> dict[str, Any] | None:
    result = details.get("result")
    if not isinstance(result, dict):
        return None
    out: dict[str, Any] = {}
    for key in (
        "observed_value",
        "unexpected_count",
        "element_count",
        "missing_columns",
        "partial_unexpected_list",
    ):
        if key in result:
            val = result[key]
            if isinstance(val, list) and len(val) > 100:
                out[key] = val[:100]
            else:
                out[key] = val
    return out or None


def _extract_counts(details: dict[str, Any], expectation: str | None = None) -> tuple[int | None, int | None]:
    from app.services.rule_result_presentation import extract_counts

    return extract_counts(details, expectation)


def _resolve_effective_columns(rule: RuleConfig, kwargs: dict[str, Any]) -> list[str]:
    if kwargs.get("columns"):
        return [str(c) for c in kwargs["columns"]]
    if rule.columns:
        return list(rule.columns)
    if kwargs.get("column"):
        return [str(kwargs["column"])]
    if rule.column:
        return [rule.column]
    return []


def _normalize_spark_kwargs(
    expectation: str,
    kwargs: dict[str, Any],
    rule: RuleConfig,
) -> dict[str, Any]:
    out = dict(kwargs)
    if expectation == "expect_select_column_values_to_be_unique_within_record":
        if "columns" in out and "column_list" not in out:
            out["column_list"] = out.pop("columns")
        elif rule.columns and "column_list" not in out:
            out["column_list"] = list(rule.columns)
    if expectation == "expect_multicolumn_sum_to_equal" and rule.columns and "columns" not in out:
        out["columns"] = list(rule.columns)
    return out


def _spark_config_preflight(
    expectation: str,
    kwargs: dict[str, Any],
    rule: RuleConfig,
) -> SparkRuleExecutionResult | None:
    if expectation == "expect_select_column_values_to_be_unique_within_record":
        col_list = kwargs.get("column_list") or rule.columns or []
        if not isinstance(col_list, list):
            col_list = [col_list] if col_list else []
        col_list = [str(c).strip() for c in col_list if c is not None and str(c).strip()]
        if len(col_list) < 2:
            return SparkRuleExecutionResult(
                status="ERROR",
                details={
                    "error": (
                        "expect_select_column_values_to_be_unique_within_record requires "
                        "at least two columns in column_list."
                    ),
                    "hint": (
                        "This expectation checks that values are unique across multiple columns "
                        "within the same row. For a single-column uniqueness check, use "
                        "expect_column_values_to_be_unique instead."
                    ),
                    "column_list": col_list,
                    "expectation": expectation,
                },
                unexpected_count=None,
                total_count=None,
            )
    if expectation == "expect_column_pair_values_A_to_be_greater_than_B":
        if not kwargs.get("column_A") or not kwargs.get("column_B"):
            return SparkRuleExecutionResult(
                status="ERROR",
                details={
                    "error": "column_A and column_B are required.",
                    "expectation": expectation,
                },
                unexpected_count=None,
                total_count=None,
            )
    if expectation == "expect_multicolumn_sum_to_equal":
        cols = kwargs.get("columns") or rule.columns or []
        if not cols:
            return SparkRuleExecutionResult(
                status="ERROR",
                details={
                    "error": "expect_multicolumn_sum_to_equal requires at least one column.",
                    "expectation": expectation,
                },
                unexpected_count=None,
                total_count=None,
            )
        if kwargs.get("sum_total") is None:
            return SparkRuleExecutionResult(
                status="ERROR",
                details={
                    "error": "sum_total is required for expect_multicolumn_sum_to_equal.",
                    "expectation": expectation,
                },
                unexpected_count=None,
                total_count=None,
            )
    return None


def _run_single_spark_expectation(
    handle: Any,
    expectation: str,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    if expectation in ("expect_column_values_to_be_of_type", "expect_column_values_to_be_in_type_list"):
        kwargs = normalize_spark_type_kwargs(kwargs)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=DeprecationWarning)
        warnings.filterwarnings("ignore", category=UserWarning)
        raw = handle.run_expectation(expectation, **kwargs)
    normalized = normalize_validation_result(raw)
    return {"success": normalized["success"], "result": normalized.get("result") or {}}


def _finalize_spark_result(
    result: SparkRuleExecutionResult,
    *,
    api_path: str,
    spark_ctx: SparkRunContext,
) -> SparkRuleExecutionResult:
    details = dict(result.details)
    details["ge_api_path"] = api_path
    details["execution_route"] = "spark"
    details["spark_timings"] = spark_ctx.timings.to_dict()
    return SparkRuleExecutionResult(
        status=result.status,
        details=details,
        unexpected_count=result.unexpected_count,
        total_count=result.total_count,
        actual_value=result.actual_value,
    )


def execute_spark_rule(
    rule: RuleConfig,
    spark_ctx: SparkRunContext,
    *,
    execution_context: Any | None = None,
    settings: Settings | None = None,
) -> SparkRuleExecutionResult:
    """Run one migrated expectation against the lazy Spark batch."""
    _ = execution_context
    settings = settings or get_settings()
    expectation = rule.expectation

    if expectation not in SPARK_MIGRATED_EXPECTATIONS:
        return SparkRuleExecutionResult(
            status="ERROR",
            details={
                "error": f"Expectation {expectation!r} is not enabled for Spark migration.",
                "expectation": expectation,
            },
            unexpected_count=None,
            total_count=None,
        )

    kwargs = dict(rule.kwargs or {})
    kwargs.pop("scan_limit", None)

    if rule.column is not None and "column" not in kwargs:
        kwargs["column"] = rule.column
    if rule.columns is not None and "columns" not in kwargs:
        kwargs["columns"] = rule.columns

    is_table_level = expectation.startswith("expect_table_")
    if is_table_level:
        kwargs.pop("column", None)
        kwargs.pop("columns", None)
        kwargs.pop("row_condition", None)
        kwargs.pop("condition_parser", None)

    kwargs = _normalize_spark_kwargs(expectation, kwargs, rule)
    preflight = _spark_config_preflight(expectation, kwargs, rule)
    if preflight is not None:
        return _finalize_spark_result(
            preflight,
            api_path="spark_config_preflight",
            spark_ctx=spark_ctx,
        )

    try:
        batch = spark_ctx.get_batch()
        df = batch.dataframe
        if df is None:
            raise RuntimeError(batch.note or "Spark dataframe is not available.")

        row_cond = kwargs.get("row_condition")
        if row_cond and not is_table_level:
            df = apply_row_condition_filter(df, row_cond)
            kwargs.pop("row_condition", None)
            kwargs.pop("condition_parser", None)

        columns_list = _resolve_effective_columns(rule, kwargs)
        if columns_list and len(columns_list) == 1 and expectation in SPARK_MULTI_COLUMN_EXPECTATIONS:
            kwargs = {k: v for k, v in kwargs.items() if k != "columns"}
            kwargs["column"] = columns_list[0]

        if expectation in SPARK_NATIVE_EXPECTATIONS:
            ge_result = execute_native_spark_expectation(expectation, df, kwargs)
            result = _spark_dict_to_result(ge_result, rule, expectation)
            return _finalize_spark_result(
                result,
                api_path="spark_native_dataframe",
                spark_ctx=spark_ctx,
            )

        persist = bool(getattr(settings, "dq_spark_persist", False))
        handle = build_spark_validator(df, persist=persist, suite_name=f"dq_{rule.rule_id}")

        if columns_list and expectation in SPARK_MULTI_COLUMN_EXPECTATIONS and len(columns_list) > 1:
            outcomes: list[SparkRuleExecutionResult] = []
            for col in columns_list:
                col_kwargs = {k: v for k, v in kwargs.items() if k != "columns"}
                col_kwargs["column"] = col
                ge_result = _run_single_spark_expectation(handle, expectation, col_kwargs)
                outcomes.append(_spark_dict_to_result(ge_result, rule, expectation))
            aggregated = _aggregate_column_outcomes(outcomes, rule, expectation)
            return _finalize_spark_result(aggregated, api_path=handle.api_path, spark_ctx=spark_ctx)

        ge_result = _run_single_spark_expectation(handle, expectation, kwargs)
        result = _spark_dict_to_result(ge_result, rule, expectation)
        return _finalize_spark_result(result, api_path=handle.api_path, spark_ctx=spark_ctx)

    except Exception as exc:
        logger.warning(
            "[DQ_SPARK] rule %s expectation %s failed: %s",
            rule.rule_id,
            expectation,
            exc,
        )
        return SparkRuleExecutionResult(
            status="ERROR",
            details={
                "error": f"Spark execution failed: {exc}",
                "exception": repr(exc),
                "traceback": traceback.format_exc(),
                "execution_route": "spark",
                "expectation": expectation,
            },
            unexpected_count=None,
            total_count=None,
        )


def _spark_dict_to_result(
    ge_result: dict[str, Any],
    rule: RuleConfig,
    expectation: str,
) -> SparkRuleExecutionResult:
    success = bool(ge_result.get("success"))
    details = dict(ge_result)
    unexpected_count, total_count = _extract_counts(details, expectation)
    actual_value = _extract_actual_value(details)
    if actual_value:
        details.update(actual_value)
    if rule.column:
        details["column"] = rule.column
    elif rule.columns:
        details["columns"] = list(rule.columns)
    return SparkRuleExecutionResult(
        status=_status_from_success(success),
        details=details,
        unexpected_count=unexpected_count,
        total_count=total_count,
        actual_value=actual_value,
    )


def _aggregate_column_outcomes(
    outcomes: list[SparkRuleExecutionResult],
    rule: RuleConfig,
    expectation: str,
) -> SparkRuleExecutionResult:
    any_fail = any(o.status == "FAIL" for o in outcomes)
    any_error = any(o.status == "ERROR" for o in outcomes)
    total_unexp = sum((o.unexpected_count or 0) for o in outcomes)
    total_elems = sum((o.total_count or 0) for o in outcomes)

    if any_error:
        status = "ERROR"
    elif any_fail:
        status = "FAIL"
    else:
        status = "PASS"

    details: dict[str, Any] = {
        "expectation": expectation,
        "execution_route": "spark",
        "multi_column_results": [o.details for o in outcomes],
    }
    if rule.columns:
        details["columns"] = list(rule.columns)

    return SparkRuleExecutionResult(
        status=status,
        details=details,
        unexpected_count=total_unexp if total_unexp else None,
        total_count=total_elems if total_elems else None,
        actual_value=None,
    )
