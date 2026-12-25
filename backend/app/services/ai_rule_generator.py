from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from typing import Any, Protocol

import pandas as pd

from app.domain.models import RuleConfig, Severity
from app.core.config import get_settings
from app.services.rule_registry import get_expectation_schema


EMAIL_REGEX = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE_REGEX = r"^\+?[0-9][0-9\-\s\(\)]{6,}$"
ISO_DATE_REGEX = r"^\d{4}-\d{2}-\d{2}$"


@dataclass(frozen=True)
class ProfileResult:
    row_count: int
    columns: dict[str, dict[str, Any]]


def _safe_float(v: Any) -> float | None:
    try:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        return float(v)
    except Exception:
        return None


def _detect_pattern(sample_values: list[str]) -> str | None:
    if not sample_values:
        return None

    def ratio(pattern: str) -> float:
        r = re.compile(pattern)
        hits = sum(1 for v in sample_values if r.match(v.strip()))
        return hits / max(1, len(sample_values))

    if ratio(EMAIL_REGEX) >= 0.8:
        return "email"
    if ratio(ISO_DATE_REGEX) >= 0.8:
        return "date"
    if ratio(PHONE_REGEX) >= 0.8:
        return "phone"
    return None


def profile_csv_bytes(
    csv_bytes: bytes,
    *,
    max_rows: int = 20000,
    sample_values_per_column: int = 10,
) -> ProfileResult:
    """
    Quick, deterministic profiling for a CSV.
    """

    bio = io.BytesIO(csv_bytes)
    df = pd.read_csv(bio, nrows=max_rows)
    row_count = int(df.shape[0])

    cols: dict[str, dict[str, Any]] = {}
    for col in df.columns:
        s = df[col]
        total = int(len(s))
        nulls = int(s.isna().sum())
        non_null = total - nulls
        null_pct = (nulls / total) if total else 0.0

        # Distinctness (approx enough for sampled reads)
        try:
            nunique = int(s.nunique(dropna=True))
        except Exception:
            nunique = 0
        distinct_ratio = (nunique / max(1, non_null)) if non_null else 0.0

        # Numeric stats
        numeric_min = None
        numeric_max = None
        is_numeric = pd.api.types.is_numeric_dtype(s)
        if is_numeric and non_null > 0:
            numeric_min = _safe_float(s.min(skipna=True))
            numeric_max = _safe_float(s.max(skipna=True))

        # Samples
        sample_vals: list[Any] = []
        try:
            sample_vals = (
                s.dropna()
                .astype(str)
                .head(sample_values_per_column)
                .tolist()
            )
        except Exception:
            sample_vals = []

        pattern = _detect_pattern(sample_vals)

        cols[str(col)] = {
            "dtype": str(s.dtype),
            "is_numeric": bool(is_numeric),
            "null_pct": float(null_pct),
            "non_null_count": int(non_null),
            "distinct_count": int(nunique),
            "distinct_ratio": float(distinct_ratio),
            "numeric_min": numeric_min,
            "numeric_max": numeric_max,
            "sample_values": sample_vals,
            "pattern": pattern,
        }

    return ProfileResult(row_count=row_count, columns=cols)


def profile_upload_bytes(
    raw: bytes,
    filename: str,
    *,
    max_rows: int = 20000,
    sample_values_per_column: int = 10,
) -> ProfileResult:
    """
    Profile CSV or Excel uploads (.csv, .xlsx, .xls) for Suggest Rules.
    """
    name = (filename or "").lower().strip()
    if name.endswith(".csv"):
        return profile_csv_bytes(
            raw,
            max_rows=max_rows,
            sample_values_per_column=sample_values_per_column,
        )
    if name.endswith(".xlsx") or name.endswith(".xls"):
        bio = io.BytesIO(raw)
        try:
            df = pd.read_excel(bio, nrows=max_rows, engine="openpyxl" if name.endswith(".xlsx") else None)
        except ImportError as e:
            raise ValueError(
                "Excel support requires openpyxl (and xlrd for .xls). Install backend Excel dependencies."
            ) from e
        except Exception as e:
            raise ValueError(f"Unable to parse Excel file: {e}") from e

        row_count = int(df.shape[0])
        cols: dict[str, dict[str, Any]] = {}
        for col in df.columns:
            s = df[col]
            total = int(len(s))
            nulls = int(s.isna().sum())
            non_null = total - nulls
            null_pct = (nulls / total) if total else 0.0
            try:
                nunique = int(s.nunique(dropna=True))
            except Exception:
                nunique = 0
            distinct_ratio = (nunique / max(1, non_null)) if non_null else 0.0
            is_numeric = pd.api.types.is_numeric_dtype(s)
            numeric_min = None
            numeric_max = None
            if is_numeric and non_null > 0:
                numeric_min = _safe_float(s.min(skipna=True))
                numeric_max = _safe_float(s.max(skipna=True))
            sample_vals: list[Any] = []
            try:
                sample_vals = (
                    s.dropna()
                    .astype(str)
                    .head(sample_values_per_column)
                    .tolist()
                )
            except Exception:
                sample_vals = []
            pattern = _detect_pattern(sample_vals)
            cols[str(col)] = {
                "dtype": str(s.dtype),
                "is_numeric": bool(is_numeric),
                "null_pct": float(null_pct),
                "non_null_count": int(non_null),
                "distinct_count": int(nunique),
                "distinct_ratio": float(distinct_ratio),
                "numeric_min": numeric_min,
                "numeric_max": numeric_max,
                "sample_values": sample_vals,
                "pattern": pattern,
            }
        return ProfileResult(row_count=row_count, columns=cols)

    raise ValueError("Unsupported file type. Use .csv, .xlsx, or .xls")


