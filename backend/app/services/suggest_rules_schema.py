"""
Schema matching between Asset Catalog table metadata and uploaded profiling files.
Used by Suggest Rules to generate rules only for columns present on both sides.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services.ai_rule_generator import ProfileResult

LOW_MATCH_THRESHOLD = 0.30


@dataclass(frozen=True)
class SchemaMatchResult:
    table_columns: list[str]
    file_columns: list[str]
    matched_columns: list[str]
    missing_columns: list[str]
    extra_table_columns: list[str]
    match_score: float
    low_match_warning: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "table_column_count": len(self.table_columns),
            "file_column_count": len(self.file_columns),
            "matched_columns": list(self.matched_columns),
            "missing_columns": list(self.missing_columns),
            "extra_table_columns": list(self.extra_table_columns),
            "match_score": round(self.match_score, 4),
            "low_match_warning": self.low_match_warning,
        }


def normalize_column(name: str) -> str:
    return str(name or "").strip().lower()


def _unique_preserve_order(names: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in names:
        n = str(raw or "").strip()
        if not n:
            continue
        key = normalize_column(n)
        if key in seen:
            continue
        seen.add(key)
        out.append(n)
    return out


def compare_schemas(table_columns: list[str], file_columns: list[str]) -> SchemaMatchResult:
    table_list = _unique_preserve_order(table_columns)
    file_list = _unique_preserve_order(file_columns)

    table_by_norm = {normalize_column(c): c for c in table_list}
    file_by_norm = {normalize_column(c): c for c in file_list}

    matched_norm = sorted(set(table_by_norm.keys()) & set(file_by_norm.keys()))
    missing_norm = sorted(set(file_by_norm.keys()) - set(table_by_norm.keys()))
    extra_norm = sorted(set(table_by_norm.keys()) - set(file_by_norm.keys()))

    matched = [file_by_norm[n] for n in matched_norm]
    missing = [file_by_norm[n] for n in missing_norm]
    extra_table = [table_by_norm[n] for n in extra_norm]

    file_count = len(file_list)
    score = (len(matched) / file_count) if file_count else 0.0

    return SchemaMatchResult(
        table_columns=table_list,
        file_columns=file_list,
        matched_columns=matched,
        missing_columns=missing,
        extra_table_columns=extra_table,
        match_score=score,
        low_match_warning=file_count > 0 and score < LOW_MATCH_THRESHOLD,
    )


def filter_profile_columns(profile: ProfileResult, allowed_columns: list[str]) -> ProfileResult:
    allowed_norm = {normalize_column(c) for c in allowed_columns}
    if not allowed_norm:
        return ProfileResult(row_count=profile.row_count, columns={})

    filtered: dict[str, dict[str, Any]] = {}
    for col, info in profile.columns.items():
        if normalize_column(col) in allowed_norm:
            filtered[col] = info
    return ProfileResult(row_count=profile.row_count, columns=filtered)


def rule_column_names(rule: dict[str, Any]) -> list[str]:
    cols: list[str] = []
    col = rule.get("column")
    if col is not None and str(col).strip():
        cols.append(str(col).strip())
    multi = rule.get("columns")
    if isinstance(multi, list):
        cols.extend([str(x).strip() for x in multi if str(x).strip()])
    kwargs = rule.get("kwargs") or {}
    if isinstance(kwargs, dict):
        col_list = kwargs.get("column_list")
        if isinstance(col_list, list):
            cols.extend([str(x).strip() for x in col_list if str(x).strip()])
    return cols


def rule_references_only_allowed_columns(rule: dict[str, Any], allowed_norm: set[str]) -> bool:
    refs = rule_column_names(rule)
    if not refs:
        return True
    return all(normalize_column(c) in allowed_norm for c in refs)


def filter_rules_to_columns(
    rules: list[dict[str, Any]],
    allowed_columns: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    allowed_norm = {normalize_column(c) for c in allowed_columns}
    kept: list[dict[str, Any]] = []
    dropped: list[str] = []
    for rule in rules:
        if rule_references_only_allowed_columns(rule, allowed_norm):
            row = dict(rule)
            row["schema_status"] = "matched"
            kept.append(row)
            continue
        refs = rule_column_names(rule)
        label = refs[0] if refs else rule.get("rule_id") or "rule"
        dropped.append(str(label))
    return kept, dropped


def sanitize_suggest_rule_display(rule: dict[str, Any]) -> dict[str, Any]:
    """Use suggest/profiling labels in API responses (not legacy ai_* rule ids)."""
    row = dict(rule)
    rid = row.get("rule_id")
    if isinstance(rid, str) and rid.startswith("ai_"):
        row["rule_id"] = "suggest_" + rid[3:]
    meta = row.get("meta")
    if isinstance(meta, dict) and meta.get("generated_by") == "ai_rule_generator":
        row["meta"] = {**meta, "generated_by": "suggest_profiling"}
    return row


_RULE_CONFIG_KEYS = frozenset({
    "rule_id",
    "rule_name",
    "rule_source",
    "created_by",
    "expectation",
    "category",
    "columns",
    "column",
    "kwargs",
    "severity",
    "weight",
    "enabled",
    "meta",
    "lifecycle_status",
    "metric_group",
    "last_run",
    "last_status",
    "last_unexpected_count",
    "last_total_count",
    "last_actual_value",
})


def normalize_rule_payload_for_registry(rule: Any) -> dict[str, Any]:
    """
    Strip suggest/validator-only fields and resolve column vs columns before RuleConfig validation.
    """
    if not isinstance(rule, dict):
        raise TypeError("rule must be a mapping")
    row = {k: v for k, v in rule.items() if k in _RULE_CONFIG_KEYS}

    params = rule.get("parameters")
    if isinstance(params, dict):
        kwargs = dict(row.get("kwargs") or {})
        for key, val in params.items():
            kwargs.setdefault(key, val)
        row["kwargs"] = kwargs

    cols = row.get("columns")
    col = row.get("column")
    if isinstance(cols, list):
        cols = [str(c).strip() for c in cols if str(c).strip()]
        row["columns"] = cols or None
    if isinstance(cols, list) and cols:
        if len(cols) > 1:
            row.pop("column", None)
        elif len(cols) == 1:
            row["column"] = cols[0]
            row.pop("columns", None)
    elif col:
        row["column"] = str(col).strip()
        row.pop("columns", None)

    if row.get("column") and row.get("columns"):
        row.pop("columns", None)

    return row


def json_safe_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make FastAPI/Pydantic validation errors JSON-serializable (ctx may hold exceptions)."""
    safe: list[dict[str, Any]] = []
    for err in errors:
        safe.append(
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
        )
    return safe


def annotate_rules_schema_status(
    rules: list[dict[str, Any]],
    matched_columns: list[str],
) -> list[dict[str, Any]]:
    matched_norm = {normalize_column(c) for c in matched_columns}
    out: list[dict[str, Any]] = []
    for rule in rules:
        row = dict(rule)
        refs = rule_column_names(row)
        if not refs:
            row["schema_status"] = "table_level"
        elif all(normalize_column(c) in matched_norm for c in refs):
            row["schema_status"] = "matched"
        else:
            row["schema_status"] = "unmatched"
        out.append(row)
    return out
