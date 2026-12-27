"""
Scoring API: latest table score, score history, per-rule scores.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import get_settings
from app.domain.models import DatasourceType
from app.services.config_store import load_table_config
from app.services.platform.store_factory import get_results_store
from app.services.results_store import get_table_history, get_score_history as fetch_score_history
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService


router = APIRouter(prefix="/tables", tags=["scoring"])


def _parse_ts(ts_raw: Any) -> datetime | None:
    if ts_raw is None:
        return None
    if isinstance(ts_raw, datetime):
        return ts_raw.replace(tzinfo=timezone.utc) if ts_raw.tzinfo is None else ts_raw
    try:
        ts = datetime.fromisoformat(str(ts_raw))
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts
    except Exception:
        return None


@router.get("/{datasource}/{table_name}/score/latest")
def get_latest_score(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, ds, connection_id, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is not allowed.")
    """
    Returns latest table score and denominators for the table.
    """
    settings = get_settings()
    env = settings.environment.value
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)

    latest: dict[str, Any] | None = None
    if settings.enable_s3_history:
        try:
            history = get_results_store().read_last_n_days(env, ds, table_name, days=3, connection_id=connection_id)
            if history:
                latest = history[0]
        except Exception:
            # Fall back to SQLite if S3 fails (e.g. not configured)
            pass

    if latest is None:
        if (settings.platform or "").lower() == "databricks":
            score_rows = fetch_score_history(ds, table_name, days=30, connection_id=connection_id)
            if score_rows:
                latest = dict(score_rows[0])
        if latest is None:
            table_history = get_table_history(ds, table_name, days=30, connection_id=connection_id)
            if table_history:
                row = table_history[0]
                latest = {
                    "execution_id": row.get("execution_id"),
                    "execution_ts": row.get("ts"),
                    "dq_score": row.get("dq_score"),
                    "table_score": (row.get("metadata") or {}).get("table_score"),
                    "metric_scores": (row.get("metadata") or {}).get("metric_scores"),
                    "severity_scores": (row.get("metadata") or {}).get("severity_scores"),
                    "score_denominators": (row.get("metadata") or {}).get("score_denominators"),
                }

    if not latest:
        raise HTTPException(status_code=404, detail="No execution found for this table.")

    if (
        not latest.get("metric_scores")
        and not latest.get("severity_scores")
        and not latest.get("score_denominators")
        and latest.get("execution_id")
    ):
        try:
            from app.services.results_store import get_run

            run_row, rule_rows = get_run(str(latest["execution_id"]))
            if run_row and isinstance(run_row.get("metadata"), dict):
                meta = run_row["metadata"]
                latest["table_score"] = latest.get("table_score") or meta.get("table_score")
                latest["metric_scores"] = meta.get("metric_scores") or {}
                latest["severity_scores"] = meta.get("severity_scores") or {}
                latest["score_denominators"] = meta.get("score_denominators") or {}
            if not latest.get("score_denominators") and rule_rows:
                latest["score_denominators"] = {"total_active_rules": len(rule_rows)}
        except Exception:
            pass

    execution_ts = _parse_ts(latest.get("execution_ts"))
    denom = latest.get("score_denominators") or {}
    return {
        "table_score": latest.get("table_score") if latest.get("table_score") is not None else latest.get("dq_score"),
        "metric_scores": latest.get("metric_scores") or {},
        "severity_scores": latest.get("severity_scores") or {},
        "total_active_rules": denom.get("total_active_rules"),
        "total_weight": denom.get("total_weight"),
        "last_execution_ts": execution_ts.isoformat() if execution_ts else None,
    }


@router.get("/{datasource}/{table_name}/score/history")
def get_score_history(
    datasource: DatasourceType,
    table_name: str,
    days: int = Query(7, ge=1, le=90),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, ds, connection_id, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is not allowed.")
    """
    Returns chart series: one point per day with table_score and severity breakdown.
    """
    settings = get_settings()
    env = settings.environment.value
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)

    raw: list[dict[str, Any]] = []
    if settings.enable_s3_history:
        try:
            raw = get_results_store().read_last_n_days(env, ds, table_name, days=days, connection_id=connection_id)
        except Exception:
            # Fall back to SQLite if S3 fails
            raw = get_table_history(ds, table_name, days=days, connection_id=connection_id)
            for r in raw:
                r["execution_ts"] = r.get("ts")
                meta = r.get("metadata") or {}
                r["table_score"] = meta.get("table_score")
                r["severity_scores"] = meta.get("severity_scores")
    else:
        raw = get_table_history(ds, table_name, days=days, connection_id=connection_id)
        for r in raw:
            r["execution_ts"] = r.get("ts")
            meta = r.get("metadata") or {}
            r["table_score"] = meta.get("table_score")
            r["severity_scores"] = meta.get("severity_scores")

    series = []
    for r in raw:
        ts = _parse_ts(r.get("execution_ts"))
        if not ts:
            continue
        series.append({
            "date": ts.isoformat(),
            "table_score": float(r.get("table_score") or r.get("dq_score") or 0.0),
            "high_score": float((r.get("severity_scores") or {}).get("HIGH", 0.0)),
            "med_score": float((r.get("severity_scores") or {}).get("MEDIUM", 0.0)),
            "low_score": float((r.get("severity_scores") or {}).get("LOW", 0.0)),
            "failed_high_count": 0,
            "failed_total_count": 0,
        })
    return {"series": series, "days": days}


@router.get("/{datasource}/{table_name}/dashboard-data")
def get_dashboard_data(
    datasource: DatasourceType,
    table_name: str,
    days: int = Query(7, ge=1, le=90),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ds_val = datasource.value if hasattr(datasource, "value") else str(datasource)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, ds_val, connection_id, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is not allowed.")
    """
    Combined endpoint that returns latest score, score history, and rules scores in one call.
    This reduces network round trips and improves Dashboard loading performance.
    """
    settings = get_settings()
    env = settings.environment.value
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)

    # Get latest run (shared by score/latest and rules/scores/latest)
    latest_run: dict[str, Any] | None = None
    if settings.enable_s3_history:
        try:
            history = get_results_store().read_last_n_days(env, ds, table_name, days=max(days, 3), connection_id=connection_id)
            if history:
                latest_run = history[0]
        except Exception:
            pass
    
    if latest_run is None:
        sqlite_history = get_table_history(ds, table_name, days=max(days, 3), connection_id=connection_id)
        if sqlite_history:
            row = sqlite_history[0]
            latest_run = {
                "execution_id": row.get("execution_id"),
                "execution_ts": row.get("ts"),
                "dq_score": row.get("dq_score"),
                "table_score": (row.get("metadata") or {}).get("table_score"),
                "metric_scores": (row.get("metadata") or {}).get("metric_scores"),
                "severity_scores": (row.get("metadata") or {}).get("severity_scores"),
                "score_denominators": (row.get("metadata") or {}).get("score_denominators"),
            }

    # Build latest score response
    latest_score: dict[str, Any] | None = None
    if latest_run:
        execution_ts = _parse_ts(latest_run.get("execution_ts"))
        denom = latest_run.get("score_denominators") or {}
        latest_score = {
            "table_score": latest_run.get("table_score") if latest_run.get("table_score") is not None else latest_run.get("dq_score"),
            "metric_scores": latest_run.get("metric_scores") or {},
            "severity_scores": latest_run.get("severity_scores") or {},
            "total_active_rules": denom.get("total_active_rules"),
            "total_weight": denom.get("total_weight"),
            "last_execution_ts": execution_ts.isoformat() if execution_ts else None,
        }

    # Build history response (reuse logic from get_score_history)
    raw: list[dict[str, Any]] = []
    if settings.enable_s3_history:
        try:
            raw = get_results_store().read_last_n_days(env, ds, table_name, days=days, connection_id=connection_id)
        except Exception:
            raw = get_table_history(ds, table_name, days=days, connection_id=connection_id)
            for r in raw:
                r["execution_ts"] = r.get("ts")
                meta = r.get("metadata") or {}
                r["table_score"] = meta.get("table_score")
                r["severity_scores"] = meta.get("severity_scores")
    else:
        raw = get_table_history(ds, table_name, days=days, connection_id=connection_id)
        for r in raw:
            r["execution_ts"] = r.get("ts")
            meta = r.get("metadata") or {}
            r["table_score"] = meta.get("table_score")
            r["severity_scores"] = meta.get("severity_scores")

    history_series = []
    for r in raw:
        ts = _parse_ts(r.get("execution_ts"))
        if not ts:
            continue
        history_series.append({
            "date": ts.isoformat(),
            "table_score": float(r.get("table_score") or r.get("dq_score") or 0.0),
            "high_score": float((r.get("severity_scores") or {}).get("HIGH", 0.0)),
            "med_score": float((r.get("severity_scores") or {}).get("MEDIUM", 0.0)),
            "low_score": float((r.get("severity_scores") or {}).get("LOW", 0.0)),
            "failed_high_count": 0,
            "failed_total_count": 0,
        })

    # Build rules scores response
    rules_data: dict[str, Any] = {"rules": [], "execution_id": None, "last_execution_ts": None, "summary": ""}
    if latest_run:
        from app.utils.rule_translator import translate_rule_id, generate_table_summary
        execution_id = str(latest_run.get("execution_id", ""))
        execution_ts_raw = latest_run.get("execution_ts")
        execution_ts = _parse_ts(execution_ts_raw)
        if execution_ts:
            rule_rows: list[dict[str, Any]] = []
            if settings.enable_s3_history:
                try:
                    rule_rows = get_results_store().read_rule_results_for_execution(
                        env=env,
                        datasource=ds,
                        table_name=table_name,
                        execution_ts=execution_ts,
                        execution_id=execution_id,
                    )
                except Exception:
                    from app.services.results_store import get_run
                    _, rule_list = get_run(execution_id)
                    rule_rows = [{"rule_id": r.get("rule_id"), "status": r.get("status"), "details_json": json.dumps(r.get("details") or {}), "expectation": r.get("expectation")} for r in rule_list]
                    for r, orig in zip(rule_rows, rule_list):
                        details = orig.get("details") or {}
                        r["pass_ratio"] = details.get("pass_ratio")
                        r["rule_score"] = details.get("rule_score")
                        r["expected_value"] = details.get("expected_value")
                        r["actual_value"] = details.get("actual_value")
                        r["unexpected_count"] = orig.get("unexpected_count")
                        r["total_count"] = orig.get("total_count")
            else:
                from app.services.results_store import get_run
                _, rule_list = get_run(execution_id)
                rule_rows = [{"rule_id": r.get("rule_id"), "status": r.get("status"), "details_json": json.dumps(r.get("details") or {}), "expectation": r.get("expectation")} for r in rule_list]
                for r, orig in zip(rule_rows, rule_list):
                    details = orig.get("details") or { }
                    r["pass_ratio"] = details.get("pass_ratio")
                    r["rule_score"] = details.get("rule_score")
                    r["expected_value"] = details.get("expected_value")
                    r["actual_value"] = details.get("actual_value")
                    r["unexpected_count"] = orig.get("unexpected_count")
                    r["total_count"] = orig.get("total_count")

            # Enrich with config
            cfg = load_table_config(datasource, table_name, connection_id=connection_id)
            rules_by_id = {r.rule_id: r for r in (cfg.rules if cfg else [])} if cfg else {}

            out_rules: list[dict[str, Any]] = []
            for r in rule_rows:
                rule_id = r.get("rule_id", "")
                rc = rules_by_id.get(rule_id)
                details = r.get("details") or {}
                if isinstance(r.get("details_json"), str):
                    try:
                        details = json.loads(r["details_json"])
                    except Exception:
                        pass
                rule_score = r.get("rule_score")
                if rule_score is None and "rule_score" in details:
                    rule_score = details["rule_score"]
                
                # Use Translator for Logic Name
                logic_name = translate_rule_id(rule_id, r.get("expectation"))
                
                out_rules.append({
                    "rule_id": rule_id,
                    "logic_name": logic_name,
                    "rule_score": rule_score,
                    "status": r.get("status"),
                    "severity": getattr(rc.severity, "value", str(rc.severity)) if rc else None,
                    "metric_group": getattr(rc, "metric_group", "custom_sql") if rc else "custom_sql",
                    "last_execution_ts": execution_ts.isoformat(),
                    "expected_value": r.get("expected_value") or details.get("expected_value"),
                    "actual_value": r.get("actual_value") or details.get("actual_value"),
                    "explanation": r.get("explanation") or details.get("explanation"),
                    "pass_ratio": r.get("pass_ratio") or details.get("pass_ratio"),
                    "unexpected_count": r.get("unexpected_count"),
                    "total_count": r.get("total_count"),
                })
            
            # Generate Table Summary
            table_summary = generate_table_summary(rule_rows)
            rules_data = {
                "rules": out_rules, 
                "execution_id": execution_id, 
                "last_execution_ts": execution_ts.isoformat(),
                "summary": table_summary
            }

    return {
        "latest_score": latest_score,
        "history": {"series": history_series, "days": days},
        "rules": rules_data,
    }


@router.get("/{datasource}/{table_name}/rules/scores/latest")
def get_rules_scores_latest(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, ds, connection_id, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is not allowed.")
    """
    Returns per-rule scores from the latest execution: rule_id, rule_score, status, severity, metric_group, etc.
    """
    settings = get_settings()
    env = settings.environment.value
    ds = datasource.value if hasattr(datasource, "value") else str(datasource)

    # Get latest run
    latest_run: dict[str, Any] | None = None
    if settings.enable_s3_history:
        try:
            history = read_last_n_days(env, ds, table_name, days=3)
            if history:
                latest_run = history[0]
        except Exception:
            # Fall back to SQLite if S3 fails
            pass
    if latest_run is None:
        sqlite_history = get_table_history(ds, table_name, days=30, connection_id=connection_id)
        if sqlite_history:
            latest_run = {"execution_id": sqlite_history[0].get("execution_id"), "execution_ts": sqlite_history[0].get("ts")}

    if not latest_run:
        # Return empty rules so UI can show table with "no execution data" instead of 404
        return {"rules": [], "execution_id": None, "last_execution_ts": None}

    execution_id = str(latest_run.get("execution_id", ""))
    execution_ts_raw = latest_run.get("execution_ts")
    execution_ts = _parse_ts(execution_ts_raw)
    if not execution_ts:
        return {"rules": [], "execution_id": execution_id or None, "last_execution_ts": None}

    rule_rows: list[dict[str, Any]] = []
    if settings.enable_s3_history:
        try:
            rule_rows = get_results_store().read_rule_results_for_execution(
                env=env,
                datasource=ds,
                table_name=table_name,
                execution_ts=execution_ts,
                execution_id=execution_id,
            )
        except Exception:
            # Fall back to SQLite if S3 fails
            from app.services.results_store import get_run
            _, rule_list = get_run(execution_id)
            rule_rows = [{"rule_id": r.get("rule_id"), "status": r.get("status"), "details_json": json.dumps(r.get("details") or {})} for r in rule_list]
            for r, orig in zip(rule_rows, rule_list):
                details = orig.get("details") or {}
                r["pass_ratio"] = details.get("pass_ratio")
                r["rule_score"] = details.get("rule_score")
                r["expected_value"] = details.get("expected_value")
                r["actual_value"] = details.get("actual_value")
                r["unexpected_count"] = orig.get("unexpected_count")
                r["total_count"] = orig.get("total_count")
    else:
        from app.services.results_store import get_run
        _, rule_list = get_run(execution_id)
        rule_rows = [{"rule_id": r.get("rule_id"), "status": r.get("status"), "details_json": json.dumps(r.get("details") or {})} for r in rule_list]
        for r, orig in zip(rule_rows, rule_list):
            details = orig.get("details") or {}
            r["pass_ratio"] = details.get("pass_ratio")
            r["rule_score"] = details.get("rule_score")
            r["expected_value"] = details.get("expected_value")
            r["actual_value"] = details.get("actual_value")
            r["unexpected_count"] = orig.get("unexpected_count")
            r["total_count"] = orig.get("total_count")

    # Enrich with config (severity, metric_group)
    cfg = load_table_config(datasource, table_name, connection_id=connection_id)
    rules_by_id = {r.rule_id: r for r in (cfg.rules if cfg else [])} if cfg else {}

    last_ts_iso = execution_ts.isoformat()
    out_rules: list[dict[str, Any]] = []
    for r in rule_rows:
        rule_id = r.get("rule_id", "")
        rc = rules_by_id.get(rule_id)
        details = r.get("details") or {}
        if isinstance(r.get("details_json"), str):
            try:
                details = json.loads(r["details_json"])
            except Exception:
                pass
        rule_score = r.get("rule_score")
        if rule_score is None and "rule_score" in details:
            rule_score = details["rule_score"]
        out_rules.append({
            "rule_id": rule_id,
            "rule_score": rule_score,
            "status": r.get("status"),
            "severity": getattr(rc.severity, "value", str(rc.severity)) if rc else None,
            "metric_group": getattr(rc, "metric_group", "custom_sql") if rc else "custom_sql",
            "last_execution_ts": last_ts_iso,
            "expected_value": r.get("expected_value") or details.get("expected_value"),
            "actual_value": r.get("actual_value") or details.get("actual_value"),
            "explanation": r.get("explanation") or details.get("explanation"),
            "pass_ratio": r.get("pass_ratio") or details.get("pass_ratio"),
            "unexpected_count": r.get("unexpected_count"),
            "total_count": r.get("total_count"),
        })

    return {"rules": out_rules, "execution_id": execution_id, "last_execution_ts": last_ts_iso}