def _finalize_suggested_rules(rules: list[RuleConfig]) -> list[RuleConfig]:
    from app.services.rule_identity_service import collect_all_rule_ids_in_env, prepare_rules_for_create

    pool = collect_all_rule_ids_in_env()
    return prepare_rules_for_create(rules, source="suggest", existing_ids=pool)


def _safe_rule_id_part(s: str) -> str:
    """Sanitize a string for use in rule_id: lowercase, alphanumeric + underscore only."""
    out = re.sub(r"[^a-z0-9_]+", "_", (s or "").lower().strip())
    return out.strip("_") or "col"


def _unique_rule_id(existing: set[str], base: str) -> str:
    rid = base
    i = 2
    while rid in existing:
        rid = f"{base}_{i}"
        i += 1
    existing.add(rid)
    return rid


def _rule_id_with_table_prefix(table_name: str | None, rule_name: str, used_ids: set[str]) -> str:
    """Return unique rule_id following pattern {table_name}_{rule_name} when table_name is set."""
    if table_name and table_name.strip():
        prefix = _safe_rule_id_part(table_name.strip())
        rule_name = f"{prefix}_{rule_name}" if prefix else rule_name
    return _unique_rule_id(used_ids, rule_name)


def _quote_table_for_sql(table_name: str) -> str:
    """Quote table name for SQL (e.g. schema.table -> `schema`.`table`)."""
    parts = [p.strip() for p in table_name.split(".") if p.strip()]
    return ".".join(f"`{p}`" for p in parts) if parts else "`table`"


def _category_for_expectation(expectation: str) -> str | None:
    s = get_expectation_schema(expectation)
    if s.get("ok"):
        return s.get("category")
    return None


