"""
ODCS (Open Data Contract Standard v2/v3) Rule Generator (DQX-inspired).

Parses ODCS YAML/JSON data contracts, extracting schema column guarantees,
constraints (required, unique, min/max, enum, regex), and slaProperties (latency)
into DQ-databricks-main executable rules.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import yaml

_MINUTES_PER_UNIT = {
    "min": 1,
    "minute": 1,
    "minutes": 1,
    "h": 60,
    "hr": 60,
    "hour": 60,
    "hours": 60,
    "d": 1440,
    "day": 1440,
    "days": 1440,
    "wk": 10080,
    "week": 10080,
    "weeks": 10080,
}


def parse_odcs_contract(contract_text: str, *, target_table: str | None = None) -> dict[str, Any]:
    """Parse ODCS YAML/JSON text and return generated rules + contract summary."""
    raw = (contract_text or "").strip()
    if not raw:
        raise ValueError("Empty ODCS contract payload.")
    try:
        doc = json.loads(raw) if raw.startswith("{") else yaml.safe_load(raw)
    except Exception as e:
        raise ValueError(f"Failed to parse ODCS YAML/JSON: {e}") from e
    if not isinstance(doc, dict):
        raise ValueError("ODCS contract root must be a YAML/JSON object.")

    schema_objs = doc.get("schema") or []
    if isinstance(schema_objs, dict):
        # Support v2 models-style dict as well
        schema_objs = [{"name": k, "properties": list((v or {}).get("fields", {}).values())} for k, v in schema_objs.items()]
    if not isinstance(schema_objs, list):
        schema_objs = []

    rules: list[dict[str, Any]] = []
    discovered_cols: list[str] = []

    def _add_rule(
        expectation_type: str,
        *,
        column: str | None = None,
        columns: list[str] | None = None,
        parameters: dict[str, Any],
        reason: str,
        severity: str = "HIGH",
        metric_group: str = "validity_pattern",
        rule_name: str | None = None,
    ) -> None:
        item: dict[str, Any] = {
            "rule_id": f"odcs-{uuid4().hex[:8]}",
            "rule_name": rule_name or f"ODCS: {expectation_type} ({column or ', '.join(columns or []) or 'table'})",
            "expectation_type": expectation_type,
            "expectation": expectation_type,
            "parameters": parameters,
            "kwargs": parameters,
            "reason": reason,
            "severity": severity,
            "metric_group": metric_group,
            "rule_source": "config",
            "status": "NEW",
        }
        if column:
            item["column"] = column
        if columns:
            item["columns"] = columns
        rules.append(item)

    for s_obj in schema_objs:
        if not isinstance(s_obj, dict):
            continue
        props = s_obj.get("properties") or []
        if isinstance(props, dict):
            props = [{"name": k, **(v or {})} for k, v in props.items()]

        obj_cols: list[str] = []
        for prop in props:
            if not isinstance(prop, dict):
                continue
            cname = str(prop.get("name") or "").strip()
            if not cname:
                continue
            obj_cols.append(cname)
            discovered_cols.append(cname)

            if prop.get("required") or prop.get("nullable") is False or prop.get("primaryKey"):
                _add_rule(
                    "expect_column_values_to_not_be_null",
                    columns=[cname],
                    parameters={"columns": [cname]},
                    reason=f"ODCS contract marks '{cname}' as required/non-null.",
                    severity="CRITICAL" if prop.get("primaryKey") else "HIGH",
                    metric_group="completeness",
                )

            if prop.get("unique") or prop.get("primaryKey"):
                _add_rule(
                    "expect_column_values_to_be_unique",
                    columns=[cname],
                    parameters={"columns": [cname]},
                    reason=f"ODCS contract requires '{cname}' to be unique.",
                    severity="CRITICAL",
                    metric_group="uniqueness",
                )

            min_v = prop.get("minimum") if prop.get("minimum") is not None else prop.get("exclusiveMinimum")
            max_v = prop.get("maximum") if prop.get("maximum") is not None else prop.get("exclusiveMaximum")
            if min_v is not None or max_v is not None:
                params: dict[str, Any] = {"column": cname}
                if min_v is not None:
                    params["min_value"] = float(min_v)
                if max_v is not None:
                    params["max_value"] = float(max_v)
                _add_rule(
                    "expect_column_values_to_be_between",
                    column=cname,
                    parameters=params,
                    reason="ODCS numeric min/max constraint.",
                    severity="MEDIUM",
                    metric_group="numeric_distribution",
                )

            enum_vals = prop.get("enum") or prop.get("allowedValues")
            if isinstance(enum_vals, list) and enum_vals:
                _add_rule(
                    "expect_column_values_to_be_in_set",
                    column=cname,
                    parameters={"column": cname, "value_set": [str(v) for v in enum_vals]},
                    reason="ODCS enum / allowedValues constraint.",
                    severity="HIGH",
                    metric_group="validity_pattern",
                )

            pattern = prop.get("pattern") or prop.get("regex")
            if isinstance(pattern, str) and pattern.strip():
                _add_rule(
                    "expect_column_values_to_match_regex",
                    columns=[cname],
                    parameters={"columns": [cname], "regex": pattern.strip()},
                    reason="ODCS regex pattern constraint.",
                    severity="MEDIUM",
                    metric_group="validity_pattern",
                )

        if obj_cols:
            _add_rule(
                "expect_table_schema_to_match",
                parameters={"expected_columns": obj_cols},
                reason=f"ODCS schema contract columns ({len(obj_cols)} columns).",
                severity="HIGH",
                metric_group="completeness",
                rule_name=f"ODCS Schema ({s_obj.get('name') or target_table or 'table'})",
            )

    # SLA Properties (latency -> freshness rule)
    sla_props = doc.get("slaProperties") or []
    for sla in sla_props if isinstance(sla_props, list) else []:
        if not isinstance(sla, dict):
            continue
        prop_name = str(sla.get("property") or "").strip().lower()
        if prop_name not in {"latency", "ly"}:
            continue
        elem = str(sla.get("element") or "").strip()
        if "." in elem:
            elem = elem.split(".")[-1]
        unit = str(sla.get("unit") or "min").strip().lower()
        val = sla.get("value")
        try:
            mult = _MINUTES_PER_UNIT.get(unit, 1)
            max_age_min = max(1, int(float(val) * mult))
        except Exception:
            continue
        if elem:
            _add_rule(
                "expect_data_freshness",
                column=elem,
                parameters={"column": elem, "max_age_minutes": max_age_min, "mode": "full_table"},
                reason=f"ODCS SLA latency guarantee: {val} {unit} on '{elem}'.",
                severity="HIGH",
                metric_group="validity_pattern",
                rule_name=f"ODCS SLA Latency ({elem} <= {max_age_min}m)",
            )

    return {
        "contract_name": doc.get("name") or doc.get("id") or "ODCS Contract",
        "version": str(doc.get("version") or "3.0"),
        "columns_discovered": discovered_cols,
        "rules_count": len(rules),
        "rules": rules,
    }
