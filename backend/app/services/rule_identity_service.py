"""
Enterprise rule identity: stable technical ``rule_id`` (e.g. R-1234) and business ``rule_name``.

``rule_id`` is never shown to end users; ``rule_name`` is generated on create and backfilled for legacy rules.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from app.domain.models import RuleConfig

RuleSource = Literal["manual", "suggest", "ai", "config"]

_ENTERPRISE_ID_RE = re.compile(r"^R-\d+$")
_LEGACY_ID_MARKERS = (
    "ai_",
    "expect_",
    "_ai_sql_",
    "_expect_",
)


def is_enterprise_rule_id(rule_id: str | None) -> bool:
    return bool(rule_id and _ENTERPRISE_ID_RE.match(rule_id.strip()))


def is_legacy_technical_rule_id(rule_id: str | None) -> bool:
    """True when rule_id looks auto-generated (table prefix, GE slug, AI token, etc.)."""
    rid = (rule_id or "").strip()
    if not rid:
        return True
    if is_enterprise_rule_id(rid):
        return False
    lower = rid.lower()
    if any(m in lower for m in _LEGACY_ID_MARKERS):
        return True
    if len(rid) > 48:
        return True
    if rid.count("_") >= 4 and not rid.startswith("R-"):
        return True
    return False


def _humanize_column(col: str | None) -> str:
    raw = (col or "").strip()
    if not raw:
        return "Record"
    parts = re.split(r"[_\s]+", raw)
    return " ".join(p[:1].upper() + p[1:] if p else "" for p in parts if p)


def _primary_column(rule: RuleConfig | dict[str, Any]) -> str | None:
    if isinstance(rule, RuleConfig):
        if rule.column:
            return rule.column
        if rule.columns:
            return str(rule.columns[0])
        return None
    col = rule.get("column")
    if col:
        return str(col)
    cols = rule.get("columns")
    if isinstance(cols, list) and cols:
        return str(cols[0])
    return None


def _expectation_slug(rule: RuleConfig | dict[str, Any]) -> str:
    exp = rule.expectation if isinstance(rule, RuleConfig) else str(rule.get("expectation") or "")
    return exp.replace("expect_", "").replace("_", " ").strip()


def generate_rule_name(rule: RuleConfig | dict[str, Any]) -> str:
    """Derive a business-friendly display name from expectation + column + meta."""
    exp = rule.expectation if isinstance(rule, RuleConfig) else str(rule.get("expectation") or "")
    col = _primary_column(rule)
    label = _humanize_column(col)
    meta = rule.meta if isinstance(rule, RuleConfig) else (rule.get("meta") or {})
    if not isinstance(meta, dict):
        meta = {}
    kwargs = rule.kwargs if isinstance(rule, RuleConfig) else (rule.get("kwargs") or {})
    if not isinstance(kwargs, dict):
        kwargs = {}

    exp_l = exp.lower()

    if exp == "expect_column_to_exist":
        return f"{label} Column Presence Check"

    if "not_be_null" in exp_l or exp == "expect_column_values_to_not_be_null":
        cols = None
        if isinstance(rule, RuleConfig):
            cols = rule.columns
        else:
            cols = rule.get("columns")
        if isinstance(cols, list) and len(cols) > 1:
            return "Multi-Column Completeness Check"
        return f"{label} Completeness Check"

    if "unique" in exp_l:
        return f"{label} Uniqueness Check"

    if "of_type" in exp_l or "be_of_type" in exp_l:
        return f"{label} Data Type Validation"

    if "match_regex" in exp_l or "match_like_pattern" in exp_l:
        pattern = str(kwargs.get("regex") or kwargs.get("like_pattern") or "").lower()
        if "email" in pattern or "email" in (col or "").lower():
            return "Email Format Validation"
        if "phone" in pattern or "tel" in pattern:
            return "Phone Number Format Validation"
        return f"{label} Format Validation"

    if "be_between" in exp_l:
        return f"{label} Range Validation"

    if "in_set" in exp_l:
        return f"{label} Allowed Values Check"

    if "increasing" in exp_l or "decreasing" in exp_l:
        return f"{label} Monotonicity Check"

    if "sql" in exp_l or exp in ("expect_table_row_count_to_be_between", "expect_table_row_count_to_equal"):
        reason = str(meta.get("reason") or "")
        if "row_count" in reason or "row_count" in exp_l:
            return "Table Row Count Validation"
        if col:
            return f"{label} Custom SQL Validation"
        return "Custom SQL Data Quality Check"

    if "table_row_count" in exp_l:
        return "Table Row Count Validation"

    # Fallback: humanize expectation slug + column
    slug = _expectation_slug(rule).title()
    if col:
        return f"{label} — {slug}"
    return slug or "Data Quality Rule"


def collect_all_rule_ids_in_env(env: str | None = None) -> set[str]:
    """All ``rule_id`` values in stored table configs (for global R-#### sequencing)."""
    from app.core.config import get_settings
    from app.services.platform.store_factory import get_config_store

    env_val = env or get_settings().environment.value
    ids: set[str] = set()

    if (get_settings().platform or "").lower() == "databricks":
        from app.providers.databricks.control_plane_store import (
            iter_connection_catalogs,
            list_table_configs_delta,
        )

        for connection_id, _catalog in iter_connection_catalogs():
            for doc in list_table_configs_delta(connection_id):
                cfg = doc.get("config_json") or {}
                if isinstance(cfg, str):
                    continue
                for r in cfg.get("rules") or []:
                    if isinstance(r, dict) and r.get("rule_id"):
                        ids.add(str(r["rule_id"]))
        if ids:
            return ids

    store = get_config_store()
    for ds in ("databricks", "snowflake", "bigquery"):
        try:
            tables = store.list_tables(env_val, ds) or []
        except Exception:
            continue
        for item in tables:
            raw = item.get("config_json") if isinstance(item, dict) else None
            if not isinstance(raw, dict):
                continue
            for r in raw.get("rules") or []:
                if isinstance(r, dict) and r.get("rule_id"):
                    ids.add(str(r["rule_id"]))
    return ids


def allocate_rule_id(existing_ids: set[str]) -> str:
    """Next ``R-<n>`` id not in *existing_ids* (compact, no zero-padding)."""
    max_n = 0
    for rid in existing_ids:
        rid_s = str(rid).strip()
        if not _ENTERPRISE_ID_RE.match(rid_s):
            continue
        try:
            max_n = max(max_n, int(rid_s[2:], 10))
        except ValueError:
            pass
    n = max_n + 1
    while True:
        candidate = f"R-{n}"
        if candidate not in existing_ids:
            existing_ids.add(candidate)
            return candidate
        n += 1


def assign_rule_identity(
    rule: RuleConfig,
    *,
    source: RuleSource,
    existing_ids: set[str],
    is_new: bool = True,
    preserve_rule_id: bool = False,
) -> RuleConfig:
    """
    Ensure ``rule_id`` (for new rules), ``rule_name``, and ``rule_source`` are set.
    Does not change ``rule_id`` when *preserve_rule_id* or existing enterprise id on update.
    """
    updates: dict[str, Any] = {}

    if is_new and not preserve_rule_id:
        if is_legacy_technical_rule_id(rule.rule_id) or not (rule.rule_id or "").strip():
            updates["rule_id"] = allocate_rule_id(existing_ids)
        else:
            existing_ids.add(rule.rule_id)

    if not (rule.rule_name or "").strip():
        updates["rule_name"] = generate_rule_name(rule)

    if not (rule.rule_source or "").strip():
        updates["rule_source"] = source

    if updates:
        return rule.model_copy(update=updates)
    return rule


def backfill_rule_names(rules: list[RuleConfig], *, default_source: RuleSource = "config") -> list[RuleConfig]:
    """Populate missing ``rule_name`` / ``rule_source`` without changing ``rule_id``."""
    out: list[RuleConfig] = []
    for r in rules:
        patch: dict[str, Any] = {}
        if not (r.rule_name or "").strip():
            patch["rule_name"] = generate_rule_name(r)
        if not (r.rule_source or "").strip():
            patch["rule_source"] = default_source
        out.append(r.model_copy(update=patch) if patch else r)
    return out


def prepare_rules_for_create(
    rules: list[RuleConfig],
    *,
    source: RuleSource,
    existing_ids: set[str],
) -> list[RuleConfig]:
    prepared: list[RuleConfig] = []
    for r in rules:
        prepared.append(assign_rule_identity(r, source=source, existing_ids=existing_ids, is_new=True))
    return prepared


def rule_name_lookup(rules: list[dict[str, Any]] | list[RuleConfig]) -> dict[str, str]:
    """Map rule_id -> rule_name for API enrichment."""
    out: dict[str, str] = {}
    for r in rules:
        if isinstance(r, RuleConfig):
            rid, name = r.rule_id, r.rule_name
        else:
            rid = str(r.get("rule_id") or "")
            name = str(r.get("rule_name") or "")
        if rid and name:
            out[rid] = name
    return out