def generate_rules_from_profile(
    profile: ProfileResult,
    table_name: str | None = None,
    created_by: str | None = None,
) -> tuple[list[RuleConfig], dict[str, Any]]:
    """
    Deterministic rule suggestions based on simple heuristics.
    Supports multi-column rules where applicable (e.g. not_null on multiple columns in one rule).
    When table_name is provided, rule_ids follow pattern {table_name}_{rule_name} and custom SQL
    (QueryExpectations) rules are added with actual/expected values from the profile.

    Returns:
      (rules, config_json_snippet)
    """

    rules: list[RuleConfig] = []
    used_ids: set[str] = set()

    # 0) Baseline: Ensure every column in the profile (even with 0 rows) gets an existence check
    for col, info in profile.columns.items():
        rules.append(
            RuleConfig(
                rule_id=_rule_id_with_table_prefix(table_name, f"ai_exist_{_safe_rule_id_part(col)}", used_ids),
                expectation="expect_column_to_exist",
                category="Integrity",
                column=col,
                kwargs={},
                severity=Severity.MEDIUM,
                weight=1.0,
                enabled=True,
                meta={"generated_by": "ai_rule_generator", "reason": "schema_presence"},
            )
        )

    # 1) Not-null: group all low-null columns into one multi-column rule (or single-column if one)
    not_null_columns: list[tuple[str, float]] = []  # (col, null_pct)
    for col, info in profile.columns.items():
        null_pct = float(info.get("null_pct") or 0.0)
        # Phase 2.1: Soften the Evidence Check. 
        # Even if non_null_count is 0 (discovery blackout), we suggest not-null rules for important columns.
        if null_pct <= 0.10: 
            not_null_columns.append((col, null_pct))
    if not_null_columns:
        cols_sorted = sorted(not_null_columns, key=lambda x: (x[1], x[0]))  # by null_pct then name
        column_names = [c for c, _ in cols_sorted]
        max_null = max(p for _, p in cols_sorted)
        kwargs: dict[str, Any] = {}
        if max_null > 0.01:
            kwargs["mostly"] = max(0.9, round(1.0 - max_null, 4))
        rule_id_base = "ai_not_null_columns" if len(column_names) > 1 else f"ai_not_null_{_safe_rule_id_part(column_names[0])}"
        rules.append(
            RuleConfig(
                rule_id=_rule_id_with_table_prefix(table_name, rule_id_base, used_ids),
                expectation="expect_column_values_to_not_be_null",
                category=_category_for_expectation("expect_column_values_to_not_be_null"),
                column=None,
                columns=column_names,
                kwargs=kwargs,
                severity=Severity.MEDIUM,
                weight=1.0,
                enabled=True,
                meta={"generated_by": "ai_rule_generator", "reason": "low_null_pct"},
            )
        )

    for col, info in profile.columns.items():
        null_pct = float(info.get("null_pct") or 0.0)
        distinct_ratio = float(info.get("distinct_ratio") or 0.0)
        distinct_count = int(info.get("distinct_count") or 0)
        non_null_count = int(info.get("non_null_count") or 0)
        dtype = str(info.get("dtype") or "")
        is_numeric = bool(info.get("is_numeric") or False)
        pattern = info.get("pattern")

        col_l = col.lower()
        # Soften ID-like check for low row counts
        looks_like_id = ("id" in col_l) or ("key" in col_l) or ("code" in col_l)

        # 2) Unique for id-like columns
        if looks_like_id and (distinct_ratio >= 0.90 or distinct_count >= 1 or non_null_count == 0):
            rules.append(
                RuleConfig(
                    rule_id=_rule_id_with_table_prefix(table_name, f"ai_unique_{_safe_rule_id_part(col)}", used_ids),
                    expectation="expect_column_values_to_be_unique",
                    category=_category_for_expectation("expect_column_values_to_be_unique"),
                    column=col,
                    kwargs={},
                    severity=Severity.HIGH,
                    weight=2.0,
                    enabled=True,
                    meta={"generated_by": "ai_rule_generator", "reason": "potential_unique_key"},
                )
            )

        # 3) Numeric between min/max padded
        numeric_min = info.get("numeric_min")
        numeric_max = info.get("numeric_max")
        if is_numeric:
            mn = _safe_float(numeric_min)
            mx = _safe_float(numeric_max)
            if mn is not None and mx is not None:
                rng = mx - mn
                pad = (0.1 * rng) if rng != 0 else max(1.0, abs(mx) * 0.1)
                rules.append(
                    RuleConfig(
                        rule_id=_rule_id_with_table_prefix(table_name, f"ai_between_{_safe_rule_id_part(col)}", used_ids),
                        expectation="expect_column_values_to_be_between",
                        category=_category_for_expectation("expect_column_values_to_be_between"),
                        column=col,
                        kwargs={
                            "min_value": mn - pad,
                            "max_value": mx + pad,
                        },
                        severity=Severity.MEDIUM,
                        weight=1.0,
                        enabled=True,
                        meta={"generated_by": "ai_rule_generator", "reason": "numeric_range"},
                    )
                )

        # 4) Value set for low-cardinality categorical columns
        if non_null_count >= 10 and distinct_count > 0:
            # "low-cardinality" heuristic
            if distinct_count <= 20 and distinct_ratio <= 0.20:
                values = info.get("sample_values") or []
                # Use actual distinct values if small; otherwise fall back to samples.
                # (We only loaded a sample of rows; keep deterministic and small.)
                value_set = sorted({str(v).strip() for v in values if str(v).strip()})
                if value_set:
                        rules.append(
                            RuleConfig(
                                rule_id=_rule_id_with_table_prefix(table_name, f"ai_in_set_{_safe_rule_id_part(col)}", used_ids),
                            expectation="expect_column_values_to_be_in_set",
                            category=_category_for_expectation("expect_column_values_to_be_in_set"),
                            column=col,
                            kwargs={"value_set": value_set},
                            severity=Severity.LOW,
                            weight=0.5,
                            enabled=True,
                            meta={"generated_by": "ai_rule_generator", "reason": "low_cardinality"},
                        )
                    )

        # 5) Regex patterns (email/phone/date)
        if pattern in ("email", "phone", "date") and non_null_count >= 10:
            regex = EMAIL_REGEX if pattern == "email" else PHONE_REGEX if pattern == "phone" else ISO_DATE_REGEX
            rules.append(
                RuleConfig(
                    rule_id=_rule_id_with_table_prefix(table_name, f"ai_regex_{pattern}_{_safe_rule_id_part(col)}", used_ids),
                    expectation="expect_column_values_to_match_regex",
                    category=_category_for_expectation("expect_column_values_to_match_regex"),
                    column=col,
                    kwargs={"regex": regex},
                    severity=Severity.MEDIUM,
                    weight=1.0,
                    enabled=True,
                    meta={"generated_by": "ai_rule_generator", "reason": f"pattern:{pattern}"},
                )
            )

    # 6) Custom SQL (QueryExpectations) when table_name is available: row count and simple checks
    if table_name and table_name.strip():
        quoted = _quote_table_for_sql(table_name.strip())
        # Rule: table has at least one row (actual vs expected 1)
        sql_min_rows = f"SELECT COUNT(*) AS cnt FROM {quoted}"
        rules.append(
            RuleConfig(
                rule_id=_rule_id_with_table_prefix(table_name, "ai_sql_row_count_ge_1", used_ids),
                expectation="QueryExpectations",
                category="Custom SQL / Query-Based",
                column=None,
                columns=None,
                kwargs={
                    "sql": sql_min_rows,
                    "assertion": {
                        "assertMode": "row_count",
                        "expectedValue": "1",
                        "operator": "greater_than_or_equal",
                    },
                },
                severity=Severity.MEDIUM,
                weight=1.0,
                enabled=True,
                meta={"generated_by": "ai_rule_generator", "reason": "custom_sql_row_count"},
            )
        )
        # Rule: row count equals profiled sample size (actual vs expected from profile)
        if profile.row_count > 0:
            rules.append(
                RuleConfig(
                    rule_id=_rule_id_with_table_prefix(table_name, "ai_sql_row_count_equals_sample", used_ids),
                    expectation="QueryExpectations",
                    category="Custom SQL / Query-Based",
                    column=None,
                    columns=None,
                    kwargs={
                        "sql": sql_min_rows,
                        "assertion": {
                            "assertMode": "row_count",
                            "expectedValue": str(profile.row_count),
                            "operator": "equals",
                        },
                    },
                    severity=Severity.LOW,
                    weight=0.5,
                    enabled=True,
                    meta={"generated_by": "ai_rule_generator", "reason": "custom_sql_row_count_sample"},
                )
            )

    # Attribute heuristic rules to the requesting user (RBAC ownership / audit).
    actor = (created_by or "").strip()
    if actor:
        for r in rules:
            if not r.created_by or not str(r.created_by).strip():
                r.created_by = actor

    rules = _finalize_suggested_rules(rules)

    # Config snippet: ready to POST to /tables/config/upload (datasource + table_name injected by that endpoint)
    config_json_snippet = {
        "execution_engine": "sql",
        "rules": [r.model_dump(mode="json") for r in rules],
        # partition intentionally omitted (UI can add later)
    }

    return rules, config_json_snippet


class AiSummaryProvider(Protocol):
    def summarize(self, profile: ProfileResult, rules: list[RuleConfig]) -> str:
        ...


class DeterministicSummaryProvider:
    def summarize(self, profile: ProfileResult, rules: list[RuleConfig]) -> str:
        cols = list(profile.columns.keys())
        top_null = sorted(
            ((c, float(profile.columns[c].get("null_pct") or 0.0)) for c in cols),
            key=lambda x: x[1],
            reverse=True,
        )[:5]
        top_null_str = ", ".join([f"{c}={p:.1%}" for c, p in top_null]) if top_null else "n/a"
        return (
            f"Profiled {profile.row_count} rows across {len(cols)} columns. "
            f"Suggested {len(rules)} rules. Top null% columns: {top_null_str}."
        )


def get_summary_provider() -> AiSummaryProvider:
    settings = get_settings()
    if settings.ai_provider.lower() not in {"", "deterministic"}:
        return DeterministicSummaryProvider()
    return DeterministicSummaryProvider()

