"""
Phase 8: Advanced Data Quality Capabilities Service.
Author: Bijjam Rakesh Reddy | Powered by Info Services (https://www.infoservices.com/)

Provides unified, warehouse-agnostic capabilities beyond pass/fail rule runs:
1. Data freshness monitoring (DESCRIBE DETAIL / max timestamp column / SLA tracking)
2. Schema drift detection against saved baseline or rule contract + impacted rules
3. Execution & score trend velocity + run-metric anomaly analysis
4. Dependency & lineage impact insights (upstream/downstream blast radius)
5. Actionable quality recommendations & GERuleValidator-checked rule synthesis
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.core.config import get_settings
from app.domain.models import DatasourceType, ExecutionEngine, TableConfig
from app.services.config_store import load_table_config, save_table_config
from app.services.ge_rule_validator import GERuleValidator
from app.services.platform.store_factory import get_anomaly_store, get_results_store
from app.services.suggest_rules_schema import normalize_column

logger = logging.getLogger(__name__)

_DEFAULT_FRESHNESS_HOURS = 24.0
_TIMESTAMP_COLUMN_HINTS = (
    "updated_at",
    "modified_at",
    "last_modified",
    "ingested_at",
    "loaded_at",
    "event_time",
    "created_at",
    "collection_time",
    "timestamp",
    "ts",
)
_NUMERIC_TYPE_HINTS = ("int", "bigint", "smallint", "tinyint", "float", "double", "decimal", "numeric", "real")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    text = str(raw).strip()
    if not text:
        return None
    try:
        cleaned = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _normalize_sql_type(raw_type: Any) -> str:
    txt = str(raw_type or "string").strip().lower()
    if not txt:
        return "string"
    if "(" in txt and txt.startswith(("varchar", "char", "nvarchar")):
        return "string"
    if txt in ("varchar", "text", "nvarchar", "char"):
        return "string"
    if txt in ("int4", "integer"):
        return "int"
    if txt in ("int8", "long"):
        return "bigint"
    if txt in ("float8", "double precision"):
        return "double"
    if txt in ("float4", "real"):
        return "float"
    if txt in ("bool",):
        return "boolean"
    return txt


def _quote_sql_ident(name: str, dialect_name: str) -> str:
    d = (dialect_name or "").lower()
    use_backtick = any(k in d for k in ("databricks", "bigquery", "athena", "trino", "presto", "spark", "mysql"))
    parts = [p.strip().strip('`"') for p in str(name or "").split(".") if p.strip()]
    if use_backtick:
        return ".".join(f"`{p}`" for p in parts)
    return ".".join(f'"{p}"' for p in parts)


def _invalidate_table_config_cache(datasource: str, table_name: str) -> None:
    try:
        from app.services.platform.metadata_cache import invalidate_prefix

        env = get_settings().environment.value
        ds_lower = (datasource or "").strip().lower()
        invalidate_prefix("table_config", (env, ds_lower, table_name))
    except Exception:
        pass


def _load_or_shell_config(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
) -> TableConfig:
    try:
        ds_enum = DatasourceType((datasource or "").strip().lower())
    except Exception:
        ds_enum = DatasourceType.databricks

    existing = load_table_config(ds_enum, table_name, connection_id=connection_id)
    if existing is not None:
        if connection_id and existing.connection_id != connection_id:
            return existing.model_copy(update={"connection_id": connection_id})
        return existing

    return TableConfig(
        table_name=table_name,
        datasource=ds_enum,
        execution_engine=ExecutionEngine.sql,
        connection_id=connection_id,
        rules=[],
    )


def _open_sql_batch(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> tuple[Any, Any, Any, str, TableConfig]:
    from datetime import date
    from sqlalchemy import create_engine
    from app.services.execution.engine_factory import create_execution_engine

    tcfg = _load_or_shell_config(datasource, table_name, connection_id)
    sql_cfg = tcfg.model_copy(update={"execution_engine": ExecutionEngine.sql, "table_name": table_name})
    adapter = create_execution_engine(sql_cfg, connection_id=connection_id or tcfg.connection_id)
    batch = adapter.prepare_batch(sql_cfg, date.today(), "full")
    engine = getattr(batch, "shared_engine", None)
    if engine is None:
        engine = create_engine(
            batch.sqlalchemy_url,
            pool_pre_ping=True,
            connect_args=getattr(batch, "connect_args", None) or {},
        )
    dialect_name = getattr(getattr(engine, "dialect", None), "name", "databricks").lower()
    return adapter, batch, engine, dialect_name, tcfg


def _fetch_live_schema(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> tuple[list[str], dict[str, str], TableConfig, str | None]:
    tcfg = _load_or_shell_config(datasource, table_name, connection_id)
    try:
        adapter, batch, _engine, _dialect, tcfg = _open_sql_batch(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
        col_names, col_types = adapter.get_column_metadata(batch)
        norm_types = {str(c): _normalize_sql_type((col_types or {}).get(str(c).lower())) for c in col_names}
        return [str(c) for c in col_names], norm_types, tcfg, None
    except Exception as exc:
        logger.debug("Live schema lookup failed for %s/%s: %s", datasource, table_name, exc)
        return [], {}, tcfg, str(exc)


def _pick_timestamp_column(col_names: list[str], col_types: dict[str, str], configured_col: str | None) -> str | None:
    if configured_col:
        match = next((c for c in col_names if c.lower() == configured_col.strip().lower()), None)
        if match:
            return match
    lowered_cols = {c.lower(): c for c in col_names}
    for hint in _TIMESTAMP_COLUMN_HINTS:
        if hint in lowered_cols:
            return lowered_cols[hint]
    for col in col_names:
        dt = (col_types.get(col) or "").lower()
        if "timestamp" in dt or dt == "date" or "datetime" in dt:
            return col
    return None


def evaluate_table_freshness(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    max_age_hours: float | None = None,
    timestamp_column: str | None = None,
    save_sla: bool = False,
) -> dict[str, Any]:
    """
    Evaluate table data freshness using warehouse metadata (DESCRIBE DETAIL lastModified,
    timestamp column MAX, or latest DQ execution telemetry) against an SLA threshold.
    """
    from sqlalchemy import text as sa_text

    tcfg = _load_or_shell_config(datasource, table_name, connection_id)
    saved_sla = dict(tcfg.freshness_sla or {})
    effective_max_age = float(
        max_age_hours
        if max_age_hours is not None
        else saved_sla.get("max_age_hours") or _DEFAULT_FRESHNESS_HOURS
    )
    effective_max_age = max(0.1, min(effective_max_age, 24.0 * 365.0))
    requested_ts_col = timestamp_column or saved_sla.get("timestamp_column")

    last_updated_dt: datetime | None = None
    source_signal = "unavailable"
    ts_col_used: str | None = None
    row_count: int | None = None
    size_bytes: int | None = None
    num_files: int | None = None
    warehouse_note: str | None = None

    ds_lower = (datasource or "").strip().lower()

    try:
        adapter, batch, engine, dialect_name, tcfg = _open_sql_batch(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
        col_names, col_types = adapter.get_column_metadata(batch)
        norm_types = {str(c): _normalize_sql_type((col_types or {}).get(str(c).lower())) for c in col_names}
        ts_col_used = _pick_timestamp_column([str(c) for c in col_names], norm_types, requested_ts_col)

        with engine.connect() as conn:
            if ts_col_used:
                q_col = _quote_sql_ident(ts_col_used, dialect_name)
                row = conn.execute(
                    sa_text(f"SELECT MAX({q_col}) AS max_ts, COUNT(*) AS cnt FROM ({batch.query}) AS _fr_q")
                ).fetchone()
                if row is not None:
                    last_updated_dt = _parse_iso_dt(row[0])
                    if len(row) > 1 and row[1] is not None:
                        row_count = int(row[1])
                    if last_updated_dt is not None:
                        source_signal = f"column_max:{ts_col_used}"

            if ds_lower == "databricks":
                try:
                    q_tbl = _quote_sql_ident(table_name, dialect_name)
                    res = conn.execute(sa_text(f"DESCRIBE DETAIL {q_tbl}"))
                    keys = [str(k) for k in res.keys()]
                    drow = res.fetchone()
                    if drow is not None:
                        detail = dict(zip(keys, drow))
                        if last_updated_dt is None:
                            last_updated_dt = _parse_iso_dt(detail.get("lastModified"))
                            if last_updated_dt is not None:
                                source_signal = "delta_describe_detail"
                        if detail.get("sizeInBytes") is not None:
                            size_bytes = int(detail["sizeInBytes"])
                        if detail.get("numFiles") is not None:
                            num_files = int(detail["numFiles"])
                except Exception as desc_err:
                    warehouse_note = f"DESCRIBE DETAIL unavailable: {desc_err}"
    except Exception as exc:
        warehouse_note = str(exc)

    # Fallback to latest persisted DQ run timestamp if warehouse metadata lacked a timestamp
    if last_updated_dt is None:
        try:
            env = get_settings().environment.value
            runs = get_results_store().read_last_n_days(env, datasource, table_name, days=30)
            if runs:
                last_updated_dt = _parse_iso_dt(runs[0].get("execution_ts") or runs[0].get("ts"))
                if last_updated_dt is not None:
                    source_signal = "latest_dq_execution"
        except Exception:
            pass

    now = _utc_now()
    age_hours: float | None = None
    status = "UNKNOWN"
    message = "No table modification timestamp or datetime column detected."

    if last_updated_dt is not None:
        age_hours = max(0.0, (now - last_updated_dt.astimezone(timezone.utc)).total_seconds() / 3600.0)
        if age_hours > effective_max_age:
            status = "STALE"
            message = f"Data age {age_hours:.1f}h exceeds {effective_max_age:.1f}h SLA."
        elif age_hours >= effective_max_age * 0.8:
            status = "WARNING"
            message = f"Data age {age_hours:.1f}h is approaching {effective_max_age:.1f}h SLA."
        else:
            status = "FRESH"
            message = f"Data updated {age_hours:.1f}h ago (within {effective_max_age:.1f}h SLA)."

    if save_sla:
        sla_payload = {
            "max_age_hours": effective_max_age,
            "timestamp_column": ts_col_used or requested_ts_col,
            "updated_at": now.isoformat(),
        }
        updated_cfg = tcfg.model_copy(update={"freshness_sla": sla_payload})
        save_table_config(updated_cfg)
        _invalidate_table_config_cache(datasource, table_name)

    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "status": status,
        "max_age_hours": round(effective_max_age, 2),
        "age_hours": round(age_hours, 2) if age_hours is not None else None,
        "last_updated_at": last_updated_dt.astimezone(timezone.utc).isoformat() if last_updated_dt else None,
        "timestamp_column": ts_col_used or requested_ts_col,
        "signal_source": source_signal,
        "row_count": row_count,
        "size_bytes": size_bytes,
        "num_files": num_files,
        "sla_saved": bool(save_sla or bool(saved_sla)),
        "message": message,
        "note": warehouse_note,
    }


def _baseline_from_config_or_rules(
    tcfg: TableConfig,
    live_cols: list[str],
    live_types: dict[str, str],
) -> tuple[list[str], dict[str, str], str]:
    saved = tcfg.schema_baseline if isinstance(tcfg.schema_baseline, dict) else None
    if saved and isinstance(saved.get("columns"), list) and saved.get("columns"):
        cols = [str(c) for c in saved["columns"] if str(c).strip()]
        types_raw = saved.get("types") if isinstance(saved.get("types"), dict) else {}
        types = {str(k): _normalize_sql_type(v) for k, v in types_raw.items()}
        return cols, types, "saved_baseline"

    # Infer expected contract columns from configured schema or column-scoped rules
    contract_cols: list[str] = []
    seen_lower: set[str] = set()
    for rule in tcfg.rules:
        if not rule.enabled:
            continue
        if rule.expectation == "expect_table_schema_to_match":
            exp_cols = (rule.kwargs or {}).get("expected_columns") or []
            if isinstance(exp_cols, list):
                for c in exp_cols:
                    cs = str(c).strip()
                    if cs and cs.lower() not in seen_lower:
                        seen_lower.add(cs.lower())
                        contract_cols.append(cs)
        for col_cand in ([rule.column] if rule.column else []) + list(rule.columns or []):
            cs = str(col_cand).strip()
            if cs and cs.lower() not in seen_lower:
                seen_lower.add(cs.lower())
                contract_cols.append(cs)

    if contract_cols:
        # Include any non-rule columns only when schema rule was not explicitly defined
        has_schema_rule = any(r.enabled and r.expectation == "expect_table_schema_to_match" for r in tcfg.rules)
        if not has_schema_rule and live_cols:
            merged = list(contract_cols)
            for c in live_cols:
                if c.lower() not in seen_lower:
                    seen_lower.add(c.lower())
                    merged.append(c)
            return merged, {}, "rule_contract"
        return contract_cols, {}, "rule_contract"

    return list(live_cols), dict(live_types), "live_initial"


def save_schema_baseline(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Capture the current live warehouse schema and save it as the schema drift baseline."""
    live_cols, live_types, tcfg, err = _fetch_live_schema(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    if not live_cols:
        raise ValueError(err or f"Unable to discover live schema for {table_name}")

    now = _utc_now().isoformat()
    baseline = {
        "columns": live_cols,
        "types": live_types,
        "captured_at": now,
        "captured_by": actor or "system",
    }
    updated_cfg = tcfg.model_copy(update={"schema_baseline": baseline})
    save_table_config(updated_cfg)
    _invalidate_table_config_cache(datasource, table_name)
    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "baseline": baseline,
        "column_count": len(live_cols),
    }


