"""
Inline Row-Level Quarantine / Split Engine & PySpark EMR Exporter (DQX-inspired).

Evaluates row-level rules against a table to split valid vs. quarantined/DLQ rows
with per-row `_dq_error_rules` / `_dq_warning_rules` metadata, optionally writes
quarantined rows to a Delta DLQ table, and exports standalone PySpark scripts for
enterprise AWS EMR Serverless pipelines.
"""
from __future__ import annotations

import datetime
import logging
import re
from typing import Any

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.config_store import load_table_config

logger = logging.getLogger(__name__)

_SAFE_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-`\"]*$")


def _quote_ident(name: str, dialect_name: str) -> str:
    d = (dialect_name or "").lower()
    use_backtick = any(k in d for k in ("databricks", "bigquery", "athena", "trino", "presto", "spark", "mysql"))
    parts = [p.strip().strip('`"') for p in name.split(".") if p.strip()]
    return ".".join(f"`{p}`" if use_backtick else f'"{p}"' for p in parts)


def _row_failure_predicate(rule: RuleConfig, dialect_name: str) -> str | None:
    """
    Translate a row-level rule into a SQL boolean expression that evaluates TRUE
    when a row VIOLATES the rule. Returns None for table-aggregate rules.
    """
    exp = rule.expectation
    kw = dict(rule.kwargs or {})
    col_raw = kw.get("column") or rule.column or ((kw.get("columns") or rule.columns or [None])[0])
    if not col_raw:
        return None
    col = _quote_ident(str(col_raw), dialect_name)
    d = (dialect_name or "").lower()

    if exp == "expect_column_values_to_not_be_null":
        cols = kw.get("columns") or rule.columns or [col_raw]
        return "(" + " OR ".join(f"{_quote_ident(str(c), dialect_name)} IS NULL" for c in cols) + ")"
    if exp == "expect_column_values_to_be_null":
        return f"({col} IS NOT NULL)"
    if exp == "expect_column_values_to_be_between":
        terms = []
        if kw.get("min_value") is not None:
            terms.append(f"{col} < {kw['min_value']}")
        if kw.get("max_value") is not None:
            terms.append(f"{col} > {kw['max_value']}")
        return f"({' OR '.join(terms)})" if terms else None
    if exp == "expect_column_values_to_be_in_set":
        vals = kw.get("value_set") or []
        if not vals:
            return None
        quoted = ", ".join(f"'{str(v).replace(chr(39), chr(39)*2)}'" for v in vals)
        return f"({col} IS NULL OR CAST({col} AS VARCHAR(512)) NOT IN ({quoted}))" if "postgres" in d or "sqlite" in d else f"({col} IS NULL OR CAST({col} AS STRING) NOT IN ({quoted}))"
    if exp == "expect_column_values_to_not_be_in_set":
        vals = kw.get("value_set") or []
        if not vals:
            return None
        quoted = ", ".join(f"'{str(v).replace(chr(39), chr(39)*2)}'" for v in vals)
        return f"(CAST({col} AS STRING) IN ({quoted}))"
    if exp == "expect_scalar_sentinel_absent":
        sent = float(kw.get("sentinel_value", 32767))
        return f"({col} = {sent})"
    if exp == "expect_column_values_not_in_future":
        tol = int(kw.get("tolerance_minutes", 60))
        if "sqlite" in d:
            cutoff = f"datetime('now', '+{tol} minutes')"
        elif "postgres" in d:
            cutoff = f"(NOW() + INTERVAL '{tol} minutes')"
        elif "clickhouse" in d:
            cutoff = f"(now() + INTERVAL {tol} MINUTE)"
        else:
            cutoff = f"(CURRENT_TIMESTAMP() + INTERVAL {tol} MINUTES)"
        return f"({col} > {cutoff})"
    if exp == "expect_data_freshness":
        mins = int(kw.get("max_age_minutes", 60))
        if "sqlite" in d:
            cutoff = f"datetime('now', '-{mins} minutes')"
        elif "postgres" in d:
            cutoff = f"(NOW() - INTERVAL '{mins} minutes')"
        elif "clickhouse" in d:
            cutoff = f"(now() - INTERVAL {mins} MINUTE)"
        else:
            cutoff = f"(CURRENT_TIMESTAMP() - INTERVAL {mins} MINUTES)"
        return f"({col} IS NULL OR {col} < {cutoff})"
    if exp == "expect_array_elements_valid":
        min_l = int(kw.get("min_length", 1))
        max_l = kw.get("max_length")
        if "postgres" in d:
            lfn = f"CARDINALITY({col})"
        elif "clickhouse" in d:
            lfn = f"length({col})"
        else:
            lfn = f"SIZE({col})"
        parts = [f"{col} IS NULL", f"{lfn} < {min_l}"]
        if max_l is not None:
            parts.append(f"{lfn} > {int(max_l)}")
        return "(" + " OR ".join(parts) + ")"
    if exp in ("expect_column_values_to_match_regex", "expect_column_values_to_be_valid_uuid", "expect_column_values_to_be_valid_ipv4"):
        if exp.endswith("uuid"):
            pat = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
        elif exp.endswith("ipv4"):
            pat = r"^((25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\.){3}(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])$"
        else:
            pat = str(kw.get("regex") or "")
        if not pat or "sqlite" in d:
            return None
        esc = pat.replace("'", "''")
        if "postgres" in d:
            return f"({col} IS NOT NULL AND NOT (CAST({col} AS TEXT) ~ '{esc}'))"
        if "clickhouse" in d:
            return f"({col} IS NOT NULL AND NOT match(toString({col}), '{esc}'))"
        return f"({col} IS NOT NULL AND NOT (CAST({col} AS STRING) RLIKE '{esc}'))"
    if exp == "expect_column_values_to_match_like_pattern":
        pat = str(kw.get("like_pattern") or "").replace("'", "''")
        if not pat:
            return None
        return f"({col} IS NOT NULL AND {col} NOT LIKE '{pat}')"
    return None


