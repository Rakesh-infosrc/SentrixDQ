"""
Map warehouse column types → dynamic SQL parameter types; infer schema from table columns.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from app.services.dynamic_rule_sql.expressions import infer_parameter_type_from_expression
from app.services.dynamic_rule_sql.models import ParameterSpec

ParameterType = Literal["string", "integer", "float", "boolean", "date", "timestamp"]


def warehouse_type_to_parameter_type(warehouse_type: str | None) -> ParameterType:
    """Map a warehouse ``data_type`` string to a dynamic-SQL parameter type."""
    if not warehouse_type:
        return "string"
    t = re.sub(r"\([^)]*\)", "", str(warehouse_type).lower().strip())
    if not t:
        return "string"
    if "bool" in t:
        return "boolean"
    if "timestamp" in t or "datetime" in t:
        return "timestamp"
    if t == "date" or (t.startswith("date") and "time" not in t):
        return "date"
    if any(tok in t for tok in ("int", "bigint", "smallint", "tinyint", "long", "short", "byte")):
        if "interval" not in t and "point" not in t:
            return "integer"
    if any(tok in t for tok in ("float", "double", "decimal", "numeric", "real", "number")):
        return "float"
    return "string"


def column_types_from_meta(meta: dict[str, Any] | None) -> dict[str, str]:
    """Read ``column_types`` block from rule meta (name → warehouse type)."""
    raw = (meta or {}).get("column_types")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = None
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for name, typ in raw.items():
        if name and typ is not None:
            out[str(name)] = str(typ)
    return out


def _normalize_column_key(name: str) -> str:
    """Case- and separator-insensitive key (``OrderDate`` ≡ ``order_date``)."""
    return re.sub(r"[_\s]+", "", str(name).strip().lower())


def _column_lookup(column_types: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Normalized name → (canonical name, warehouse type)."""
    out: dict[str, tuple[str, str]] = {}
    for name, typ in column_types.items():
        key = _normalize_column_key(name)
        if key:
            out[key] = (name, typ)
    return out


def match_column_warehouse_type(
    placeholder_name: str,
    column_types: dict[str, str],
) -> str | None:
    """Return warehouse type when placeholder matches a table column name."""
    lookup = _column_lookup(column_types)
    key = _normalize_column_key(placeholder_name)
    hit = lookup.get(key)
    return hit[1] if hit else None


def infer_parameter_type_for_placeholder(
    placeholder_name: str,
    *,
    column_types: dict[str, str] | None = None,
    default_value: str | None = None,
) -> ParameterType | None:
    """
    Infer parameter type: column schema → expression token → None (caller uses string default).
    """
    if column_types:
        wh = match_column_warehouse_type(placeholder_name, column_types)
        if wh:
            return warehouse_type_to_parameter_type(wh)
    if default_value is not None:
        return infer_parameter_type_from_expression(str(default_value))
    return None


def build_parameter_specs(
    placeholder_names: list[str],
    *,
    meta: dict[str, Any] | None = None,
    explicit_specs: dict[str, ParameterSpec] | None = None,
    default_values: dict[str, str] | None = None,
) -> dict[str, ParameterSpec]:
    """
    Merge explicit ``parameter_schema`` with column types and expression hints.

    Priority: explicit non-string schema > column type > expression > default string.
    """
    specs = dict(explicit_specs or {})
    column_types = column_types_from_meta(meta)
    defaults = dict(default_values or {})

    for pname in placeholder_names:
        existing = specs.get(pname)
        if existing and existing.type != "string":
            continue

        raw_default = defaults.get(pname)
        if isinstance(raw_default, str):
            raw_default = raw_default.strip()
        else:
            raw_default = None

        inferred = infer_parameter_type_for_placeholder(
            pname,
            column_types=column_types or None,
            default_value=raw_default,
        )
        if not inferred:
            if pname not in specs:
                specs[pname] = ParameterSpec()
            continue

        specs[pname] = ParameterSpec(type=inferred, required=existing.required if existing else True)

    return specs
