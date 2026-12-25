"""
Great Expectations executable contract for AI-generated rules.

Ensures AI output is normalized to parameters GX can run before rules enter the registry.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from typing import Any

from app.services.dynamic_rule_sql.expressions import (
    normalize_dynamic_parameter_token,
    resolve_dynamic_parameter_value,
    try_resolve_dynamic_expression,
)
from app.services.ge_rule_validator import VALID_GX_EXPECTATIONS
from app.services.rule_registry import _RULES_BY_ID

logger = logging.getLogger(__name__)

# Expectations that require numeric min_value/max_value (not date tokens).
_NUMERIC_RANGE_EXPECTATIONS = frozenset({
    "expect_column_values_to_be_between",
    "expect_column_min_to_be_between",
    "expect_column_mean_to_be_between",
    "expect_column_median_to_be_between",
    "expect_column_stdev_to_be_between",
    "expect_column_sum_to_be_between",
    "expect_column_proportion_of_non_null_values_to_be_between",
    "expect_column_unique_value_count_to_be_between",
    "expect_column_value_lengths_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_table_column_count_to_be_between",
})

# Date-column freshness: max() of a date/timestamp column within a window.
_DATE_RANGE_EXPECTATIONS = frozenset({
    "expect_column_max_to_be_between",
    "expect_column_min_to_be_between",
})

_SQL_LIKE_BOUND = re.compile(
    r"(current_date\s*\(|dateadd\s*\(|date_sub\s*\(|\$current_date|interval\s+)",
    re.IGNORECASE,
)

_ORCHESTRATION_KWARGS = frozenset({
    "scan_limit",
    "row_condition",
    "condition_parser",
    "mostly",
    "result_format",
    "meta",
})


def ge_ai_executable_contract_prompt() -> str:
    """Compact contract block injected into all AI rule-generation prompts."""
    supported = ", ".join(sorted(VALID_GX_EXPECTATIONS))
    return f"""
# GREAT EXPECTATIONS EXECUTABLE CONTRACT (MANDATORY — RULES THAT FAIL HERE MUST NOT BE OUTPUT)

You may ONLY output expectation_type values from this allowlist:
{supported}

## Parameter rules (GX will reject anything else at runtime)
1. Use exact physical column names from the schema/context (case-sensitive).
2. Put rule arguments in "parameters" (or "kwargs"): column, columns, min_value, max_value, value_set, regex, mostly, etc.
3. Numeric bounds (min_value, max_value, value): must be JSON numbers OR allowlisted date tokens:
   - "current_date", "current_date-7", "current_date+1"
   NEVER: "$CURRENT_DATE", "CURRENT_DATE() - 7 days", SQL, or English phrases.
4. Date / timestamp columns (types containing date, time, timestamp):
   - Freshness / recency: use expect_column_max_to_be_between with date tokens above.
   - Do NOT use expect_column_values_to_be_between with date tokens on date columns.
   - Do NOT use expect_column_mean_to_be_between / expect_column_sum_to_be_between on date columns.
5. Numeric columns (int, float, decimal): use expect_column_values_to_be_between with numeric min/max from profile (P1/P99), not date tokens.
6. ID / key columns: prefer expect_column_values_to_not_be_null and expect_column_values_to_be_unique.
7. Categorical low-cardinality: expect_column_values_to_be_in_set with explicit value_set list.
8. Custom cross-table logic only when native expectations cannot express it: QueryExpectations with valid SQL in "sql".
9. "mostly" must be a number between 0 and 1 (e.g. 0.95).
10. Do not invent columns, expectation types, or parameters not supported by GX.

