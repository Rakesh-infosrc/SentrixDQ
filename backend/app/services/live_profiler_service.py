"""
Live Warehouse Profiler & Natural-Language Rule Synthesizer (DQX-inspired).

Profiles live Databricks/SQL tables directly via bounded SQL queries (without
requiring manual CSV/XLSX exports) and generates domain-aware candidate rules for
IoT time-series, SCD Type 2 dimensions, arrays/waveforms, sentinels, and
standard Great Expectations checks.
"""
from __future__ import annotations

import logging
import math
import re
from typing import Any
from uuid import uuid4

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig

logger = logging.getLogger(__name__)

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_IPV4_RE = re.compile(r"^((25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\.){3}(25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _quote_ident(name: str, dialect_name: str) -> str:
    d = (dialect_name or "").lower()
    use_backtick = any(k in d for k in ("databricks", "bigquery", "athena", "trino", "presto", "spark", "mysql"))
    parts = [p.strip().strip('`"') for p in name.split(".") if p.strip()]
    if use_backtick:
        return ".".join(f"`{p}`" for p in parts)
    return ".".join(f'"{p}"' for p in parts)


def _rule_dict(
    *,
    expectation_type: str,
    column: str | None = None,
    columns: list[str] | None = None,
    parameters: dict[str, Any] | None = None,
    reason: str,
    severity: str = "MEDIUM",
    metric_group: str = "custom_sql",
    rule_name: str | None = None,
    rule_source: str = "ai",
) -> dict[str, Any]:
    params = dict(parameters or {})
    if column and "column" not in params and "columns" not in params:
        params["column"] = column
    if columns and "columns" not in params:
        params["columns"] = columns
    out: dict[str, Any] = {
        "rule_id": f"dqx-{uuid4().hex[:8]}",
        "rule_name": rule_name or f"{expectation_type} ({column or ', '.join(columns or []) or 'table'})",
        "expectation_type": expectation_type,
        "expectation": expectation_type,
        "parameters": params,
        "kwargs": params,
        "reason": reason,
        "severity": severity,
        "metric_group": metric_group,
        "rule_source": rule_source,
        "status": "NEW",
    }
    if column:
        out["column"] = column
    if columns:
        out["columns"] = columns
    return out


def profile_dataframe_columns(
    row_count: int,
    col_stats: dict[str, dict[str, Any]],
    *,
    table_name: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Generate DQX + IoT-tailored rule candidates from column profile statistics.
    """
    rules: list[dict[str, Any]] = []
    col_names = list(col_stats.keys())
    lower_to_actual = {c.lower(): c for c in col_names}

    # 1. Schema presence rule
    if col_names:
        rules.append(
            _rule_dict(
                expectation_type="expect_table_schema_to_match",
                parameters={"expected_columns": col_names},
                reason=f"Locks {len(col_names)} discovered schema columns against accidental drift.",
                severity="HIGH",
                metric_group="completeness",
                rule_name="Schema Contract Check",
            )
        )

    # 2. Row volume guard
    if row_count > 0:
        min_rows = max(1, int(row_count * 0.5))
        max_rows = max(min_rows + 100, int(row_count * 5))
        rules.append(
            _rule_dict(
                expectation_type="expect_table_row_count_to_be_between",
                parameters={"min_value": min_rows, "max_value": max_rows},
                reason=f"Observed {row_count:,} rows; flags sudden truncation or duplicate load spikes.",
                severity="HIGH",
                metric_group="volume",
                rule_name="Table Row Volume Guard",
            )
        )

    # 3. SCD Type 2 auto-detection
    scd_start = lower_to_actual.get("scd_start_time") or lower_to_actual.get("effective_from")
    scd_end = lower_to_actual.get("scd_end_time") or lower_to_actual.get("effective_to")
    if scd_start and scd_end:
        id_candidates = [
            c
            for c in col_names
            if c.lower().endswith("_id") and c.lower() not in {"scd_id", "row_id"}
        ]
        key_cols = id_candidates[:1] or [col_names[0]]
        rules.append(
            _rule_dict(
                expectation_type="expect_scd2_no_overlaps",
                parameters={
                    "key_columns": key_cols,
                    "start_column": scd_start,
                    "end_column": scd_end,
                },
                reason=f"Detected SCD Type 2 columns ({scd_start}, {scd_end}); enforces non-overlapping active intervals per {key_cols}.",
                severity="CRITICAL",
                metric_group="validity_pattern",
                rule_name="SCD Type 2 Non-Overlap Check",
            )
        )

    # 4. Column-level rules
    for col, st in col_stats.items():
        dtype = str(st.get("dtype") or "string").lower()
        null_pct = float(st.get("null_pct") or 0.0)
        distinct_cnt = int(st.get("distinct_count") or 0)
        non_null_cnt = int(st.get("non_null_count") or 0)
        cl = col.lower()

        if null_pct == 0.0 and non_null_cnt > 0:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_not_be_null",
                    columns=[col],
                    parameters={"columns": [col]},
                    reason=f"0% nulls observed across {non_null_cnt:,} sampled values.",
                    severity="HIGH" if cl.endswith("_id") or cl == "id" else "MEDIUM",
                    metric_group="completeness",
                    rule_name=f"{col} Not Null",
                )
            )

        if (cl == "id" or cl.endswith("_id")) and non_null_cnt > 10 and distinct_cnt == non_null_cnt and not scd_start:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_unique",
                    columns=[col],
                    parameters={"columns": [col]},
                    reason=f"100% unique ({distinct_cnt:,}/{non_null_cnt:,}) identifier candidate.",
                    severity="CRITICAL",
                    metric_group="uniqueness",
                    rule_name=f"{col} Unique Key",
                )
            )

        # Array / waveform checks
        if "array" in dtype or any(k in cl for k in ("waveform", "spectrum", "samples", "fft")):
            if "array" in dtype:
                rules.append(
                    _rule_dict(
                        expectation_type="expect_array_elements_valid",
                        column=col,
                        parameters={
                            "column": col,
                            "min_length": 4 if "waveform" in cl else 1,
                            "max_length": 262144,
                            "disallow_null_elements": True,
                        },
                        reason="Validates array/waveform length bounds and rejects NULL elements.",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Array Elements Valid",
                    )
                )
            continue

        # Timestamp / freshness / future checks
        if any(t in dtype for t in ("timestamp", "date", "datetime")) or any(
            k in cl for k in ("collection_time", "created_at", "updated_at", "observation_time", "ingestion_time")
        ):
            if "scd_" not in cl:
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_not_in_future",
                        column=col,
                        parameters={"column": col, "tolerance_minutes": 60},
                        reason="Guards against drifted device clocks (> +1h ahead of ingestion time).",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Not In Future",
                    )
                )
                rules.append(
                    _rule_dict(
                        expectation_type="expect_data_freshness",
                        column=col,
                        parameters={"column": col, "max_age_minutes": 1440, "mode": "full_table"},
                        reason="Ensures latest timestamp arrives within expected SLA window (default 24h).",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Freshness SLA",
                    )
                )
            continue

        # Numeric range & IoT sentinel check
        if st.get("is_numeric") and st.get("numeric_min") is not None and st.get("numeric_max") is not None:
            lo = float(st["numeric_min"])
            hi = float(st["numeric_max"])
            span = max(abs(hi - lo), 1.0)
            margin = span * 0.25
            safe_lo = round(lo - margin, 4) if lo < 0 else round(max(0.0, lo - margin), 4)
            safe_hi = round(hi + margin, 4)
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_between",
                    column=col,
                    parameters={"column": col, "min_value": safe_lo, "max_value": safe_hi, "mostly": 0.99},
                    reason=f"Observed range [{lo}, {hi}]; adds 25% headroom to flag extreme outliers.",
                    severity="MEDIUM",
                    metric_group="numeric_distribution",
                    rule_name=f"{col} Numeric Bounds",
                )
            )
            if any(k in cl for k in ("scalar", "temp", "voltage", "vibration", "accel")):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_scalar_sentinel_absent",
                        column=col,
                        parameters={"column": col, "sentinel_value": 32767},
                        reason="Detects IoT SCALAR_UNSET (32767) overflow/sentinel values.",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Sentinel 32767 Absent",
                    )
                )
            continue

        # Format & categorical inference from sample values
        samples = [str(x).strip() for x in (st.get("sample_values") or []) if str(x).strip()]
        if samples:
            if all(_UUID_RE.match(s) for s in samples):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_to_be_valid_uuid",
                        column=col,
                        parameters={"column": col},
                        reason="Sampled values conform strictly to UUID format.",
                        severity="MEDIUM",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Valid UUID",
                    )
                )
            elif all(_IPV4_RE.match(s) for s in samples):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_to_be_valid_ipv4",
                        column=col,
                        parameters={"column": col},
                        reason="Sampled values match IPv4 format.",
                        severity="MEDIUM",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Valid IPv4",
                    )
                )
            elif all(_EMAIL_RE.match(s) for s in samples):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_to_match_regex",
                        columns=[col],
                        parameters={"columns": [col], "regex": r"^[^@\s]+@[^@\s]+\.[^@\s]+$"},
                        reason="Sampled values match email format.",
                        severity="MEDIUM",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Valid Email",
                    )
                )
            elif all((s.startswith("{") and s.endswith("}")) for s in samples):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_to_be_valid_json",
                        column=col,
                        parameters={"column": col},
                        reason="Column contains structured JSON strings.",
                        severity="MEDIUM",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Valid JSON",
                    )
                )
            elif 1 < distinct_cnt <= 15 and non_null_cnt >= 20:
                distinct_vals = sorted(set(samples))[:15]
                rules.append(
                    _rule_dict(
                        expectation_type="expect_column_values_to_be_in_set",
                        column=col,
                        parameters={"column": col, "value_set": distinct_vals},
                        reason=f"Low-cardinality column ({distinct_cnt} distinct values observed).",
                        severity="MEDIUM",
                        metric_group="validity_pattern",
                        rule_name=f"{col} Allowed Set",
                    )
                )

    summary = {
        "table_name": table_name,
        "row_count": row_count,
        "column_count": len(col_names),
        "columns": col_stats,
    }
    return rules, summary


def run_live_warehouse_profile(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    sample_limit: int = 5000,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Execute bounded profiling queries directly against a live warehouse table and
    return (suggested_rules, profiling_summary).
    """
    from sqlalchemy import text as sa_text
    from app.services.execution.engine_factory import create_execution_engine

    try:
        ds_enum = DatasourceType(datasource)
    except Exception:
        ds_enum = DatasourceType.databricks

    tcfg = TableConfig(
        table_name=table_name,
        datasource=ds_enum,
        execution_engine=ExecutionEngine.sql,
        connection_id=connection_id,
        rules=[],
    )
    adapter = create_execution_engine(tcfg, connection_id=connection_id)
    from datetime import date

    batch = adapter.prepare_batch(tcfg, date.today(), "full")
    engine = getattr(batch, "shared_engine", None)
    if engine is None:
        from sqlalchemy import create_engine

        engine = create_engine(
            batch.sqlalchemy_url,
            pool_pre_ping=True,
            connect_args=getattr(batch, "connect_args", None) or {},
        )
    dialect_name = getattr(getattr(engine, "dialect", None), "name", "databricks").lower()

    col_names, col_types = adapter.get_column_metadata(batch)
    base_sql = batch.query

    with engine.connect() as conn:
        cnt_row = conn.execute(sa_text(f"SELECT COUNT(*) FROM ({base_sql}) AS _p_cnt")).fetchone()
        row_count = int(cnt_row[0] or 0) if cnt_row else 0

        # Sample up to N rows cleanly for rich profiling + formatting inference without full-table scan overhead
        sample_sql = f"SELECT * FROM ({base_sql}) AS _p_smp LIMIT {int(sample_limit)}"
        rows_res = conn.execute(sa_text(sample_sql))
        fetched_cols = list(rows_res.keys())
        raw_rows = rows_res.fetchall()

    col_stats: dict[str, dict[str, Any]] = {}
    import pandas as pd

    df = pd.DataFrame(raw_rows, columns=fetched_cols) if raw_rows else pd.DataFrame(columns=col_names or fetched_cols)

    for col in (col_names or list(df.columns)):
        dtype_str = str(col_types.get(col.lower(), "string"))
        if col not in df.columns:
            col_stats[col] = {
                "dtype": dtype_str,
                "is_numeric": any(t in dtype_str.lower() for t in ("int", "float", "double", "decimal", "numeric", "bigint")),
                "null_pct": 0.0,
                "non_null_count": 0,
                "distinct_count": 0,
                "distinct_ratio": 0.0,
                "numeric_min": None,
                "numeric_max": None,
                "sample_values": [],
            }
            continue

        s = df[col]
        total_s = int(len(s))
        nulls = int(s.isna().sum())
        non_null = total_s - nulls
        null_pct = (nulls / total_s) if total_s else 0.0
        try:
            nunique = int(s.dropna().nunique())
        except Exception:
            nunique = 0

        is_num = (
            any(t in dtype_str.lower() for t in ("int", "float", "double", "decimal", "numeric", "bigint", "short", "long"))
            or pd.api.types.is_numeric_dtype(s)
        )
        num_min = None
        num_max = None
        if is_num and non_null > 0:
            try:
                nums = pd.to_numeric(s, errors="coerce").dropna()
                if len(nums) > 0:
                    vmin, vmax = float(nums.min()), float(nums.max())
                    if not math.isnan(vmin) and not math.isnan(vmax):
                        num_min, num_max = vmin, vmax
            except Exception:
                pass

        try:
            samples = [str(v) for v in s.dropna().head(12).tolist()]
        except Exception:
            samples = []

        col_stats[col] = {
            "dtype": dtype_str,
            "is_numeric": bool(is_num),
            "null_pct": round(float(null_pct), 4),
            "non_null_count": non_null,
            "distinct_count": nunique,
            "distinct_ratio": round(nunique / max(1, non_null), 4) if non_null else 0.0,
            "numeric_min": num_min,
            "numeric_max": num_max,
            "sample_values": samples,
        }

    rules, summary = profile_dataframe_columns(row_count, col_stats, table_name=table_name)
    return rules, summary


def synthesize_rules_from_prompt(
    *,
    prompt: str,
    columns: list[str],
    table_name: str,
) -> list[dict[str, Any]]:
    """
    Reverse-engineered natural-language -> DQX/IoT rule compiler.
    Parses multi-clause English DQ requirements cleanly against the real table columns.
    """
    text = (prompt or "").strip()
    if not text:
        return []

    lower_text = text.lower()
    col_lookup = {c.lower(): c for c in columns}
    # Split into clauses on '.', ';', '\n', or ' and ' when it joins distinct rules
    raw_clauses = [c.strip() for c in re.split(r"[\n;]+|(?<=\.)\s+", text) if c.strip()]
    clauses: list[str] = []
    for rc in raw_clauses or [text]:
        parts = [p.strip() for p in re.split(r"\s+and\s+(?=(?:ensure|check|verify|require|[a-z0-9_]+\s+(?:not null|never null|positive|unique)))", rc, flags=re.I) if p.strip()]
        clauses.extend(parts or [rc])

    rules: list[dict[str, Any]] = []

    _ALIAS_MAP = {
        "amount": ("amount", "fee", "price", "cost", "total", "balance", "revenue"),
        "price": ("price", "fee", "amount", "cost"),
        "cost": ("cost", "fee", "amount", "price"),
        "id": ("_id", "id"),
        "customer": ("customer", "subscriber", "user", "client", "account"),
        "email": ("email", "mail"),
        "status": ("status", "state"),
    }

    def _matched_cols(clause_low: str) -> list[str]:
        found = [orig for low, orig in col_lookup.items() if re.search(rf"\b{re.escape(low)}\b", clause_low)]
        if found:
            return found
        # Fuzzy suffix/alias column match (handles snake_case terms like customer_id -> subscriber_id)
        tokens = set(re.split(r"[^a-z0-9]+", clause_low)) - {""}
        fuzzy: list[str] = []
        for tok, suffixes in _ALIAS_MAP.items():
            if tok in tokens:
                for low, orig in col_lookup.items():
                    if any(s in low for s in suffixes) and orig not in fuzzy:
                        fuzzy.append(orig)
        return fuzzy

    for clause in clauses:
        cl = clause.lower()
        cols = _matched_cols(cl)

        # SCD Type 2 overlap clause
        if any(k in cl for k in ("scd", "overlap", "effective")) and (cols or ("scd_start_time" in col_lookup and "scd_end_time" in col_lookup)):
            s_col = col_lookup.get("scd_start_time", "scd_start_time")
            e_col = col_lookup.get("scd_end_time", "scd_end_time")
            keys = [c for c in cols if c not in (s_col, e_col)] or ([c for c in columns if c.lower().endswith("_id")][:1] or columns[:1])
            rules.append(
                _rule_dict(
                    expectation_type="expect_scd2_no_overlaps",
                    parameters={"key_columns": keys, "start_column": s_col, "end_column": e_col},
                    reason=f"NLP intent: '{clause}'",
                    severity="CRITICAL",
                    metric_group="validity_pattern",
                    rule_name="SCD2 Non-Overlap Guard",
                    rule_source="ai",
                )
            )

        # Freshness clause: e.g. "fresh within 30 minutes"
        fresh_match = re.search(r"fresh(?:ness)?.*?\b(\d+)\s*(min|minute|minutes|h|hr|hour|hours|d|day|days)\b", cl)
        if fresh_match:
            val = int(fresh_match.group(1))
            unit = fresh_match.group(2)
            mins = val * 60 if unit.startswith("h") else (val * 1440 if unit.startswith("d") else val)
            tcol = next((c for c in cols if "time" in c.lower() or "date" in c.lower()), cols[0] if cols else None)
            if tcol:
                rules.append(
                    _rule_dict(
                        expectation_type="expect_data_freshness",
                        column=tcol,
                        parameters={"column": tcol, "max_age_minutes": mins, "mode": "full_table"},
                        reason=f"NLP intent: '{clause}'",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{tcol} Freshness ({mins}m)",
                        rule_source="ai",
                    )
                )

        # No gaps / missing windows clause
        if "gap" in cl or "missing window" in cl:
            win_m = re.search(r"\b(\d+)\s*(min|minute|minutes|h|hr|hour|hours)\b", cl)
            wmin = int(win_m.group(1)) * (60 if win_m.group(2).startswith("h") else 1) if win_m else 60
            tcol = next((c for c in cols if "time" in c.lower() or "date" in c.lower()), cols[0] if cols else None)
            grp = [c for c in cols if c != tcol]
            if tcol:
                rules.append(
                    _rule_dict(
                        expectation_type="expect_no_time_series_gaps",
                        column=tcol,
                        parameters={"column": tcol, "window_minutes": wmin, **({"group_by": grp} if grp else {})},
                        reason=f"NLP intent: '{clause}'",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{tcol} No Time Gaps",
                        rule_source="ai",
                    )
                )

        # Future timestamps guard
        if "future" in cl and cols:
            tol_m = re.search(r"\b(\d+)\s*(min|minute|minutes|h|hr|hour|hours)\b", cl)
            tmin = int(tol_m.group(1)) * (60 if tol_m.group(2).startswith("h") else 1) if tol_m else 60
            tcol = next((c for c in cols if "time" in c.lower() or "date" in c.lower()), cols[0])
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_not_in_future",
                    column=tcol,
                    parameters={"column": tcol, "tolerance_minutes": tmin},
                    reason=f"NLP intent: '{clause}'",
                    severity="HIGH",
                    metric_group="validity_pattern",
                    rule_name=f"{tcol} Not Future",
                    rule_source="ai",
                )
            )

        # Array / waveform length
        arr_match = re.search(r"(?:array|waveform|length|samples?).*?\bbetween\s+(\d+)\s+(?:and|to|-)\s+(\d+)", cl)
        if arr_match and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_array_elements_valid",
                    column=cols[0],
                    parameters={
                        "column": cols[0],
                        "min_length": int(arr_match.group(1)),
                        "max_length": int(arr_match.group(2)),
                        "disallow_null_elements": True,
                    },
                    reason=f"NLP intent: '{clause}'",
                    severity="HIGH",
                    metric_group="validity_pattern",
                    rule_name=f"{cols[0]} Array Length Guard",
                    rule_source="ai",
                )
            )

        # Sentinel (e.g. 32767)
        if "32767" in cl or "sentinel" in cl:
            sent_m = re.search(r"\b(\d{3,6})\b", cl)
            sval = float(sent_m.group(1)) if sent_m else 32767.0
            for c in (cols or []):
                rules.append(
                    _rule_dict(
                        expectation_type="expect_scalar_sentinel_absent",
                        column=c,
                        parameters={"column": c, "sentinel_value": sval},
                        reason=f"NLP intent: '{clause}'",
                        severity="HIGH",
                        metric_group="validity_pattern",
                        rule_name=f"{c} No Sentinel {int(sval)}",
                        rule_source="ai",
                    )
                )

        # Not null / required
        if any(k in cl for k in ("not null", "never null", "required", "non-null", "cannot be null")) and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_not_be_null",
                    columns=cols,
                    parameters={"columns": cols},
                    reason=f"NLP intent: '{clause}'",
                    severity="HIGH",
                    metric_group="completeness",
                    rule_name=f"{', '.join(cols)} Not Null",
                    rule_source="ai",
                )
            )

        # Unique / no duplicates
        if any(k in cl for k in ("unique", "no duplicate", "distinct", "primary key")) and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_unique",
                    columns=[cols[0]],
                    parameters={"columns": [cols[0]]},
                    reason=f"NLP intent: '{clause}'",
                    severity="CRITICAL",
                    metric_group="uniqueness",
                    rule_name=f"{cols[0]} Unique",
                    rule_source="ai",
                )
            )

        # Numeric range ("between X and Y") or positivity checks when not handled as array
        rng_m = re.search(r"\bbetween\s+(-?\d+(?:\.\d+)?)\s+(?:and|to)\s+(-?\d+(?:\.\d+)?)", cl)
        if rng_m and not arr_match and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_between",
                    column=cols[0],
                    parameters={
                        "column": cols[0],
                        "min_value": float(rng_m.group(1)),
                        "max_value": float(rng_m.group(2)),
                    },
                    reason=f"NLP intent: '{clause}'",
                    severity="MEDIUM",
                    metric_group="numeric_distribution",
                    rule_name=f"{cols[0]} Between [{rng_m.group(1)}, {rng_m.group(2)}]",
                    rule_source="ai",
                )
            )
        elif any(k in cl for k in ("positive", "non-negative", "non negative", "> 0", ">= 0", "greater than zero")) and cols:
            min_val = 0.0 if any(k in cl for k in ("non-negative", "non negative", ">= 0")) else 0.01
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_between",
                    column=cols[0],
                    parameters={"column": cols[0], "min_value": min_val, "max_value": 1_000_000_000},
                    reason=f"NLP intent: '{clause}'",
                    severity="HIGH",
                    metric_group="numeric_distribution",
                    rule_name=f"{cols[0]} Positive Check",
                    rule_source="ai",
                )
            )

        # Format hints
        if "uuid" in cl and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_valid_uuid",
                    column=cols[0],
                    parameters={"column": cols[0]},
                    reason=f"NLP intent: '{clause}'",
                    severity="MEDIUM",
                    metric_group="validity_pattern",
                    rule_source="ai",
                )
            )
        if "json" in cl and cols:
            rules.append(
                _rule_dict(
                    expectation_type="expect_column_values_to_be_valid_json",
                    column=cols[0],
                    parameters={"column": cols[0]},
                    reason=f"NLP intent: '{clause}'",
                    severity="MEDIUM",
                    metric_group="validity_pattern",
                    rule_source="ai",
                )
            )

    if not rules and ("row count" in lower_text or "empty" in lower_text or "at least" in lower_text):
        m = re.search(r"\b(\d+)\b", lower_text)
        min_v = int(m.group(1)) if m else 1
        rules.append(
            _rule_dict(
                expectation_type="expect_table_row_count_to_be_between",
                parameters={"min_value": min_v, "max_value": 1_000_000_000},
                reason=f"NLP intent: '{text}'",
                severity="HIGH",
                metric_group="volume",
                rule_name=f"Table Row Count >= {min_v}",
                rule_source="ai",
            )
        )

    return rules