def detect_table_schema_drift(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    live_columns: list[str] | None = None,
    live_types_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Compare live warehouse schema against saved baseline (or active rule contract)
    and surface added columns, removed columns, type changes, and impacted rules.
    """
    if live_columns is not None:
        tcfg = _load_or_shell_config(datasource, table_name, connection_id)
        live_cols = [str(c) for c in live_columns if str(c).strip()]
        live_types = {k: _normalize_sql_type(v) for k, v in (live_types_override or {}).items()}
        schema_err = None
    else:
        live_cols, live_types, tcfg, schema_err = _fetch_live_schema(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )

    base_cols, base_types, baseline_source = _baseline_from_config_or_rules(tcfg, live_cols, live_types)

    if not live_cols:
        return {
            "table_name": table_name,
            "datasource": datasource,
            "connection_id": connection_id,
            "has_drift": False,
            "severity": "NONE",
            "baseline_source": baseline_source,
            "baseline_captured_at": (tcfg.schema_baseline or {}).get("captured_at") if isinstance(tcfg.schema_baseline, dict) else None,
            "live_column_count": 0,
            "baseline_column_count": len(base_cols),
            "added_columns": [],
            "removed_columns": [],
            "type_changes": [],
            "impacted_rules": [],
            "live_columns": [],
            "live_types": {},
            "note": schema_err or "Live schema unavailable.",
        }

    live_lower = {c.lower(): c for c in live_cols}
    base_lower = {c.lower(): c for c in base_cols}

    added = [c for c in live_cols if c.lower() not in base_lower]
    removed = [c for c in base_cols if c.lower() not in live_lower]

    base_types_lower = {k.lower(): _normalize_sql_type(v) for k, v in base_types.items()}
    live_types_lower = {k.lower(): _normalize_sql_type(v) for k, v in live_types.items()}
    type_changes: list[dict[str, str]] = []
    for cl, orig_live in live_lower.items():
        if cl in base_types_lower and cl in live_types_lower:
            bt = base_types_lower[cl]
            lt = live_types_lower[cl]
            if bt and lt and bt != lt:
                type_changes.append({"column": orig_live, "baseline_type": bt, "current_type": lt})

    removed_set = {c.lower() for c in removed}
    impacted_rules: list[dict[str, Any]] = []
    for rule in tcfg.rules:
        refs = ([rule.column] if rule.column else []) + list(rule.columns or [])
        missing_refs = [r for r in refs if r and r.lower() in removed_set]
        if missing_refs:
            impacted_rules.append(
                {
                    "rule_id": rule.rule_id,
                    "rule_name": rule.rule_name or rule.expectation,
                    "expectation": rule.expectation,
                    "enabled": rule.enabled,
                    "missing_columns": missing_refs,
                }
            )

    has_drift = bool(added or removed or type_changes)
    if impacted_rules or (removed and baseline_source in ("saved_baseline", "rule_contract")):
        severity = "CRITICAL"
    elif type_changes or removed:
        severity = "HIGH"
    elif added:
        severity = "MEDIUM"
    else:
        severity = "NONE"

    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "has_drift": has_drift,
        "severity": severity,
        "baseline_source": baseline_source,
        "baseline_captured_at": (tcfg.schema_baseline or {}).get("captured_at") if isinstance(tcfg.schema_baseline, dict) else None,
        "live_column_count": len(live_cols),
        "baseline_column_count": len(base_cols),
        "added_columns": added,
        "removed_columns": removed,
        "type_changes": type_changes,
        "impacted_rules": impacted_rules,
        "live_columns": live_cols,
        "live_types": live_types,
        "note": None,
    }


def analyze_table_trends_and_anomalies(
    *,
    datasource: str,
    table_name: str,
    days: int = 30,
) -> dict[str, Any]:
    """
    Analyze historical DQ score velocity, volatility, and run-metric anomalies.
    """
    env = get_settings().environment.value

    try:
        from app.services.anomaly_detector import recompute_anomalies_for_table

        recompute_anomalies_for_table(datasource, table_name, days=min(max(days, 3), 14))
    except Exception as exc:
        logger.debug("Anomaly recompute skipped for %s: %s", table_name, exc)

    runs: list[dict[str, Any]] = []
    try:
        runs = get_results_store().read_last_n_days(env, datasource, table_name, days=days) or []
    except Exception as exc:
        logger.debug("Run history read failed for %s: %s", table_name, exc)

    anomalies: list[dict[str, Any]] = []
    try:
        anomalies = get_anomaly_store().list_anomalies(env, datasource=datasource, table_name=table_name, limit=25) or []
    except Exception as exc:
        logger.debug("Anomaly list failed for %s: %s", table_name, exc)

    scores: list[float] = []
    recent_failures = 0
    for idx, r in enumerate(runs):
        try:
            s = float(r.get("dq_score") if r.get("dq_score") is not None else 0.0)
            scores.append(s)
            if idx == 0:
                recent_failures = int(r.get("failed_rules") or r.get("rule_fail_count") or 0)
        except Exception:
            continue

    latest_score = round(scores[0], 2) if scores else None
    previous_score = round(scores[1], 2) if len(scores) >= 2 else None
    delta_recent = round(scores[0] - scores[1], 2) if len(scores) >= 2 else None
    moving_avg_7d = round(sum(scores[:7]) / len(scores[:7]), 2) if scores else None

    volatility_stdev = 0.0
    if len(scores) >= 2:
        mean_val = sum(scores) / len(scores)
        var = sum((x - mean_val) ** 2 for x in scores) / (len(scores) - 1)
        volatility_stdev = round(math.sqrt(var), 2)

    direction = "INSUFFICIENT_DATA"
    if len(scores) >= 2:
        if delta_recent is not None and delta_recent <= -5.0:
            direction = "DEGRADING"
        elif delta_recent is not None and delta_recent >= 5.0:
            direction = "IMPROVING"
        elif len(scores) >= 4:
            recent_avg = sum(scores[:2]) / 2.0
            older_avg = sum(scores[2:5]) / len(scores[2:5])
            if recent_avg - older_avg <= -3.0:
                direction = "DEGRADING"
            elif recent_avg - older_avg >= 3.0:
                direction = "IMPROVING"
            else:
                direction = "STABLE"
        else:
            direction = "STABLE"

    open_anomalies = [a for a in anomalies if str(a.get("status") or "open").lower() == "open"]

    return {
        "run_count": len(scores),
        "direction": direction,
        "latest_score": latest_score,
        "previous_score": previous_score,
        "delta_recent": delta_recent,
        "moving_avg_7d": moving_avg_7d,
        "volatility_stdev": volatility_stdev,
        "latest_failed_rules": recent_failures,
        "open_anomalies_count": len(open_anomalies),
        "anomalies": anomalies[:10],
    }


def summarize_lineage_dependencies(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    """
    Summarize upstream sources, downstream impact tables, and pipeline job context
    with resilient fallback when Unity Catalog lineage is empty or unavailable.
    """
    upstream: list[str] = []
    downstream: list[str] = []
    pipeline: dict[str, Any] | None = None
    status = "ok"
    note: str | None = None

    try:
        from app.services.dashboard_lineage_service import DashboardLineageService

        cached = DashboardLineageService().get_lineage_for_table(table_name)
        if isinstance(cached, dict):
            upstream = [str(x) for x in (cached.get("upstream") or []) if x]
            downstream = [str(x) for x in (cached.get("downstream") or []) if x]
            pipeline = cached.get("pipeline") if isinstance(cached.get("pipeline"), dict) else None
    except Exception:
        pass

    ds_lower = (datasource or "").strip().lower()
    if ds_lower == "databricks" and connection_id and (not upstream and not downstream):
        try:
            from app.services.lineage_service import LineageService
            from databricks import sql as dbx_sql  # type: ignore

            svc = LineageService(datasource, connection_id)
            creds = svc._get_credentials()
            host = str(creds["host"]).replace("https://", "").strip("/")
            with dbx_sql.connect(
                server_hostname=host,
                http_path=creds["http_path"],
                access_token=creds["token"],
            ) as conn:
                with conn.cursor() as cur:
                    upstream = svc.get_upstream_table_ids(cur, table_name)
                    downstream = svc.get_downstream_table_ids(cur, table_name)
            pipeline = pipeline or svc.get_upstream_pipeline(table_name)
        except Exception as exc:
            status = "unavailable"
            note = str(exc)

    upstream = sorted(set(upstream))
    downstream = sorted(set(downstream))
    blast_radius = len(downstream)
    impact_level = "HIGH" if blast_radius >= 3 else ("MEDIUM" if blast_radius >= 1 else "LOW")

    return {
        "status": status,
        "upstream_tables": upstream,
        "downstream_tables": downstream,
        "upstream_count": len(upstream),
        "downstream_count": len(downstream),
        "blast_radius": blast_radius,
        "impact_level": impact_level,
        "upstream_pipeline": pipeline,
        "note": note,
    }


def build_advanced_recommendations(
    *,
    datasource: str,
    table_name: str,
    tcfg: TableConfig,
    freshness: dict[str, Any],
    schema_drift: dict[str, Any],
    trends: dict[str, Any],
    lineage: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Generate prioritized emerging-risk recommendations and validated candidate rules
    that do not duplicate existing configured rules.
    """
    recommendations: list[dict[str, Any]] = []
    candidate_rules: list[dict[str, Any]] = []

    existing_keys: set[tuple[str, str]] = set()
    for r in tcfg.rules:
        col_sig = r.column or ",".join(sorted(r.columns or []))
        existing_keys.add((r.expectation, col_sig.lower()))

    def _add_candidate(rule_dict: dict[str, Any]) -> None:
        exp = str(rule_dict.get("expectation_type") or rule_dict.get("expectation") or "")
        params = rule_dict.get("parameters") or {}
        col_sig = str(params.get("column") or ",".join(sorted(params.get("columns") or [])))
        if (exp, col_sig.lower()) not in existing_keys:
            existing_keys.add((exp, col_sig.lower()))
            candidate_rules.append(rule_dict)

    # 1. Freshness recommendation
    f_status = freshness.get("status")
    ts_col = freshness.get("timestamp_column")
    if f_status == "STALE":
        recommendations.append(
            {
                "id": "rec-freshness-stale",
                "category": "freshness",
                "priority": "HIGH",
                "title": "Stale table data exceeds SLA",
                "detail": freshness.get("message") or "Table refresh is overdue.",
                "action": "Inspect upstream ingestion pipeline and enforce an automated freshness gate.",
            }
        )
    if ts_col and ("expect_data_freshness", ts_col.lower()) not in existing_keys:
        max_mins = max(15, int(round(float(freshness.get("max_age_hours") or 24.0) * 60)))
        _add_candidate(
            {
                "rule_id": f"adv-{uuid4().hex[:8]}",
                "rule_name": f"{ts_col} Freshness SLA ({max_mins}m)",
                "expectation_type": "expect_data_freshness",
                "expectation": "expect_data_freshness",
                "parameters": {"column": ts_col, "max_age_minutes": max_mins, "mode": "full_table"},
                "kwargs": {"column": ts_col, "max_age_minutes": max_mins, "mode": "full_table"},
                "severity": "HIGH",
                "metric_group": "validity_pattern",
                "reason": f"Auto-recommended freshness SLA guard using '{ts_col}'.",
                "rule_source": "ai",
                "status": "NEW",
            }
        )
        recommendations.append(
            {
                "id": "rec-freshness-rule",
                "category": "freshness",
                "priority": "MEDIUM",
                "title": f"Add freshness SLA check on '{ts_col}'",
                "detail": f"Detected timestamp column '{ts_col}' without an active expect_data_freshness rule.",
                "action": "Apply recommended freshness rule below.",
            }
        )

    # 2. Schema drift recommendations
    impacted = schema_drift.get("impacted_rules") or []
    removed_cols = schema_drift.get("removed_columns") or []
    added_cols = schema_drift.get("added_columns") or []
    if impacted:
        recommendations.append(
            {
                "id": "rec-drift-impacted",
                "category": "schema_drift",
                "priority": "CRITICAL",
                "title": f"{len(impacted)} rule(s) reference missing columns",
                "detail": f"Removed column(s) {', '.join(removed_cols)} will break active expectations.",
                "action": "Update or retire broken rules and refresh schema baseline.",
            }
        )
    elif schema_drift.get("has_drift"):
        recommendations.append(
            {
                "id": "rec-drift-changed",
                "category": "schema_drift",
                "priority": "HIGH" if schema_drift.get("type_changes") else "MEDIUM",
                "title": "Schema drift detected vs baseline",
                "detail": (
                    f"+{len(added_cols)} added, -{len(removed_cols)} removed, "
                    f"{len(schema_drift.get('type_changes') or [])} type change(s)."
                ),
                "action": "Review added/modified columns and lock new baseline when verified.",
            }
        )

    live_cols = list(schema_drift.get("live_columns") or [])
    if live_cols and ("expect_table_schema_to_match", "") not in existing_keys:
        _add_candidate(
            {
                "rule_id": f"adv-{uuid4().hex[:8]}",
                "rule_name": "Schema Contract Guard",
                "expectation_type": "expect_table_schema_to_match",
                "expectation": "expect_table_schema_to_match",
                "parameters": {"expected_columns": live_cols},
                "kwargs": {"expected_columns": live_cols},
                "severity": "HIGH",
                "metric_group": "schema",
                "reason": "Protects downstream consumers against unexpected column removals or renames.",
                "rule_source": "ai",
                "status": "NEW",
            }
        )

    # 3. Trend & Anomaly recommendations
    if trends.get("direction") == "DEGRADING":
        recommendations.append(
            {
                "id": "rec-trend-degrading",
                "category": "trend",
                "priority": "HIGH",
                "title": "Degrading quality score trajectory",
                "detail": f"Latest delta {trends.get('delta_recent')}% (7d avg {trends.get('moving_avg_7d')}%).",
                "action": "Inspect failed rule samples and run row-level anomaly detection.",
            }
        )
    if (trends.get("open_anomalies_count") or 0) > 0:
        recommendations.append(
            {
                "id": "rec-anomalies-open",
                "category": "anomaly",
                "priority": "HIGH",
                "title": f"{trends['open_anomalies_count']} statistical run anomaly(s) detected",
                "detail": "Recent run metrics deviated >3 sigma or dropped beyond threshold vs rolling baseline.",
                "action": "Review metric anomalies and upstream load volume changes.",
            }
        )

    # 4. Lineage blast-radius insight
    if (lineage.get("downstream_count") or 0) > 0:
        recommendations.append(
            {
                "id": "rec-lineage-blast",
                "category": "lineage",
                "priority": "HIGH" if lineage.get("downstream_count", 0) >= 3 else "MEDIUM",
                "title": f"High downstream dependency surface ({lineage['downstream_count']} asset(s))",
                "detail": f"Downstream consumers: {', '.join((lineage.get('downstream_tables') or [])[:5])}",
                "action": "Enable blocking alert gates or quarantine exports before propagating bad data.",
            }
        )

    # 5. Live column heuristic recommendations if table has few rules
    live_types = schema_drift.get("live_types") or {}
    for col in live_cols:
        cl = col.lower()
        dt = (live_types.get(col) or "").lower()
        if cl.endswith("_id") or cl == "id":
            _add_candidate(
                {
                    "rule_id": f"adv-{uuid4().hex[:8]}",
                    "rule_name": f"{col} Non-Null Key",
                    "expectation_type": "expect_column_values_to_not_be_null",
                    "expectation": "expect_column_values_to_not_be_null",
                    "column": col,
                    "parameters": {"columns": [col]},
                    "kwargs": {"columns": [col]},
                    "severity": "CRITICAL",
                    "metric_group": "completeness",
                    "reason": "Identifier columns should never contain NULL values.",
                    "rule_source": "ai",
                    "status": "NEW",
                }
            )
        elif any(t in dt for t in _NUMERIC_TYPE_HINTS) and any(
            k in cl for k in ("fee", "amount", "price", "cost", "total", "qty", "quantity", "count", "balance")
        ):
            _add_candidate(
                {
                    "rule_id": f"adv-{uuid4().hex[:8]}",
                    "rule_name": f"{col} Non-Negative Guard",
                    "expectation_type": "expect_column_values_to_be_between",
                    "expectation": "expect_column_values_to_be_between",
                    "column": col,
                    "parameters": {"column": col, "min_value": 0, "max_value": 1_000_000_000},
                    "kwargs": {"column": col, "min_value": 0, "max_value": 1_000_000_000},
                    "severity": "HIGH",
                    "metric_group": "numeric_distribution",
                    "reason": f"Monetary/quantity field '{col}' should not be negative.",
                    "rule_source": "ai",
                    "status": "NEW",
                }
            )

    if live_cols:
        schema_map = {normalize_column(c): {} for c in live_cols}
        validated_rules, _ = GERuleValidator(actual_schema=schema_map, existing_rules=[]).validate(candidate_rules)
    else:
        validated_rules = candidate_rules

    return recommendations, validated_rules[:10]


def get_table_advanced_insights(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    max_age_hours: float | None = None,
    timestamp_column: str | None = None,
) -> dict[str, Any]:
    """Unified Phase 8 table intelligence summary (freshness, drift, trends, lineage, recommendations)."""
    tcfg = _load_or_shell_config(datasource, table_name, connection_id)
    freshness = evaluate_table_freshness(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        max_age_hours=max_age_hours,
        timestamp_column=timestamp_column,
        save_sla=False,
    )
    schema_drift = detect_table_schema_drift(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    trends = analyze_table_trends_and_anomalies(
        datasource=datasource,
        table_name=table_name,
    )
    lineage = summarize_lineage_dependencies(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    recommendations, recommended_rules = build_advanced_recommendations(
        datasource=datasource,
        table_name=table_name,
        tcfg=tcfg,
        freshness=freshness,
        schema_drift=schema_drift,
        trends=trends,
        lineage=lineage,
    )

    risk_reasons: list[str] = []
    risk_score = 0
    if freshness.get("status") == "STALE":
        risk_score += 3
        risk_reasons.append(freshness.get("message") or "Table freshness SLA breached.")
    elif freshness.get("status") == "WARNING":
        risk_score += 1
        risk_reasons.append(freshness.get("message") or "Table approaching freshness SLA.")

    drift_sev = schema_drift.get("severity")
    if drift_sev == "CRITICAL":
        risk_score += 4
        risk_reasons.append("Critical schema drift impacts active rules.")
    elif drift_sev == "HIGH":
        risk_score += 3
        risk_reasons.append("Breaking schema drift detected.")
    elif drift_sev == "MEDIUM":
        risk_score += 1
        risk_reasons.append("Additive schema changes detected.")

    if trends.get("direction") == "DEGRADING":
        risk_score += 2
        risk_reasons.append("Quality score trend is degrading.")
    if (trends.get("open_anomalies_count") or 0) > 0:
        risk_score += 2
        risk_reasons.append(f"{trends['open_anomalies_count']} open statistical anomaly(s).")

    if risk_score >= 4:
        risk_level = "CRITICAL"
    elif risk_score >= 3:
        risk_level = "HIGH"
    elif risk_score >= 1:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "evaluated_at": _utc_now().isoformat(),
        "risk_level": risk_level,
        "risk_reasons": risk_reasons,
        "freshness": freshness,
        "schema_drift": schema_drift,
        "trends": trends,
        "lineage": lineage,
        "recommendations": recommendations,
        "recommended_rules": recommended_rules,
    }