Output JSON array only:
[{{"expectation_type":"...", "column":"...", "parameters":{{...}}, "reason":"...", "status":"NEW"}}]
"""


def _dtype_category(dtype: str | None) -> str:
    if not dtype:
        return "unknown"
    d = str(dtype).lower()
    if any(t in d for t in ("date", "timestamp", "time")):
        return "datetime"
    if any(t in d for t in ("int", "long", "short", "float", "double", "decimal", "numeric", "number")):
        return "numeric"
    if any(t in d for t in ("string", "varchar", "char", "text", "str")):
        return "string"
    if "bool" in d:
        return "boolean"
    return "unknown"


def _resolve_column_name(col: str | None, schema: dict[str, Any]) -> str | None:
    if not col or not schema:
        return col
    if col in schema:
        return col
    lower = col.lower()
    for k in schema:
        if str(k).lower() == lower:
            return k
    return col


def _normalize_bound_value(raw: Any, *, as_of: datetime, tz: str) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (int, float, bool)):
        return float(raw) if isinstance(raw, bool) else raw
    if isinstance(raw, (date, datetime)):
        return raw
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return None
    token = normalize_dynamic_parameter_token(text)
    if token != text:
        text = token
    if _SQL_LIKE_BOUND.search(str(raw).strip()) and try_resolve_dynamic_expression(
        text, as_of=as_of, execution_timezone=tz
    ) is None:
        return None
    resolved = resolve_dynamic_parameter_value(text, as_of=as_of, execution_timezone=tz)
    if resolved is not None:
        return resolved
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def sanitize_ai_rule(
    rule: dict[str, Any],
    *,
    schema: dict[str, Any] | None = None,
    as_of: datetime | None = None,
    execution_timezone: str = "UTC",
) -> tuple[dict[str, Any] | None, str | None]:
    """
    Normalize one AI rule dict to a GX-executable shape.
    Returns (sanitized_rule, None) or (None, rejection_reason).
    """
    schema = schema or {}
    as_of = as_of or datetime.now(timezone.utc)

    exp = (rule.get("expectation_type") or rule.get("expectation") or "").strip()
    if not exp or exp not in VALID_GX_EXPECTATIONS:
        return None, f"Unsupported expectation '{exp}'"

    col = rule.get("column") or (rule.get("parameters") or {}).get("column")
    params = dict(rule.get("parameters") or rule.get("kwargs") or {})

    if col and "column" not in params:
        params["column"] = col
    if rule.get("columns") and "columns" not in params:
        params["columns"] = rule["columns"]

    # Map UI registry: not_null / be_null use "columns" list
    rule_def = _RULES_BY_ID.get(exp)
    if rule_def:
        required_names = {f.name for f in rule_def.required}
        if "columns" in required_names and params.get("column") and not params.get("columns"):
            params["columns"] = [params.pop("column")]
        if "column" in required_names and params.get("columns") and not params.get("column"):
            cols = params.get("columns")
            if isinstance(cols, list) and cols:
                params["column"] = cols[0]

    col_for_type = params.get("column") or (params.get("columns") or [None])[0]
    if isinstance(col_for_type, list):
        col_for_type = col_for_type[0] if col_for_type else None
    col_resolved = _resolve_column_name(str(col_for_type) if col_for_type else None, schema)
    if col_resolved and col_for_type:
        if params.get("column"):
            params["column"] = col_resolved
        if params.get("columns") and isinstance(params["columns"], list):
            params["columns"] = [
                _resolve_column_name(str(c), schema) or c for c in params["columns"]
            ]

    dtype = None
    if col_resolved and col_resolved.lower() in {k.lower(): v for k, v in schema.items()}:
        for k, v in schema.items():
            if str(k).lower() == str(col_resolved).lower():
                dtype = v.get("type") if isinstance(v, dict) else str(v)
                break
    cat = _dtype_category(dtype)

    # Auto-correct common AI mistake: date freshness via values_to_be_between
    if (
        cat == "datetime"
        and exp == "expect_column_values_to_be_between"
        and any(isinstance(params.get(k), str) for k in ("min_value", "max_value") if params.get(k) is not None)
    ):
        exp = "expect_column_max_to_be_between"
        logger.info("AI contract: remapped %s -> expect_column_max_to_be_between for date column %s", rule.get("expectation_type"), col_resolved)

    if cat == "datetime" and exp in (
        "expect_column_mean_to_be_between",
        "expect_column_sum_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_median_to_be_between",
    ):
        return None, f"Expectation {exp} is not valid for date/timestamp column '{col_resolved}'"

    if cat == "numeric" and exp in _DATE_RANGE_EXPECTATIONS:
        min_v = params.get("min_value")
        max_v = params.get("max_value")
        if isinstance(min_v, str) or isinstance(max_v, str):
            return None, f"Date tokens on numeric column '{col_resolved}' — use expect_column_values_to_be_between with numbers"

    for bound_key in ("min_value", "max_value", "value", "threshold"):
        if bound_key not in params:
            continue
        raw = params[bound_key]
        if raw is None:
            continue
        normalized = _normalize_bound_value(raw, as_of=as_of, tz=execution_timezone)
        if normalized is None and isinstance(raw, str) and raw.strip():
            return None, f"Parameter {bound_key}={raw!r} is not GX-executable (use a number or current_date±N)"
        if normalized is not None:
            if isinstance(normalized, datetime):
                params[bound_key] = normalized.date().isoformat()
            elif isinstance(normalized, date):
                params[bound_key] = normalized.isoformat()
            else:
                params[bound_key] = normalized

    if exp in _NUMERIC_RANGE_EXPECTATIONS:
        for bound_key in ("min_value", "max_value"):
            v = params.get(bound_key)
            if isinstance(v, (date, datetime)):
                return None, f"{exp} requires numeric {bound_key}, not a date (column type={dtype})"

    if "mostly" in params:
        try:
            params["mostly"] = max(0.0, min(float(params["mostly"]), 1.0))
        except (TypeError, ValueError):
            params["mostly"] = 0.95

    min_v, max_v = params.get("min_value"), params.get("max_value")
    if min_v is not None and max_v is not None:
        try:

            def _cmp(v: Any) -> float:
                if isinstance(v, (date, datetime)):
                    d = v.date() if isinstance(v, datetime) else v
                    return float(d.toordinal())
                return float(v)

            if _cmp(min_v) > _cmp(max_v):
                return None, f"min_value ({min_v}) > max_value ({max_v})"
        except (TypeError, ValueError):
            pass

    allowed = set()
    if rule_def:
        allowed = {f.name for f in rule_def.required} | {f.name for f in rule_def.optional}
    allowed |= _ORCHESTRATION_KWARGS
    if exp in ("QueryExpectations", "UnexpectedRowsExpectation"):
        allowed |= {"sql", "assertion", "datasource", "query"}

    cleaned_params = {k: v for k, v in params.items() if k in allowed or not rule_def}

    out = dict(rule)
    out["expectation_type"] = exp
    out["expectation"] = exp
    out["parameters"] = cleaned_params
    out["kwargs"] = cleaned_params
    if col_resolved:
        out["column"] = col_resolved
    cols_out = out.get("columns")
    if isinstance(cols_out, list) and len(cols_out) > 1:
        out.pop("column", None)
    elif out.get("column") and out.get("columns"):
        out.pop("columns", None)
    return out, None


def prepare_ai_rules_for_registry(
    rules: list[dict[str, Any]],
    *,
    schema: dict[str, Any] | None = None,
    execution_timezone: str = "UTC",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Sanitize a batch of AI rules; drop any that cannot be made GX-executable."""
    accepted: list[dict[str, Any]] = []
    rejections: list[str] = []
    as_of = datetime.now(timezone.utc)
    for i, rule in enumerate(rules):
        sanitized, err = sanitize_ai_rule(
            rule,
            schema=schema,
            as_of=as_of,
            execution_timezone=execution_timezone,
        )
        if sanitized is None:
            label = rule.get("expectation_type") or rule.get("expectation") or "?"
            col = rule.get("column") or "?"
            rejections.append(f"Rule[{i}] {label} on '{col}': {err}")
            continue
        accepted.append(sanitized)
    return accepted, rejections


def rule_config_kwargs_executable(rule_kwargs: dict[str, Any], expectation: str) -> tuple[dict[str, Any], str | None]:
    """Last-mile sanitize kwargs on a RuleConfig before persistence."""
    fake = {"expectation_type": expectation, "parameters": dict(rule_kwargs)}
    sanitized, err = sanitize_ai_rule(fake)
    if sanitized is None:
        return rule_kwargs, err
    return sanitized.get("parameters") or sanitized.get("kwargs") or {}, None
