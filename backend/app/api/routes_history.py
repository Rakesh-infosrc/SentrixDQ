from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Depends, Query
from app.domain.history_models import HistoryStatus

from app.services.platform.store_factory import get_config_store
from app.services.history_store import fetch_table_history, fetch_run_details
from app.core.dependencies import get_current_user
from app.core.config import get_settings
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/history", tags=["history"])


def _use_firestore_history() -> bool:
    return False


def _use_databricks_history() -> bool:
    return (get_settings().platform or "").lower() == "databricks"

def _fetch_table_history_sqlite(
    datasource: str, table_name: str, connection_id: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    from app.services.results.rule_results_store import fetch_table_results_history
    runs = []
    # Fetch last 30 days of history
    table_legacy_history = fetch_table_results_history(datasource, table_name, days=30, connection_id=connection_id)
    for last in table_legacy_history:
        runs.append({
            "run_id": str(last.execution_id),
            "rule_id": last.rule_id,
            "table_name": last.table_name,
            "connection_id": last.connection_id,
            "status": "success" if str(last.status).upper() == "PASS" else "failed",
            "start_time": last.execution_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration_seconds": (last.execution_duration_ms or 0) / 1000.0,
            "launch_type": "manual",
            "run_as": "system"
        })
    return runs

@router.get("/table/{table_name}")
def get_table_history(
    table_name: str, 
    datasource: str | None = None, 
    connection_id: str | None = Query(None),
    limit: int = 100,
    current_user: User = Depends(get_current_user)
):
    """Fetch recent runs for a table. Works for Databricks, Snowflake, and BigQuery by merging history layers."""
    RbacScopeService.require_table_access(
        current_user,
        datasource or "databricks",
        table_name,
        connection_id,
    )
    try:
        history: list[dict[str, Any]] = []
        if _use_firestore_history():
            history = fetch_table_history(table_name, connection_id=connection_id, limit=limit)
        elif _use_databricks_history():
            history = fetch_table_history(
                table_name,
                connection_id=connection_id,
                limit=limit,
                datasource=datasource or "databricks",
            )
            return history

        legacy_runs: list[dict[str, Any]] = []
        if datasource and not _use_databricks_history():
            legacy_runs = _fetch_table_history_sqlite(datasource, table_name, connection_id=connection_id, limit=limit)

        if not history:
            return legacy_runs
            
        # If we have both, merge them and remove duplicates (by run_id)
        seen_ids = set()
        combined = []
        for h in history:
            rid = h.get("run_id")
            if rid not in seen_ids:
                combined.append(h)
                seen_ids.add(rid)
        
        for lr in legacy_runs:
            rid = lr.get("run_id")
            if rid not in seen_ids:
                combined.append(lr)
                seen_ids.add(rid)
                
        # Final sort by start_time descending
        def get_time(x):
            st = x.get("start_time")
            if isinstance(st, datetime): return st
            try: return datetime.fromisoformat(str(st).replace("Z", "+00:00"))
            except: return datetime.min.replace(tzinfo=timezone.utc)

        combined.sort(key=get_time, reverse=True)
        return combined[:limit]

    except Exception as e:
        logger.error(f"Failed to fetch table history for {table_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/run/{run_id}")
def get_run_details(
    run_id: str, 
    rule_id: str | None = None, 
    datasource: str | None = None,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
):
    """Fetch detailed execution metadata. Falls back to legacy store if rule_id/datasource provided."""
    try:
        details = None
        if _use_firestore_history():
            details = fetch_run_details(run_id)
        elif _use_databricks_history():
            details = fetch_run_details(
                run_id,
                connection_id=connection_id,
                datasource=datasource or "databricks",
                rule_id=rule_id,
            )
        if details:
            if not RbacScopeService.is_super_admin(current_user):
                RbacScopeService.require_table_access(
                    current_user,
                    str(details.get("warehouse_type") or details.get("datasource") or datasource or "databricks"),
                    str(details.get("table_name") or ""),
                    details.get("connection_id") or connection_id,
                )
            return details
            
        # 2. Fallback to legacy store if we have rule_id and datasource
        if rule_id and datasource:
            from app.services.results.rule_results_store import fetch_failed_samples
            # fetch_failed_samples returns (samples, result_record)
            _, rec = fetch_failed_samples(run_id, rule_id)
            if rec:
                return {
                    "run_id": str(rec.execution_id),
                    "rule_id": rec.rule_id,
                    "table_name": rec.table_name,
                    "status": "success" if str(rec.status).upper() == "PASS" else "failed",
                    "start_time": rec.execution_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "end_time": (rec.execution_ts + timedelta(milliseconds=rec.execution_duration_ms or 0)).strftime("%Y-%m-%dT%H:%M:%SZ") if rec.execution_ts else None,
                    "duration_seconds": (rec.execution_duration_ms or 0) / 1000.0,
                    "rows_checked": rec.total_count,
                    "rows_failed": rec.unexpected_count,
                    "expectation_type": rec.expectation,
                    "threshold_value": str(rec.expected_value) if rec.expected_value else None,
                    "warehouse_type": rec.datasource,
                    "run_as": "system",
                    "launch_type": "manual"
                }

        raise HTTPException(status_code=404, detail=f"Run details for {run_id} not found.")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in get_run_details for {run_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
