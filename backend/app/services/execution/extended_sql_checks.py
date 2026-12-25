"""
Clean-room native SQL execution engine for extended DQX-inspired data quality checks.

Translates extended time-series, freshness, cross-table referential/reconciliation,
SCD Type 2 overlap, array/waveform, sentinel, and semantic format expectations into
warehouse-native SQL queries across Databricks SQL, AWS Athena, ClickHouse, PostgreSQL,
and SQLite (unit tests), returning GE-compatible validation dictionaries.
"""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

EXTENDED_NATIVE_SQL_EXPECTATIONS: frozenset[str] = frozenset(
    {
        "expect_data_freshness",
        "expect_data_fresh_per_time_window",
        "expect_no_time_series_gaps",
        "expect_column_values_not_in_future",
        "expect_no_rolling_aggr_outliers",
        "expect_foreign_key_values_to_exist",
        "expect_aggr_to_match_reference_table",
        "expect_dataset_to_match_reference",
        "expect_scd2_no_overlaps",
        "expect_array_elements_valid",
        "expect_scalar_sentinel_absent",
        "expect_column_values_to_be_valid_uuid",
        "expect_column_values_to_be_valid_ipv4",
        "expect_column_values_to_be_valid_json",
        "expect_json_to_have_keys",
        "expect_table_schema_to_match",
    }
)

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-`\"]*$")
_UUID_REGEX = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_IPV4_REGEX = (
    r"^((25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\.){3}"
    r"(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])$"
)


def _quote_ident(name: str, dialect_name: str) -> str:
    clean = (name or "").strip().strip("`\"")
    if not clean:
        return clean
    d = (dialect_name or "").lower()
    use_backtick = any(k in d for k in ("databricks", "bigquery", "athena", "trino", "presto", "spark", "mysql"))
    parts = [p.strip().strip("`\"") for p in clean.split(".") if p.strip()]
    if use_backtick:
        return ".".join(f"`{p}`" for p in parts)
    return ".".join(f'"{p}"' for p in parts)


def _quote_table_ref(ref_table: str, dialect_name: str) -> str:
    raw = (ref_table or "").strip()
    if not raw or not _SAFE_IDENT_RE.match(raw):
        raise ValueError(f"Unsafe or invalid reference table identifier: {ref_table!r}")
    return _quote_ident(raw, dialect_name)