def _is_error_severity(rule: RuleConfig) -> bool:
    sev = str(getattr(rule.severity, "value", rule.severity) or "MEDIUM").upper()
    crit_override = str((rule.meta or {}).get("criticality") or "").lower()
    if crit_override == "warn":
        return False
    if crit_override == "error":
        return True
    return sev in {"HIGH", "CRITICAL"}


def run_quarantine_split(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    sample_limit: int = 50,
    materialize_table: str | None = None,
) -> dict[str, Any]:
    """
    Evaluate all active row-level checks against `table_name` and return split metrics
    (valid_rows, quarantined_rows, warning_rows, quarantined_sample_rows).
    Optionally persists quarantined rows to `materialize_table`.
    """
    from sqlalchemy import text as sa_text
    from app.services.execution.engine_factory import create_execution_engine

    cfg = load_table_config(datasource, table_name, connection_id=connection_id)
    if cfg is None:
        raise ValueError(f"No rule configuration found for table '{table_name}'. Add rules first.")

    active_rules = [r for r in cfg.rules if r.enabled and r.lifecycle_status == "ACTIVE"]
    adapter = create_execution_engine(cfg, connection_id=connection_id)
    batch = adapter.prepare_batch(cfg, datetime.date.today(), "full")
    engine = getattr(batch, "shared_engine", None)
    if engine is None:
        from sqlalchemy import create_engine

        engine = create_engine(
            batch.sqlalchemy_url,
            pool_pre_ping=True,
            connect_args=getattr(batch, "connect_args", None) or {},
        )
    dialect_name = getattr(getattr(engine, "dialect", None), "name", "databricks").lower()

    error_tags: list[str] = []
    warn_tags: list[str] = []
    error_preds: list[str] = []
    warn_preds: list[str] = []
    applied_rule_names: list[str] = []
    skipped_aggregate_rules: list[str] = []

    for r in active_rules:
        pred = _row_failure_predicate(r, dialect_name)
        label = (r.rule_name or r.rule_id or r.expectation).replace("'", "''")
        if pred is None:
            skipped_aggregate_rules.append(r.rule_name or r.rule_id)
            continue
        applied_rule_names.append(r.rule_name or r.rule_id)
        if _is_error_severity(r):
            error_preds.append(pred)
            error_tags.append(f"CASE WHEN {pred} THEN '{label}' ELSE NULL END")
        else:
            warn_preds.append(pred)
            warn_tags.append(f"CASE WHEN {pred} THEN '{label}' ELSE NULL END")

    if not error_preds and not warn_preds:
        return {
            "table_name": table_name,
            "datasource": datasource,
            "total_rows": 0,
            "valid_rows": 0,
            "quarantined_rows": 0,
            "warning_rows": 0,
            "quarantine_rate_pct": 0.0,
            "applied_row_rules": applied_rule_names,
            "skipped_aggregate_rules": skipped_aggregate_rules,
            "quarantined_samples": [],
            "materialized_table": None,
            "message": "No row-level predicates matched enabled rules.",
        }

    err_any = "(" + " OR ".join(error_preds) + ")" if error_preds else "(1 = 0)"
    warn_any = "(" + " OR ".join(warn_preds) + ")" if warn_preds else "(1 = 0)"
    base_q = batch.query

    counts_sql = (
        f"SELECT COUNT(*) AS total_rows, "
        f"COALESCE(SUM(CASE WHEN {err_any} THEN 1 ELSE 0 END), 0) AS quarantined_rows, "
        f"COALESCE(SUM(CASE WHEN NOT {err_any} AND {warn_any} THEN 1 ELSE 0 END), 0) AS warning_rows "
        f"FROM ({base_q}) AS _q_src"
    )

    with engine.connect() as conn:
        crow = conn.execute(sa_text(counts_sql)).fetchone()
        total_rows = int(crow[0] or 0) if crow else 0
        quarantined_rows = int(crow[1] or 0) if crow else 0
        warning_rows = int(crow[2] or 0) if crow else 0
        valid_rows = max(0, total_rows - quarantined_rows)

        concat_parts = ", ".join(error_tags + warn_tags)
        sample_sql = (
            f"SELECT _q_src.*, "
            f"{err_any} AS _dq_is_quarantined, "
            f"{warn_any} AS _dq_has_warnings "
            f"FROM ({base_q}) AS _q_src "
            f"WHERE {err_any} OR {warn_any} "
            f"LIMIT {int(max(1, min(sample_limit, 200)))}"
        )
        res = conn.execute(sa_text(sample_sql))
        cols = list(res.keys())
        samples: list[dict[str, Any]] = []
        for row in res.fetchall():
            rec = {}
            for k, v in zip(cols, row):
                rec[k] = v.isoformat() if hasattr(v, "isoformat") else (str(v) if isinstance(v, (bytes, bytearray)) else v)
            samples.append(rec)

        mat_target: str | None = None
        if materialize_table and materialize_table.strip():
            raw_tgt = materialize_table.strip()
            if not _SAFE_TABLE_RE.match(raw_tgt):
                raise ValueError(f"Invalid target quarantine table name: {raw_tgt!r}")
            tgt_sql = _quote_ident(raw_tgt, dialect_name)
            dlq_sql = (
                f"CREATE OR REPLACE TABLE {tgt_sql} AS "
                f"SELECT _q_src.*, CURRENT_TIMESTAMP() AS _dq_quarantined_at "
                f"FROM ({base_q}) AS _q_src WHERE {err_any}"
            )
            conn.execute(sa_text(dlq_sql))
            mat_target = raw_tgt

    return {
        "table_name": table_name,
        "datasource": datasource,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "quarantined_rows": quarantined_rows,
        "warning_rows": warning_rows,
        "quarantine_rate_pct": round((quarantined_rows / max(total_rows, 1)) * 100, 3),
        "applied_row_rules": applied_rule_names,
        "skipped_aggregate_rules": skipped_aggregate_rules,
        "quarantined_samples": samples,
        "materialized_table": mat_target,
    }


