"""
Stateless preview: resolve template → typed SQL → zero-trust safety check. No warehouse I/O.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, Literal

from app.services.dynamic_rule_sql.column_types import build_parameter_specs
from app.services.dynamic_rule_sql.engine import resolve_sql_template
from app.services.dynamic_rule_sql.expressions import (
    normalize_as_of_execution_time,
    try_resolve_dynamic_expression,
    validate_execution_timezone,
)
from app.services.dynamic_rule_sql.models import ParameterSpec
from app.services.dynamic_rule_sql.parser import parse_template
from app.services.dynamic_rule_sql.preview_error_codes import (
    INVALID_EXPRESSION,
    INVALID_TIMEZONE,
    MISSING_PARAMETER,
    OPTIONAL_PARAMETER_UNSUPPORTED,
    RENDER_ERROR,
    TEMPLATE_PARSE_ERROR,
    UNKNOWN_ERROR,
    UNSAFE_SQL,
    UNRESOLVED_PLACEHOLDER,
)
from app.services.dynamic_rule_sql.render_sql import Dialect
from app.services.sql_validator import SQLSafetyValidator

_INCREMENTAL_TOKEN = re.compile(
    r"\b(partition|ingestion_date|event_date|\bingestion\b|batch_id|batch_date|watermark"
    r"|load_date|snapshot_date|snapshot|\bdelta\b)\b",
    re.IGNORECASE,
)


def _merge_string_parameters(
    default_parameters: Mapping[str, Any] | None,
    parameters: Mapping[str, Any],
) -> dict[str, str]:
    merged: dict[str, str] = {}
    for k, v in (default_parameters or {}).items():
        merged[str(k)] = v if isinstance(v, str) else str(v)
    for k, v in (parameters or {}).items():
        merged[str(k)] = v if isinstance(v, str) else str(v)
    return merged


def _classify_resolution_error(message: str) -> str:
    if "timezone" in message.lower() or "Unknown IANA" in message:
        return INVALID_TIMEZONE
    if "Missing required parameter" in message:
        return MISSING_PARAMETER
    if "Phase 1: optional parameter" in message:
        return OPTIONAL_PARAMETER_UNSUPPORTED
    if "Expression result type" in message:
        return INVALID_EXPRESSION
    if "Rendered SQL still contains" in message or "Unresolved placeholder" in message:
        return UNRESOLVED_PLACEHOLDER
    if message.startswith("Render failed"):
        return RENDER_ERROR
    if message.startswith("Parameter "):
        return INVALID_EXPRESSION if "Expression result" in message else RENDER_ERROR
    return UNKNOWN_ERROR


def _classify_parser_error(message: str) -> str:
    _ = message
    return TEMPLATE_PARSE_ERROR


def _template_sha256(template: str) -> str | None:
    raw = template.encode("utf-8")
    return hashlib.sha256(raw).hexdigest() if raw else None


def _incremental_hint(sql_template: str, placeholder_names: tuple[str, ...]) -> bool:
    if _INCREMENTAL_TOKEN.search(sql_template):
        return True
    for pname in placeholder_names:
        pn = pname.lower()
        hints = ("partition", "ingestion", "batch", "run_date", "watermark", "snapshot")
        if any(h in pn for h in hints) or pn.endswith("_dt") or pn in ("dt", "ds"):
            return True
    return False


def _json_safe_resolved(values: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in values.items():
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, date):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


def _finalize(
    valid: bool,
    resolved_sql: str | None,
    resolved_parameters: dict[str, Any],
    warnings: list[str],
    errors: list[dict[str, str]],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    return {
        "valid": valid,
        "resolved_sql": resolved_sql,
        "resolved_parameters": resolved_parameters,
        "warnings": warnings,
        "errors": errors,
        "metadata": metadata,
    }


def _metadata_payload(
    *,
    dialect: str,
    timezone: str,
    placeholder_count: int,
    expression_count: int,
    incremental_detected: bool,
    template_hash: str | None,
) -> dict[str, Any]:
    return {
        "dialect": dialect,
        "timezone": timezone,
        "placeholder_count": placeholder_count,
        "expression_count": expression_count,
        "incremental_detected": incremental_detected,
        "template_hash": template_hash,
    }


def preview_sql_template(
    *,
    sql_template: str,
    parameters: Mapping[str, Any],
    parameter_schema: Mapping[str, ParameterSpec] | None = None,
    default_parameters: Mapping[str, Any] | None = None,
    column_types: Mapping[str, str] | None = None,
    execution_timezone: str = "UTC",
    as_of: datetime | None = None,
    dialect: Literal["generic", "snowflake", "databricks", "bigquery"] = "generic",
) -> dict[str, Any]:
    """
    Build preview payload (dict shaped for ``DynamicRuleSqlPreviewResponse``).
    Errors use stable ``preview_error_codes`` values.
    """
    rendered_at = normalize_as_of_execution_time(as_of)
    warnings: list[str] = []
    errors_s: list[dict[str, str]] = []

    tmpl_hash = _template_sha256(sql_template)

    tz_err = validate_execution_timezone(execution_timezone)
    if tz_err:
        errors_s.append({"code": INVALID_TIMEZONE, "message": tz_err})
        return _finalize(
            False,
            None,
            {},
            warnings,
            errors_s,
            _metadata_payload(
                dialect=dialect,
                timezone=execution_timezone,
                placeholder_count=0,
                expression_count=0,
                incremental_detected=False,
                template_hash=tmpl_hash,
            ),
        )

    pr = parse_template(sql_template)
    warnings.extend(list(pr.warnings))
    placeholder_count = len(set(pr.placeholder_names))
    inc_hint = _incremental_hint(sql_template, pr.placeholder_names)
    specs = dict(parameter_schema or {})
    merged = _merge_string_parameters(default_parameters, parameters)
    meta_for_infer: dict[str, Any] = {}
    if column_types:
        meta_for_infer["column_types"] = dict(column_types)
    specs = build_parameter_specs(
        sorted(set(pr.placeholder_names)),
        meta=meta_for_infer,
        explicit_specs=specs,
        default_values={k: str(v).strip() for k, v in merged.items() if v is not None},
    )

    expr_count = 0
    if placeholder_count > 0:
        for pname in sorted(set(pr.placeholder_names)):
            if pname not in merged:
                continue
            raw_in = merged[pname].strip()
            if (
                try_resolve_dynamic_expression(raw_in, as_of=rendered_at, execution_timezone=execution_timezone)
                is not None
            ):
                expr_count += 1

    for pe in pr.errors:
        errors_s.append({"code": _classify_parser_error(pe), "message": pe})

    md_base = _metadata_payload(
        dialect=dialect,
        timezone=execution_timezone,
        placeholder_count=placeholder_count,
        expression_count=expr_count,
        incremental_detected=inc_hint,
        template_hash=tmpl_hash,
    )
    md_base["inferred_parameter_types"] = {name: spec.type for name, spec in specs.items()}

    if errors_s:
        return _finalize(False, None, {}, warnings, errors_s, md_base)

    dcast: Dialect = dialect  # type: ignore[assignment]
    rr = resolve_sql_template(
        sql_template,
        parameters,
        default_parameters=default_parameters,
        parameter_specs=specs,
        as_of=as_of,
        execution_timezone=execution_timezone,
        dialect=dcast,
    )
    warnings.extend(rr.warnings)

    for re_msg in rr.errors:
        errors_s.append({"code": _classify_resolution_error(re_msg), "message": re_msg})

    resolved_params = _json_safe_resolved(rr.resolved_parameters)

    if errors_s:
        return _finalize(
            False,
            rr.sql,
            resolved_params,
            warnings,
            errors_s,
            md_base,
        )

    resolved_sql = rr.sql
    if not resolved_sql:
        errors_s.append({"code": UNKNOWN_ERROR, "message": "Resolved SQL was empty."})
        return _finalize(False, None, resolved_params, warnings, errors_s, md_base)

    validation = SQLSafetyValidator.validate(resolved_sql)
    if validation.get("status") == "rejected":
        errors_s.append(
            {
                "code": UNSAFE_SQL,
                "message": validation.get("reason") or "SQL rejected by safety validator.",
            }
        )
        return _finalize(False, resolved_sql, resolved_params, warnings, errors_s, md_base)

    return _finalize(True, resolved_sql, resolved_params, warnings, [], md_base)