def _normalize_list_arg(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [x.strip() for x in val.split(",") if x.strip()]
    if isinstance(val, (list, tuple, set)):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    return [str(val).strip()]


def _wrap_base(base_query: str, row_condition: str | None) -> str:
    if row_condition and isinstance(row_condition, str) and row_condition.strip():
        return f"SELECT * FROM ({base_query}) AS _base_rows WHERE {row_condition.strip()}"
    return f"SELECT * FROM ({base_query}) AS _base_rows"


def _compute_success(element_count: int, unexpected_count: int, mostly: float) -> bool:
    if element_count == 0:
        return unexpected_count == 0
    if mostly < 1.0:
        return ((element_count - unexpected_count) / max(element_count, 1)) >= mostly
    return unexpected_count == 0


def _ts_cutoff_expr(dialect_name: str, delta_minutes: int, direction: str = "minus") -> str:
    """Return SQL expression for NOW() +/- N minutes across dialects."""
    d = (dialect_name or "").lower()
    mins = abs(int(delta_minutes))
    op = "-" if direction == "minus" else "+"
    if "sqlite" in d:
        sign = "-" if direction == "minus" else "+"
        return f"datetime('now', '{sign}{mins} minutes')"
    if "clickhouse" in d:
        return f"(now() {op} INTERVAL {mins} MINUTE)"
    if "postgres" in d:
        return f"(NOW() {op} INTERVAL '{mins} minutes')"
    if "athena" in d or "trino" in d or "presto" in d:
        return f"(CURRENT_TIMESTAMP {op} INTERVAL '{mins}' MINUTE)"
    # Databricks / Spark SQL
    return f"(CURRENT_TIMESTAMP() {op} INTERVAL {mins} MINUTES)"


def _epoch_bucket_expr(col_sql: str, window_seconds: int, dialect_name: str) -> str:
    """Integer time bucket id aligned to Unix epoch windows."""
    d = (dialect_name or "").lower()
    if "sqlite" in d:
        return f"CAST(strftime('%s', {col_sql}) / {window_seconds} AS INTEGER)"
    if "clickhouse" in d:
        return f"intDiv(toUnixTimestamp({col_sql}), {window_seconds})"
    if "postgres" in d:
        return f"FLOOR(EXTRACT(EPOCH FROM {col_sql}) / {window_seconds})"
    if "athena" in d or "trino" in d or "presto" in d:
        return f"FLOOR(to_unixtime({col_sql}) / {window_seconds})"
    return f"FLOOR(UNIX_TIMESTAMP({col_sql}) / {window_seconds})"


def _regex_match_expr(col_sql: str, pattern: str, dialect_name: str) -> str:
    d = (dialect_name or "").lower()
    esc = pattern.replace("'", "''")
    if "clickhouse" in d:
        return f"match(toString({col_sql}), '{esc}')"
    if "postgres" in d:
        return f"(CAST({col_sql} AS TEXT) ~ '{esc}')"
    if "athena" in d or "trino" in d or "presto" in d:
        return f"regexp_like(CAST({col_sql} AS VARCHAR), '{esc}')"
    if "sqlite" in d:
        return f"({col_sql} IS NOT NULL)"
    return f"CAST({col_sql} AS STRING) RLIKE '{esc}'"


def execute_extended_native_sql(
    engine: Any,
    expectation: str,
    column: str | None,
    base_query: str,
    kwargs: dict[str, Any],
    *,
    dialect_name: str | None = None,
    cached_column_names: list[str] | None = None,
) -> dict[str, Any] | None:
    """
    Execute an extended DQX/IoT expectation natively via SQLAlchemy engine.
    Returns GE-compatible dict or None if unsupported.
    """
    if expectation not in EXTENDED_NATIVE_SQL_EXPECTATIONS:
        return None

    from sqlalchemy import text as sa_text

    d = (dialect_name or getattr(getattr(engine, "dialect", None), "name", "") or "databricks").lower()
    row_cond = kwargs.get("row_condition")
    base = _wrap_base(base_query, row_cond if isinstance(row_cond, str) else None)
    mostly = float(kwargs.get("mostly", 1.0) or 1.0)
    col_sql = _quote_ident(column, d) if column else ""

    def _run_counts(sql_str: str) -> tuple[int, int]:
        with engine.connect() as conn:
            row = conn.execute(sa_text(sql_str)).fetchone()
            total = int(row[0] or 0) if row else 0
            unexpected = int(row[1] or 0) if row else 0
            return total, unexpected

    # ------------------------------------------------------------------
    # 1. expect_data_freshness (DQX: is_data_fresh)
    # ------------------------------------------------------------------
    if expectation == "expect_data_freshness":
        if not col_sql:
            return None
        max_age_min = int(kwargs.get("max_age_minutes", 60))
        mode = str(kwargs.get("mode", "incremental")).lower()
        cutoff = _ts_cutoff_expr(d, max_age_min, "minus")
        if mode == "full_table":
            sql_q = (
                f"SELECT COUNT(*) AS element_count, "
                f"CASE WHEN MAX({col_sql}) IS NULL OR MAX({col_sql}) < {cutoff} THEN 1 ELSE 0 END AS unexpected_count "
                f"FROM ({base}) AS _dq"
            )
            total, unexp = _run_counts(sql_q)
            success = unexp == 0
            return {
                "success": success,
                "result": {
                    "element_count": total,
                    "unexpected_count": unexp,
                    "unexpected_percent": 0.0 if success else 100.0,
                    "details": {"max_age_minutes": max_age_min, "mode": mode},
                },
            }
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"SUM(CASE WHEN {col_sql} IS NULL OR {col_sql} < {cutoff} THEN 1 ELSE 0 END) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 2. expect_column_values_not_in_future (future timestamp guard)
    # ------------------------------------------------------------------
    if expectation == "expect_column_values_not_in_future":
        if not col_sql:
            return None
        tol_min = int(kwargs.get("tolerance_minutes", 60))
        upper = _ts_cutoff_expr(d, tol_min, "plus")
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"SUM(CASE WHEN {col_sql} > {upper} THEN 1 ELSE 0 END) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 3. expect_data_fresh_per_time_window (DQX: is_data_fresh_per_time_window)
    # ------------------------------------------------------------------
    if expectation == "expect_data_fresh_per_time_window":
        if not col_sql:
            return None
        win_min = max(1, int(kwargs.get("window_minutes", 60)))
        min_rec = max(1, int(kwargs.get("min_records_per_window", 1)))
        lookback = int(kwargs.get("lookback_windows", 24) or 24)
        win_sec = win_min * 60
        bucket = _epoch_bucket_expr(col_sql, win_sec, d)
        cutoff = _ts_cutoff_expr(d, win_min * lookback, "minus")
        sql_q = (
            f"WITH _buckets AS ("
            f"  SELECT {bucket} AS bucket_id, COUNT(*) AS cnt "
            f"  FROM ({base}) AS _dq WHERE {col_sql} >= {cutoff} GROUP BY {bucket}"
            f") "
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN cnt < {min_rec} THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM _buckets"
        )
        total, unexp = _run_counts(sql_q)
        success = total > 0 and unexp == 0
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp if total > 0 else 1,
                "unexpected_percent": round(((unexp if total > 0 else 1) / max(total, 1)) * 100, 4),
                "details": {
                    "window_minutes": win_min,
                    "min_records_per_window": min_rec,
                    "lookback_windows": lookback,
                    "windows_observed": total,
                },
            },
        }

    # ------------------------------------------------------------------
    # 4. expect_no_time_series_gaps (DQX: has_no_gaps_per_time_window)
    # ------------------------------------------------------------------
    if expectation == "expect_no_time_series_gaps":
        if not col_sql:
            return None
        win_min = max(1, int(kwargs.get("window_minutes", 60)))
        group_cols = _normalize_list_arg(kwargs.get("group_by"))
        win_sec = win_min * 60
        bucket = _epoch_bucket_expr(col_sql, win_sec, d)
        grp_select = ", ".join(_quote_ident(g, d) for g in group_cols)
        grp_prefix = f"{grp_select}, " if grp_select else ""
        part_clause = f"PARTITION BY {grp_select} " if grp_select else ""
        sql_q = (
            f"WITH _distinct_buckets AS ("
            f"  SELECT DISTINCT {grp_prefix}{bucket} AS bucket_id "
            f"  FROM ({base}) AS _dq WHERE {col_sql} IS NOT NULL"
            f"), _ordered AS ("
            f"  SELECT bucket_id, LEAD(bucket_id) OVER ({part_clause}ORDER BY bucket_id) AS next_bucket "
            f"  FROM _distinct_buckets"
            f") "
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN next_bucket IS NOT NULL AND (next_bucket - bucket_id) > 1 THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM _ordered"
        )
        total, unexp = _run_counts(sql_q)
        success = unexp == 0
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 5. expect_no_rolling_aggr_outliers (DQX: has_no_aggr_outliers)
    # ------------------------------------------------------------------
    if expectation == "expect_no_rolling_aggr_outliers":
        if not col_sql:
            return None
        time_col = str(kwargs.get("time_column") or "").strip()
        if not time_col:
            raise ValueError("time_column is required for expect_no_rolling_aggr_outliers")
        t_sql = _quote_ident(time_col, d)
        aggr_type = str(kwargs.get("aggr_type", "avg")).upper()
        if aggr_type not in {"AVG", "SUM", "MIN", "MAX", "COUNT"}:
            aggr_type = "AVG"
        sigma = float(kwargs.get("sigma", 3.0))
        lookback = max(2, int(kwargs.get("lookback_num_intervals", 14)))
        time_interval_min = int(kwargs.get("window_minutes", 1440))
        bucket = _epoch_bucket_expr(t_sql, time_interval_min * 60, d)
        group_cols = _normalize_list_arg(kwargs.get("group_by"))
        grp_select = ", ".join(_quote_ident(g, d) for g in group_cols)
        grp_prefix = f"{grp_select}, " if grp_select else ""
        part_clause = f"PARTITION BY {grp_select} " if grp_select else ""
        sql_q = (
            f"WITH _series AS ("
            f"  SELECT {grp_prefix}{bucket} AS bucket_id, CAST({aggr_type}({col_sql}) AS DOUBLE) AS metric_val "
            f"  FROM ({base}) AS _dq WHERE {t_sql} IS NOT NULL GROUP BY {grp_prefix}{bucket}"
            f"), _stats AS ("
            f"  SELECT bucket_id, metric_val, "
            f"    AVG(metric_val) OVER ({part_clause}ORDER BY bucket_id ROWS BETWEEN {lookback} PRECEDING AND 1 PRECEDING) AS roll_mean, "
            f"    STDDEV_POP(metric_val) OVER ({part_clause}ORDER BY bucket_id ROWS BETWEEN {lookback} PRECEDING AND 1 PRECEDING) AS roll_std, "
            f"    COUNT(metric_val) OVER ({part_clause}ORDER BY bucket_id ROWS BETWEEN {lookback} PRECEDING AND 1 PRECEDING) AS prev_cnt "
            f"  FROM _series"
            f") "
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN prev_cnt >= 3 AND roll_std > 0 AND ABS(metric_val - roll_mean) > ({sigma} * roll_std) THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM _stats"
        )
        total, unexp = _run_counts(sql_q)
        success = unexp == 0
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 6. expect_foreign_key_values_to_exist (DQX: foreign_key)
    # ------------------------------------------------------------------
    if expectation == "expect_foreign_key_values_to_exist":
        fk_cols = _normalize_list_arg(kwargs.get("columns") or column)
        ref_table = _quote_table_ref(str(kwargs.get("ref_table") or ""), d)
        ref_cols = _normalize_list_arg(kwargs.get("ref_columns") or kwargs.get("ref_column") or fk_cols)
        if not fk_cols or len(fk_cols) != len(ref_cols):
            raise ValueError("columns and ref_columns must have the same non-zero length")
        null_safe = bool(kwargs.get("null_safe", False))
        join_terms = []
        non_null_terms = []
        for fc, rc in zip(fk_cols, ref_cols):
            f_sql = _quote_ident(fc, d)
            r_sql = _quote_ident(rc, d)
            if null_safe:
                join_terms.append(f"(src.{f_sql} = ref.{r_sql} OR (src.{f_sql} IS NULL AND ref.{r_sql} IS NULL))")
            else:
                join_terms.append(f"src.{f_sql} = ref.{r_sql}")
                non_null_terms.append(f"_s.{f_sql} IS NOT NULL")
        first_ref = _quote_ident(ref_cols[0], d)
        src_filter = f"WHERE {' AND '.join(non_null_terms)}" if non_null_terms else ""
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN ref.{first_ref} IS NULL THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM (SELECT * FROM ({base}) AS _s {src_filter}) src "
            f"LEFT JOIN (SELECT DISTINCT {', '.join(_quote_ident(rc, d) for rc in ref_cols)} FROM {ref_table}) ref "
            f"ON {' AND '.join(join_terms)}"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 7. expect_aggr_to_match_reference_table (DQX: aggr_matches_dataset)
    # ------------------------------------------------------------------
    if expectation == "expect_aggr_to_match_reference_table":
        ref_table = _quote_table_ref(str(kwargs.get("ref_table") or ""), d)
        aggr_type = str(kwargs.get("aggr_type", "count")).upper()
        if aggr_type not in {"COUNT", "SUM", "AVG", "MIN", "MAX"}:
            aggr_type = "COUNT"
        src_col = _quote_ident(column or "*", d) if (column and column != "*") else "*"
        ref_col = _quote_ident(str(kwargs.get("ref_column") or column or "*"), d) if (kwargs.get("ref_column") or (column and column != "*")) else "*"
        if aggr_type == "COUNT" and src_col == "*":
            src_aggr = "COUNT(*)"
            ref_aggr = "COUNT(*)"
        else:
            src_aggr = f"{aggr_type}({src_col})"
            ref_aggr = f"{aggr_type}({ref_col})"
        rel_tol = float(kwargs.get("rel_tolerance", 0.0) or 0.0)
        abs_tol = float(kwargs.get("abs_tolerance", 0.0) or 0.0)
        sql_q = (
            f"SELECT CAST(s.val AS DOUBLE), CAST(r.val AS DOUBLE) "
            f"FROM (SELECT {src_aggr} AS val FROM ({base}) AS _s) s "
            f"CROSS JOIN (SELECT {ref_aggr} AS val FROM {ref_table}) r"
        )
        with engine.connect() as conn:
            row = conn.execute(sa_text(sql_q)).fetchone()
            s_val = float(row[0] or 0.0) if row else 0.0
            r_val = float(row[1] or 0.0) if row else 0.0
        diff = abs(s_val - r_val)
        allowed = max(abs_tol, rel_tol * max(abs(r_val), 1e-9))
        success = diff <= allowed
        return {
            "success": success,
            "result": {
                "element_count": 1,
                "unexpected_count": 0 if success else 1,
                "observed_value": s_val,
                "details": {"source_value": s_val, "reference_value": r_val, "diff": diff, "allowed_tolerance": allowed},
            },
        }

    # ------------------------------------------------------------------
    # 8. expect_dataset_to_match_reference (DQX: compare_datasets)
    # ------------------------------------------------------------------
    if expectation == "expect_dataset_to_match_reference":
        key_cols = _normalize_list_arg(kwargs.get("key_columns") or kwargs.get("columns") or column)
        ref_table = _quote_table_ref(str(kwargs.get("ref_table") or ""), d)
        if not key_cols:
            raise ValueError("key_columns is required for expect_dataset_to_match_reference")
        compare_cols = _normalize_list_arg(kwargs.get("compare_columns"))
        join_expr = " AND ".join(f"s.{_quote_ident(k, d)} = r.{_quote_ident(k, d)}" for k in key_cols)
        first_key = _quote_ident(key_cols[0], d)
        mismatch_terms = [f"r.{first_key} IS NULL", f"s.{first_key} IS NULL"]
        for c in compare_cols:
            qc = _quote_ident(c, d)
            mismatch_terms.append(f"(COALESCE(CAST(s.{qc} AS VARCHAR), '__NULL__') <> COALESCE(CAST(r.{qc} AS VARCHAR), '__NULL__'))" if "athena" in d or "postgres" in d else f"(NOT (s.{qc} <=> r.{qc}))" if "databricks" in d or "spark" in d else f"(s.{qc} IS NOT r.{qc})")
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN ({' OR '.join(mismatch_terms)}) THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) s FULL OUTER JOIN {ref_table} r ON {join_expr}"
        )
        if "sqlite" in d:
            # SQLite <3.39 or compatibility: left-anti check
            sql_q = (
                f"SELECT COUNT(*) AS element_count, "
                f"COALESCE(SUM(CASE WHEN r.{first_key} IS NULL THEN 1 ELSE 0 END), 0) AS unexpected_count "
                f"FROM ({base}) s LEFT JOIN {ref_table} r ON {join_expr}"
            )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 9. expect_scd2_no_overlaps (SCD Type 2 non-overlapping interval check)
    # ------------------------------------------------------------------
    if expectation == "expect_scd2_no_overlaps":
        key_cols = _normalize_list_arg(kwargs.get("key_columns") or kwargs.get("columns") or column)
        start_col = str(kwargs.get("start_column") or "scd_start_time").strip()
        end_col = str(kwargs.get("end_column") or "scd_end_time").strip()
        if not key_cols:
            raise ValueError("key_columns is required for expect_scd2_no_overlaps")
        part_by = ", ".join(_quote_ident(k, d) for k in key_cols)
        s_sql = _quote_ident(start_col, d)
        e_sql = _quote_ident(end_col, d)
        sql_q = (
            f"WITH _w AS ("
            f"  SELECT {s_sql} AS st, {e_sql} AS en, "
            f"    LEAD({s_sql}) OVER (PARTITION BY {part_by} ORDER BY {s_sql} ASC) AS next_st, "
            f"    SUM(CASE WHEN {e_sql} IS NULL THEN 1 ELSE 0 END) OVER (PARTITION BY {part_by}) AS open_cnt "
            f"  FROM ({base}) AS _dq"
            f") "
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN st IS NULL OR (en IS NOT NULL AND en < st) "
            f"  OR (next_st IS NOT NULL AND (en IS NULL OR en > next_st)) "
            f"  OR open_cnt > 1 THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM _w"
        )
        total, unexp = _run_counts(sql_q)
        success = unexp == 0
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
                "details": {"key_columns": key_cols, "start_column": start_col, "end_column": end_col},
            },
        }

    # ------------------------------------------------------------------
    # 10. expect_array_elements_valid (DQX array_path + waveform checks)
    # ------------------------------------------------------------------
    if expectation == "expect_array_elements_valid":
        if not col_sql:
            return None
        min_len = int(kwargs.get("min_length", 1))
        max_len = kwargs.get("max_length")
        no_nulls = bool(kwargs.get("disallow_null_elements", True))
        if "postgres" in d:
            len_fn = f"CARDINALITY({col_sql})"
            null_elem_check = f"EXISTS (SELECT 1 FROM unnest({col_sql}) AS _el WHERE _el IS NULL)" if no_nulls else "FALSE"
        elif "clickhouse" in d:
            len_fn = f"length({col_sql})"
            null_elem_check = f"arrayExists(x -> isNull(x), {col_sql})" if no_nulls else "0"
        elif "athena" in d or "trino" in d:
            len_fn = f"cardinality({col_sql})"
            null_elem_check = f"any_match({col_sql}, x -> x IS NULL)" if no_nulls else "FALSE"
        else:
            # Databricks / Spark SQL
            len_fn = f"SIZE({col_sql})"
            null_elem_check = f"EXISTS({col_sql}, x -> x IS NULL)" if no_nulls else "FALSE"
        fail_terms = [f"{col_sql} IS NULL", f"{len_fn} < {min_len}"]
        if max_len is not None:
            fail_terms.append(f"{len_fn} > {int(max_len)}")
        if no_nulls:
            fail_terms.append(null_elem_check)
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN ({' OR '.join(fail_terms)}) THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 11. expect_scalar_sentinel_absent (IoT SCALAR_UNSET=32767 guard)
    # ------------------------------------------------------------------
    if expectation == "expect_scalar_sentinel_absent":
        if not col_sql:
            return None
        sentinel = float(kwargs.get("sentinel_value", 32767))
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN {col_sql} = {sentinel} THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 12 & 13. UUID / IPv4 / JSON format checks (DQX check_funcs)
    # ------------------------------------------------------------------
    if expectation in ("expect_column_values_to_be_valid_uuid", "expect_column_values_to_be_valid_ipv4"):
        if not col_sql:
            return None
        pat = _UUID_REGEX if expectation.endswith("uuid") else _IPV4_REGEX
        match_expr = _regex_match_expr(col_sql, pat, d)
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN {col_sql} IS NOT NULL AND NOT ({match_expr}) THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    if expectation == "expect_column_values_to_be_valid_json":
        if not col_sql:
            return None
        if "clickhouse" in d:
            valid_expr = f"isValidJSON(toString({col_sql}))"
        elif "athena" in d or "trino" in d:
            valid_expr = f"TRY(json_parse({col_sql})) IS NOT NULL"
        else:
            # Databricks / Spark SQL
            valid_expr = f"schema_of_json(CAST({col_sql} AS STRING)) IS NOT NULL"
            # Note: FROM_JSON / GET_JSON_OBJECT is non-throwing on Spark; use get_json_object check
            valid_expr = f"from_json(CAST({col_sql} AS STRING), 'MAP<STRING, STRING>') IS NOT NULL OR CAST({col_sql} AS STRING) LIKE '[%]'"
        if "sqlite" in d:
            valid_expr = f"json_valid({col_sql})"
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN {col_sql} IS NOT NULL AND NOT ({valid_expr}) THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    if expectation == "expect_json_to_have_keys":
        if not col_sql:
            return None
        req_keys = _normalize_list_arg(kwargs.get("required_keys"))
        if not req_keys:
            raise ValueError("required_keys is required for expect_json_to_have_keys")
        missing_terms = []
        for rk in req_keys:
            rk_esc = rk.replace("'", "''")
            if "sqlite" in d:
                missing_terms.append(f"(NOT json_valid({col_sql}) OR json_extract({col_sql}, '$.{rk_esc}') IS NULL)")
            elif "clickhouse" in d:
                missing_terms.append(f"NOT JSONHas(toString({col_sql}), '{rk_esc}')")
            elif "athena" in d or "trino" in d:
                missing_terms.append(f"json_extract_scalar({col_sql}, '$.{rk_esc}') IS NULL")
            else:
                missing_terms.append(f"get_json_object(CAST({col_sql} AS STRING), '$.{rk_esc}') IS NULL")
        sql_q = (
            f"SELECT COUNT(*) AS element_count, "
            f"COALESCE(SUM(CASE WHEN {col_sql} IS NULL OR {' OR '.join(missing_terms)} THEN 1 ELSE 0 END), 0) AS unexpected_count "
            f"FROM ({base}) AS _dq"
        )
        total, unexp = _run_counts(sql_q)
        success = _compute_success(total, unexp, mostly)
        return {
            "success": success,
            "result": {
                "element_count": total,
                "unexpected_count": unexp,
                "unexpected_percent": round((unexp / max(total, 1)) * 100, 4),
            },
        }

    # ------------------------------------------------------------------
    # 15. expect_table_schema_to_match (DQX: has_valid_schema)
    # ------------------------------------------------------------------
    if expectation == "expect_table_schema_to_match":
        expected_cols = _normalize_list_arg(kwargs.get("expected_columns") or kwargs.get("column_set"))
        if not expected_cols:
            raise ValueError("expected_columns is required for expect_table_schema_to_match")
        actual_cols = set(c.lower() for c in (cached_column_names or []))
        if not actual_cols:
            with engine.connect() as conn:
                res = conn.execute(sa_text(f"SELECT * FROM ({base_query}) AS _schema_probe LIMIT 0"))
                actual_cols = {str(k).lower() for k in res.keys()}
        missing = [c for c in expected_cols if c.lower() not in actual_cols]
        success = len(missing) == 0
        return {
            "success": success,
            "result": {
                "element_count": len(expected_cols),
                "unexpected_count": len(missing),
                "missing_columns": missing,
                "observed_value": sorted(actual_cols),
            },
        }

    return None
