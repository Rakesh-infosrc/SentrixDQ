"""
Resolve parameterized SQL at rule execution time (Phase 3).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings, get_settings
from app.domain.models import RuleConfig
from app.services.dynamic_rule_sql.column_types import build_parameter_specs
from app.services.dynamic_rule_sql.engine import resolve_sql_template
from app.services.dynamic_rule_sql.parser import parse_template
from app.services.dynamic_rule_sql.execution_context import (
    ExecutionContext,
    rule_default_parameters,
    rule_runtime_parameters,
)
from app.services.dynamic_rule_sql.models import ParameterSpec
from app.services.dynamic_rule_sql.preview import (
    _classify_resolution_error,
    _json_safe_resolved,
    _template_sha256,
)
from app.services.dynamic_rule_sql.preview_error_codes import UNKNOWN_ERROR, UNSAFE_SQL
from app.services.dynamic_rule_sql.render_sql import Dialect
from app.services.sql_validator import SQLSafetyValidator


@dataclass
class ResolvedRuleSql:
    sql: str | None = None
    sql_template: str | None = None
    resolved_parameters: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    template_hash: str | None = None
    used_dynamic_engine: bool = False


def rule_sql_template(rule: RuleConfig) -> str:
    kwargs = dict(rule.kwargs or {})
    return (kwargs.get("sql_template") or kwargs.get("sql") or "").strip()


def should_use_dynamic_sql_engine(
    rule: RuleConfig,
    template: str,
    *,
    settings: Settings | None = None,
) -> bool:
    settings = settings or get_settings()
    if not settings.rule_sql_template_engine_enabled:
        return False
    if rule.expectation != "QueryExpectations":
        return False
    meta = effective_rule_meta(rule)
    if int(meta.get("sql_engine_version") or 0) >= 1:
        return True
    return "{{" in (template or "")


def effective_rule_meta(rule: RuleConfig) -> dict[str, Any]:
    """
    Rule metadata for dynamic SQL (top-level ``meta`` wins; ``kwargs.meta`` fills gaps for legacy UI saves).
    """
    merged: dict[str, Any] = {}
    kwargs = dict(rule.kwargs or {})
    km = kwargs.get("meta")
    if isinstance(km, dict):
        merged.update(km)
    top = dict(rule.meta or {})
    merged.update(top)
    return merged


def parameter_specs_from_rule_meta(meta: dict[str, Any] | None) -> dict[str, ParameterSpec]:
    raw = (meta or {}).get("parameter_schema")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = None
    if not isinstance(raw, dict):
        return {}
    out: dict[str, ParameterSpec] = {}
    for name, spec in raw.items():
        if not isinstance(spec, dict):
            continue
        ptype = str(spec.get("type") or "string").strip().lower()
        if ptype not in ("string", "integer", "float", "boolean", "date", "timestamp"):
            ptype = "string"
        out[str(name)] = ParameterSpec(
            type=ptype,  # type: ignore[arg-type]
            required=bool(spec.get("required", True)),
        )
    return out


def execution_timezone_for_rule(rule: RuleConfig, ctx: ExecutionContext, settings: Settings) -> str:
    meta = effective_rule_meta(rule)
    tz = meta.get("execution_timezone") or meta.get("timezone")
    if isinstance(tz, str) and tz.strip():
        return tz.strip()
    return ctx.execution_timezone or settings.rule_engine_default_tz or "UTC"


def resolve_rule_sql_for_execution(
    rule: RuleConfig,
    *,
    execution_context: ExecutionContext,
    settings: Settings | None = None,
) -> ResolvedRuleSql:
    settings = settings or get_settings()
    template = rule_sql_template(rule)
    if not template:
        return ResolvedRuleSql(
            errors=[{"code": UNKNOWN_ERROR, "message": "QueryExpectations requires SQL in rule kwargs."}],
        )

    if not should_use_dynamic_sql_engine(rule, template, settings=settings):
        validation = SQLSafetyValidator.validate(template)
        if validation.get("status") == "rejected":
            return ResolvedRuleSql(
                sql_template=template,
                errors=[
                    {
                        "code": UNSAFE_SQL,
                        "message": validation.get("reason") or "SQL rejected by safety validator.",
                    }
                ],
            )
        return ResolvedRuleSql(sql=template, sql_template=template, used_dynamic_engine=False)

    meta = effective_rule_meta(rule)
    tz = execution_timezone_for_rule(rule, execution_context, settings)
    pr = parse_template(template)
    explicit_specs = parameter_specs_from_rule_meta(meta)
    defaults = rule_default_parameters(meta)
    default_str = {
        k: v if isinstance(v, str) else str(v)
        for k, v in defaults.items()
        if v is not None
    }
    specs = build_parameter_specs(
        sorted(set(pr.placeholder_names)),
        meta=meta,
        explicit_specs=explicit_specs,
        default_values=default_str,
    )
    runtime_params = rule_runtime_parameters(meta, None)
    dialect: Dialect = execution_context.dialect

    rr = resolve_sql_template(
        template,
        runtime_params,
        default_parameters=defaults,
        parameter_specs=specs,
        as_of=execution_context.as_of,
        execution_timezone=tz,
        dialect=dialect,
    )

    errors: list[dict[str, str]] = [
        {"code": _classify_resolution_error(msg), "message": msg} for msg in rr.errors
    ]
    resolved_params = _json_safe_resolved(rr.resolved_parameters)
    tmpl_hash = _template_sha256(template)

    if errors:
        return ResolvedRuleSql(
            sql=rr.sql,
            sql_template=template,
            resolved_parameters=resolved_params,
            errors=errors,
            warnings=list(rr.warnings),
            template_hash=tmpl_hash,
            used_dynamic_engine=True,
        )

    resolved_sql = (rr.sql or "").strip()
    if not resolved_sql:
        return ResolvedRuleSql(
            sql_template=template,
            resolved_parameters=resolved_params,
            errors=[{"code": UNKNOWN_ERROR, "message": "Resolved SQL was empty."}],
            warnings=list(rr.warnings),
            template_hash=tmpl_hash,
            used_dynamic_engine=True,
        )

    validation = SQLSafetyValidator.validate(resolved_sql)
    if validation.get("status") == "rejected":
        return ResolvedRuleSql(
            sql=resolved_sql,
            sql_template=template,
            resolved_parameters=resolved_params,
            errors=[
                {
                    "code": UNSAFE_SQL,
                    "message": validation.get("reason") or "SQL rejected by safety validator.",
                }
            ],
            warnings=list(rr.warnings),
            template_hash=tmpl_hash,
            used_dynamic_engine=True,
        )

    return ResolvedRuleSql(
        sql=resolved_sql,
        sql_template=template,
        resolved_parameters=resolved_params,
        warnings=list(rr.warnings),
        template_hash=tmpl_hash,
        used_dynamic_engine=True,
    )
