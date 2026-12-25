"""
Execution-time context for dynamic SQL resolution (Phase 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.core.config import Settings
from app.domain.models import DatasourceType
from app.domain.schemas import ExecutionRequest
from app.services.dynamic_rule_sql.expressions import normalize_as_of_execution_time
from app.services.dynamic_rule_sql.render_sql import Dialect


@dataclass(frozen=True)
class ExecutionContext:
    """Shared anchor for all rules in one table run."""

    as_of: datetime
    execution_timezone: str
    dialect: Dialect
    request_date: date | None = None


def datasource_to_dialect(datasource: str | DatasourceType | None) -> Dialect:
    raw = getattr(datasource, "value", datasource) if datasource is not None else ""
    ds = str(raw or "").strip().lower()
    if ds == "databricks":
        return "databricks"
    if ds == "snowflake":
        return "snowflake"
    if ds == "bigquery":
        return "bigquery"
    return "generic"


def anchor_as_of_datetime(
    *,
    request_date: date | None,
    execution_timezone: str,
    fallback: datetime | None = None,
) -> datetime:
    """Calendar anchor: ``request_date`` at local midnight when set, else fallback/now."""
    if request_date is not None:
        try:
            tz = ZoneInfo(execution_timezone)
            local_midnight = datetime(
                request_date.year,
                request_date.month,
                request_date.day,
                0,
                0,
                0,
                tzinfo=tz,
            )
            return local_midnight.astimezone(timezone.utc)
        except Exception:
            pass
    return normalize_as_of_execution_time(fallback)


def build_execution_context(
    *,
    execution_request: ExecutionRequest | None,
    settings: Settings,
    datasource: str | DatasourceType | None = None,
) -> ExecutionContext:
    tz = (settings.rule_engine_default_tz or "UTC").strip() or "UTC"
    req_date = execution_request.date if execution_request else None
    as_of = anchor_as_of_datetime(request_date=req_date, execution_timezone=tz)
    dialect = datasource_to_dialect(
        datasource or (execution_request.datasource if execution_request else None)
    )
    return ExecutionContext(
        as_of=as_of,
        execution_timezone=tz,
        dialect=dialect,
        request_date=req_date,
    )


def _meta_parameter_block(meta: dict[str, Any], key: str) -> dict[str, Any]:
    block = meta.get(key)
    if isinstance(block, dict):
        return dict(block)
    if isinstance(block, str):
        return _parse_json_object(block)
    return {}


RESERVED_META_KEYS = frozenset(
    {
        "sql_engine_version",
        "parameter_schema",
        "column_types",
        "default_parameters",
        "runtime_parameters",
        "execution_timezone",
        "timezone",
        "incremental",
    }
)


def loose_meta_parameters(rule_meta: dict[str, Any] | None) -> dict[str, Any]:
    """
    Top-level meta keys outside reserved blocks (UI often sets ``pay`` = ``CASH`` directly).
    """
    meta = dict(rule_meta or {})
    out: dict[str, Any] = {}
    for key, val in meta.items():
        if key in RESERVED_META_KEYS:
            continue
        if val is None:
            continue
        out[str(key)] = val if not isinstance(val, str) else val
    return out


def rule_default_parameters(rule_meta: dict[str, Any] | None) -> dict[str, Any]:
    """``default_parameters`` block merged with loose parameter keys on meta."""
    meta = dict(rule_meta or {})
    out = _meta_parameter_block(meta, "default_parameters")
    for key, val in loose_meta_parameters(meta).items():
        out.setdefault(key, val)
    return out


def rule_runtime_parameters(
    rule_meta: dict[str, Any] | None,
    execution_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``runtime_parameters`` from meta, then execution-time overrides."""
    out = _meta_parameter_block(dict(rule_meta or {}), "runtime_parameters")
    if execution_overrides:
        out.update(execution_overrides)
    return out


def _parse_json_object(raw: str) -> dict[str, Any]:
    import json

    try:
        val = json.loads(raw)
        return dict(val) if isinstance(val, dict) else {}
    except Exception:
        return {}
