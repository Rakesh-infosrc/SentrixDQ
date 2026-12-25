"""
Orchestrates parse → parameter merge → expression resolution → safe SQL render.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping

from app.services.dynamic_rule_sql.expressions import (
    infer_parameter_type_from_expression,
    normalize_as_of_execution_time,
    try_resolve_dynamic_expression,
    validate_execution_timezone,
)
from app.services.dynamic_rule_sql.models import ParameterSpec, ResolutionResult
from app.services.dynamic_rule_sql.parser import PLACEHOLDER_PATTERN, parse_template
from app.services.dynamic_rule_sql.render_sql import Dialect, render_scalar


def _coerce_non_expression_value(raw: str, param_type: str) -> Any:
    pt = param_type.strip().lower()
    t = raw.strip()
    if pt == "string":
        return raw
    if pt == "integer":
        return int(t)
    if pt == "float":
        return float(t)
    if pt == "boolean":
        tl = t.lower()
        if tl in ("true", "1", "yes", "y"):
            return True
        if tl in ("false", "0", "no", "n"):
            return False
        raise ValueError(f"Invalid boolean: {raw!r}")
    if pt == "date":
        return date.fromisoformat(t[:10])
    if pt == "timestamp":
        s = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    raise ValueError(f"Unknown parameter type for coercion: {param_type!r}")


def _value_matches_resolved_type(value: Any, param_type: str) -> bool:
    pt = param_type.strip().lower()
    if pt == "string":
        return isinstance(value, str)
    if pt == "integer":
        return type(value) is int
    if pt == "float":
        return isinstance(value, float) or type(value) is int
    if pt == "boolean":
        return isinstance(value, bool)
    if pt == "date":
        return isinstance(value, date) and not isinstance(value, datetime)
    if pt == "timestamp":
        return isinstance(value, datetime)
    return False


def resolve_sql_template(
    template: str,
    runtime_parameters: Mapping[str, Any],
    *,
    default_parameters: Mapping[str, Any] | None = None,
    parameter_specs: Mapping[str, ParameterSpec] | None = None,
    as_of: datetime | None = None,
    execution_timezone: str = "UTC",
    dialect: Dialect = "generic",
) -> ResolutionResult:
    """
    Resolve ``{{name}}`` placeholders using merged parameters and allowlisted expressions.

    Merge order for values: ``default_parameters`` then ``runtime_parameters`` (runtime wins).

    Expressions (e.g. ``current_date-1``) are detected before literal coercion only when the
    **entire** trimmed string matches an allowlisted pattern.
    """
    rendered_at = normalize_as_of_execution_time(as_of)
    result = ResolutionResult(sql=None, rendered_at=rendered_at)

    tz_err = validate_execution_timezone(execution_timezone)
    if tz_err:
        result.errors.append(tz_err)
        return result

    pr = parse_template(template)
    result.warnings.extend(pr.warnings)
    result.errors.extend(pr.errors)
    if result.errors:
        return result

    defaults = dict(default_parameters or {})
    overrides = dict(runtime_parameters or {})
    merged: dict[str, str] = {}
    for k, v in defaults.items():
        merged[str(k)] = v if isinstance(v, str) else str(v)
    for k, v in overrides.items():
        merged[str(k)] = v if isinstance(v, str) else str(v)

    specs = dict(parameter_specs or {})
    resolved_values: dict[str, Any] = {}
    render_types: dict[str, str] = {}

    placeholder_set = sorted(set(pr.placeholder_names))
    for pname in placeholder_set:
        spec = specs.get(pname, ParameterSpec())
        if pname not in merged:
            if spec.required:
                result.errors.append(f"Missing required parameter: {pname!r}")
            else:
                result.errors.append(f"Phase 1: optional parameter {pname!r} is not supported.")
            continue
        raw_input = merged[pname].strip()

        dyn = try_resolve_dynamic_expression(
            raw_input, as_of=rendered_at, execution_timezone=execution_timezone
        )
        try:
            effective_type = spec.type
            if dyn is not None:
                val = dyn
                if not _value_matches_resolved_type(val, effective_type):
                    inferred = infer_parameter_type_from_expression(raw_input)
                    if inferred and _value_matches_resolved_type(val, inferred):
                        effective_type = inferred  # type: ignore[assignment]
                    else:
                        result.errors.append(
                            f"Expression result type for {pname!r} does not match declared type "
                            f"{spec.type!r} (resolved {type(val).__name__})."
                        )
                        continue
            else:
                val = _coerce_non_expression_value(raw_input, spec.type)
        except Exception as exc:
            result.errors.append(f"Parameter {pname!r}: {exc}")
            continue
        resolved_values[pname] = val
        render_types[pname] = effective_type

    if result.errors:
        return result

    out_chunks: list[str] = []
    for seg in pr.segments:
        if seg.kind == "text":
            out_chunks.append(seg.value)
            continue
        pname = seg.value
        if pname not in resolved_values:
            result.errors.append(f"Unresolved placeholder {pname!r} (missing value after validation).")
            return result
        try:
            frag = render_scalar(
                resolved_values[pname],
                render_types.get(pname, specs.get(pname, ParameterSpec()).type),
                dialect,
            )
        except Exception as exc:
            result.errors.append(f"Render failed for {pname!r}: {exc}")
            return result
        out_chunks.append(frag)

    sql = "".join(out_chunks)
    if PLACEHOLDER_PATTERN.search(sql):
        result.errors.append("Rendered SQL still contains `{{...}}` placeholders.")
        return result

    result.sql = sql
    result.resolved_parameters = resolved_values
    return result