def generate_emr_pyspark_script(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    quarantine_table: str | None = None,
) -> dict[str, Any]:
    """
    Generate a clean-room PySpark validation & split/quarantine script ready for
    AWS EMR Serverless (Spark 3.5 + Delta Lake) or Databricks Jobs.
    """
    cfg = load_table_config(datasource, table_name, connection_id=connection_id)
    rules = [r for r in (cfg.rules if cfg else []) if r.enabled and r.lifecycle_status == "ACTIVE"]
    dlq_name = quarantine_table or f"{table_name}_quarantine"

    check_lines: list[str] = []
    for idx, r in enumerate(rules, 1):
        pred = _row_failure_predicate(r, "spark")
        sev = "error" if _is_error_severity(r) else "warn"
        name = (r.rule_name or r.rule_id or r.expectation).replace('"', "'")
        if pred:
            check_lines.append(
                f'    RuleSpec(name="{name}", severity="{sev}", fail_expr="{pred.replace(chr(34), chr(92)+chr(34))}"),'
            )
        else:
            check_lines.append(
                f'    # Aggregate rule (run pre/post batch): {r.expectation} ({name})'
            )

    rules_block = "\n".join(check_lines) if check_lines else '    # No active row-level rules configured yet'

    script = f'''"""
Auto-generated PySpark DQ & Quarantine Pipeline for AWS EMR Serverless / Delta Lake.
Source Table : {table_name}
DLQ Target   : {dlq_name}
Rules Count  : {len(rules)}
"""
from __future__ import annotations
from dataclasses import dataclass
from pyspark.sql import DataFrame, SparkSession
import pyspark.sql.functions as F


@dataclass(frozen=True)
class RuleSpec:
    name: str
    severity: str  # "error" -> quarantine | "warn" -> annotate only
    fail_expr: str


RULES: list[RuleSpec] = [
{rules_block}
]


def apply_dq_and_split(df: DataFrame) -> tuple[DataFrame, DataFrame, dict[str, int]]:
    """Evaluate all configured DQ rules in a single pass and split valid vs. quarantined rows."""
    error_cols = [
        F.when(F.expr(r.fail_expr), F.lit(r.name))
        for r in RULES if r.severity == "error"
    ]
    warn_cols = [
        F.when(F.expr(r.fail_expr), F.lit(r.name))
        for r in RULES if r.severity == "warn"
    ]

    annotated = (
        df.withColumn("_dq_errors", F.array_compact(F.array(*error_cols)) if error_cols else F.array())
          .withColumn("_dq_warnings", F.array_compact(F.array(*warn_cols)) if warn_cols else F.array())
          .withColumn("_dq_checked_at", F.current_timestamp())
    )

    quarantined_df = annotated.filter(F.size("_dq_errors") > 0)
    valid_df = annotated.filter(F.size("_dq_errors") == 0).drop("_dq_errors")

    total_cnt = annotated.count()
    quarantined_cnt = quarantined_df.count()
    metrics = {{
        "total_rows": total_cnt,
        "valid_rows": total_cnt - quarantined_cnt,
        "quarantined_rows": quarantined_cnt,
    }}
    return valid_df, quarantined_df, metrics


if __name__ == "__main__":
    spark = SparkSession.builder.appName("dq-quarantine-{table_name.split('.')[-1]}").getOrCreate()
    source_df = spark.table("{table_name}")
    valid_df, quarantined_df, summary = apply_dq_and_split(source_df)
    print("DQ Summary:", summary)
    if summary["quarantined_rows"] > 0:
        quarantined_df.write.format("delta").mode("append").saveAsTable("{dlq_name}")
'''
    return {
        "table_name": table_name,
        "quarantine_table": dlq_name,
        "rules_count": len(rules),
        "pyspark_code": script,
    }
