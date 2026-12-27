from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks

from app.domain.schemas import ExecutionRequest, RuleResult, TableRunResult
from app.services.dq_runner import run_table_checks
from app.core.config import get_settings
from app.services.platform.store_factory import get_results_store
from app.services.results_store import (
    get_latest_failures,
    get_run,
    purge_older_than,
)
from app.core.dependencies import get_current_user, require_super_admin
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.services.execution.concurrency_control import ConcurrencyLimitExceeded, get_concurrency_controller


execute_router = APIRouter(prefix="/execute", tags=["execute"])
results_router = APIRouter(prefix="/results", tags=["results"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])

_EXECUTION_JOBS_LOCK = threading.Lock()
_EXECUTION_JOBS: dict[str, dict[str, Any]] = {}
_MAX_EXECUTION_JOBS = 500


def _record_execution_job(job_id: str, payload: dict[str, Any]) -> None:
    with _EXECUTION_JOBS_LOCK:
        _EXECUTION_JOBS[job_id] = dict(payload)
        while len(_EXECUTION_JOBS) > _MAX_EXECUTION_JOBS:
            oldest = next(iter(_EXECUTION_JOBS), None)
            if oldest is None:
                break
            _EXECUTION_JOBS.pop(oldest, None)


def _get_execution_job(job_id: str) -> dict[str, Any] | None:
    with _EXECUTION_JOBS_LOCK:
        doc = _EXECUTION_JOBS.get(job_id)
        return dict(doc) if doc else None


@admin_router.get("/api-calls")
def get_api_calls(limit: int = Query(100, ge=1, le=1000), _admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    """
    Get recent API call details.
    
    Returns the last N API calls with method, path, status, duration, etc.
    Only shows API call logs, not warning/info logs from other sources.
    """
    from app.middleware.api_logger import get_recent_api_calls
    
    calls = get_recent_api_calls(limit=limit)
    return {
        "total": len(calls),
        "limit": limit,
        "calls": calls,
    }


@execute_router.post("/table")
def execute_table(
    req: ExecutionRequest, 
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user)
) -> TableRunResult:
    # Scope check: prevent cross-tenant execution
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, req.datasource.value,
            getattr(req, "connection_id", None) or None, None, req.table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to table '{req.table_name}' is not allowed for your account.",
            )
    if not getattr(req, "run_as", None):
        req = req.model_copy(update={"run_as": current_user.username})

    try:
        with get_concurrency_controller().execution_slot(req.datasource.value, req.table_name):
            result = run_table_checks(req)
    except ConcurrencyLimitExceeded as e:
        raise HTTPException(
            status_code=429,
            detail=str(e),
            headers={"Retry-After": str(e.retry_after_seconds)},
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Execution failed: {e}")

    passed_cnt = sum(1 for r in result.rule_results if str(r.status) in ("PASS", "RuleStatus.PASS"))
    failed_cnt = sum(1 for r in result.rule_results if str(r.status) in ("FAIL", "RuleStatus.FAIL"))
    error_cnt = sum(1 for r in result.rule_results if str(r.status) in ("ERROR", "RuleStatus.ERROR"))
    skipped_cnt = sum(1 for r in result.rule_results if str(r.status) in ("SKIPPED", "RuleStatus.SKIPPED"))

    _record_execution_job(
        str(result.execution_id),
        {
            "job_id": str(result.execution_id),
            "execution_id": str(result.execution_id),
            "status": result.execution_lifecycle_state or "COMPLETED",
            "persist_status": result.persist_status,
            "datasource": req.datasource.value,
            "table_name": req.table_name,
            "connection_id": getattr(req, "connection_id", None),
            "run_as": current_user.username,
            "dq_score": result.table_score if result.table_score is not None else result.dq_score,
            "total_rules": len(result.rule_results),
            "passed_rules": passed_cnt,
            "failed_rules": failed_cnt,
            "error_rules": error_cnt,
            "skipped_rules": skipped_cnt,
            "execution_ts": result.execution_ts.isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    try:
        from app.services.audit_service import audit_service

        audit_service.log_activity(
            user=current_user,
            action="TABLE_EXECUTION",
            resource_type="DQ_TABLE_RUN",
            resource_id=str(result.execution_id),
            details={
                "table": req.table_name,
                "datasource": req.datasource.value,
                "connection_id": getattr(req, "connection_id", None),
                "dq_score": result.table_score if result.table_score is not None else result.dq_score,
                "passed": passed_cnt,
                "failed": failed_cnt,
                "error": error_cnt,
                "skipped": skipped_cnt,
            },
        )
    except Exception:
        pass

    settings = get_settings()
    if settings.dq_async_post_run:
        from app.services.post_run_queue import run_post_table_execution_tasks

        background_tasks.add_task(run_post_table_execution_tasks, req, result)
    else:
        from app.services.post_run_queue import run_post_table_execution_tasks_sync

        try:
            run_post_table_execution_tasks_sync(req, result)
        except Exception:
            logging.getLogger(__name__).warning(
                "Post-run tasks failed for table %s", req.table_name, exc_info=False
            )

    return result


def _run_async_table_job(job_id: str, req: ExecutionRequest, username: str) -> None:
    try:
        with get_concurrency_controller().execution_slot(req.datasource.value, req.table_name):
            result = run_table_checks(req)
        passed_cnt = sum(1 for r in result.rule_results if str(r.status) in ("PASS", "RuleStatus.PASS"))
        failed_cnt = sum(1 for r in result.rule_results if str(r.status) in ("FAIL", "RuleStatus.FAIL"))
        error_cnt = sum(1 for r in result.rule_results if str(r.status) in ("ERROR", "RuleStatus.ERROR"))
        skipped_cnt = sum(1 for r in result.rule_results if str(r.status) in ("SKIPPED", "RuleStatus.SKIPPED"))
        _record_execution_job(
            job_id,
            {
                "job_id": job_id,
                "execution_id": str(result.execution_id),
                "status": "COMPLETED",
                "persist_status": result.persist_status,
                "datasource": req.datasource.value,
                "table_name": req.table_name,
                "connection_id": getattr(req, "connection_id", None),
                "run_as": username,
                "dq_score": result.table_score if result.table_score is not None else result.dq_score,
                "total_rules": len(result.rule_results),
                "passed_rules": passed_cnt,
                "failed_rules": failed_cnt,
                "error_rules": error_cnt,
                "skipped_rules": skipped_cnt,
                "execution_ts": result.execution_ts.isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        from app.services.post_run_queue import run_post_table_execution_tasks_sync

        try:
            run_post_table_execution_tasks_sync(req, result)
        except Exception:
            pass
    except Exception as exc:
        _record_execution_job(
            job_id,
            {
                "job_id": job_id,
                "execution_id": None,
                "status": "FAILED",
                "error": str(exc),
                "datasource": req.datasource.value,
                "table_name": req.table_name,
                "connection_id": getattr(req, "connection_id", None),
                "run_as": username,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )


@execute_router.post("/table/async")
def execute_table_async(
    req: ExecutionRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Trigger non-blocking table DQ execution and return a pollable job_id."""
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user,
            req.datasource.value,
            getattr(req, "connection_id", None) or None,
            None,
            req.table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to table '{req.table_name}' is not allowed for your account.",
            )
    if not getattr(req, "run_as", None):
        req = req.model_copy(update={"run_as": current_user.username})
    job_id = str(uuid4())
    _record_execution_job(
        job_id,
        {
            "job_id": job_id,
            "execution_id": None,
            "status": "QUEUED",
            "datasource": req.datasource.value,
            "table_name": req.table_name,
            "connection_id": getattr(req, "connection_id", None),
            "run_as": current_user.username,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    get_concurrency_controller().submit_async_execution(_run_async_table_job, job_id, req, current_user.username)
    return _get_execution_job(job_id) or {"job_id": job_id, "status": "QUEUED"}


@execute_router.get("/jobs/{job_id}")
def get_execution_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Get execution job lifecycle status (in-memory tracker with persisted run fallback)."""
    job = _get_execution_job(job_id)
    if job:
        if not RbacScopeService.is_super_admin(current_user):
            if not RbacScopeService.table_allowed(
                current_user,
                str(job.get("datasource") or "databricks"),
                job.get("connection_id"),
                None,
                str(job.get("table_name") or ""),
            ):
                raise HTTPException(status_code=403, detail="Access denied to this execution job.")
        return job

    run_row, rule_rows = get_run(job_id)
    if not run_row:
        raise HTTPException(status_code=404, detail="Execution job not found.")
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user,
            str(run_row.get("datasource") or "databricks"),
            run_row.get("connection_id"),
            None,
            str(run_row.get("table_name") or ""),
        ):
            raise HTTPException(status_code=403, detail="Access denied to this execution job.")
    meta = run_row.get("metadata") or {}
    return {
        "job_id": str(run_row["execution_id"]),
        "execution_id": str(run_row["execution_id"]),
        "status": meta.get("execution_lifecycle_state") or "COMPLETED",
        "persist_status": meta.get("persist_status") or "completed",
        "datasource": run_row.get("datasource"),
        "table_name": run_row.get("table_name"),
        "connection_id": run_row.get("connection_id"),
        "dq_score": run_row.get("dq_score"),
        "total_rules": len(rule_rows),
        "execution_ts": run_row.get("ts").isoformat() if hasattr(run_row.get("ts"), "isoformat") else run_row.get("ts"),
    }


@results_router.get("/table")
def results_table(
    datasource: str = Query(...),
    table_name: str = Query(...),
    days: int = Query(7, ge=1, le=365),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, datasource, None, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is not allowed.")
    settings = get_settings()
    env = settings.environment.value
    if settings.enable_s3_history:
        runs = get_results_store().read_last_n_days(env, datasource, table_name, days=days)
    else:
        # Backward-compatible fallback
        from app.services.results_store import get_table_history

        runs = [
            {
                "execution_id": r.get("execution_id"),
                "execution_ts": (r.get("ts").isoformat() if hasattr(r.get("ts"), "isoformat") else r.get("ts")),
                "datasource": datasource,
                "table_name": table_name,
                "dq_score": r.get("dq_score"),
            }
            for r in get_table_history(datasource=datasource, table_name=table_name, days=days)
        ]

    # Backward-compatible shape: `ts` and `metadata` keys
    rows: list[dict[str, Any]] = []
    for r in runs:
        rows.append(
            {
                "execution_id": r.get("execution_id"),
                "ts": r.get("execution_ts") or r.get("ts"),
                "datasource": r.get("datasource") or datasource,
                "table_name": r.get("table_name") or table_name,
                "dq_score": r.get("dq_score"),
                "metadata": {},
            }
        )

    return {"datasource": datasource, "table_name": table_name, "days": days, "runs": rows}


@results_router.get("/run/{execution_id}")
def results_run(execution_id: str, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    run_row, rule_rows = get_run(execution_id)
    if not run_row:
        raise HTTPException(status_code=404, detail="Run not found.")
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user,
            str(run_row.get("datasource") or "databricks"),
            run_row.get("connection_id"),
            None,
            str(run_row.get("table_name") or ""),
        ):
            raise HTTPException(status_code=403, detail="Access denied to this execution run.")
    # Return a TableRunResult-compatible payload as `result`, plus datasource metadata.
    def _norm_status(s: str) -> str:
        if s and s.startswith("RuleStatus."):
            return s.split(".", 1)[1]
        return s or "ERROR"

    result = TableRunResult(
        execution_id=UUID(str(run_row["execution_id"])),
        execution_ts=run_row["ts"],
        datasource=run_row["datasource"],
        table_name=run_row["table_name"],
        dq_score=float(run_row.get("dq_score") or 0.0),
        rule_results=[
            RuleResult(
                rule_id=r["rule_id"],
                status=_norm_status(r["status"]),  # type: ignore[arg-type]
                expectation=r.get("expectation"),
                unexpected_count=r.get("unexpected_count"),
                total_count=r.get("total_count"),
                details=r.get("details") or {},
            )
            for r in rule_rows
        ],
    )
    return {
        "execution_id": run_row["execution_id"],
        "datasource": run_row["datasource"],
        "table_name": run_row["table_name"],
        "metadata": run_row.get("metadata") or {},
        "execution_performance": (run_row.get("metadata") or {}).get("execution_performance"),
        "result": result,
    }


@results_router.get("/latest_failures")
def results_latest_failures(
    limit: int = Query(50, ge=1, le=500),
    datasource: str | None = Query(default=None),
    table_name: str | None = Query(default=None),
    connection_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get recent rule failures.
    - If datasource+table_name provided: get latest run failures for that table.
    - Otherwise: get global recent failures across all tables.
    """
    from app.services.platform.store_factory import get_rule_results_store
    
    settings = get_settings()
    env = settings.environment.value

    # Case 1: Specific table failures
    if datasource and table_name:
        RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)
        if settings.enable_s3_history:
            runs = get_results_store().read_last_n_days(env, datasource, table_name, days=7)
            latest = runs[0] if runs else None
            if latest and isinstance(latest.get("execution_id"), str) and isinstance(latest.get("execution_ts"), str):
                try:
                    ts = datetime.fromisoformat(latest["execution_ts"])
                    rules = get_results_store().read_rule_results_for_execution(
                        env=env,
                        datasource=datasource,
                        table_name=table_name,
                        execution_ts=ts,
                        execution_id=latest["execution_id"],
                    )
                    items: list[dict[str, Any]] = []
                    for rr in rules:
                        if rr.get("status") in ("FAIL", "ERROR"):
                            items.append({
                                "execution_id": latest["execution_id"],
                                "ts": latest["execution_ts"],
                                "datasource": datasource,
                                "table_name": table_name,
                                "rule_id": rr.get("rule_id"),
                                "status": rr.get("status"),
                                "expectation": rr.get("expectation"),
                                "unexpected_count": rr.get("unexpected_count"),
                                "total_count": rr.get("total_count"),
                                "details": json.loads(rr.get("details_json", "{}")) if isinstance(rr.get("details_json"), str) else (rr.get("details_json") or {}),
                            })
                    return {"limit": limit, "items": items[: int(limit)]}
                except Exception:
                    pass

    # Case 2: Global recent failures (GCP / Firestore)
    if settings.platform == "gcp":
        try:
            store = get_rule_results_store()
            if store and hasattr(store, "fetch_recent_failures"):
                failures = store.fetch_recent_failures(limit=limit, connection_id=connection_id)
                items = []
                for f in failures:
                    items.append({
                        "execution_id": f.get("execution_id"),
                        "ts": f.get("execution_ts").isoformat() if hasattr(f.get("execution_ts"), "isoformat") else f.get("execution_ts"),
                        "datasource": f.get("datasource"),
                        "table_name": f.get("table_name"),
                        "connection_id": f.get("connection_id"),
                        "rule_id": f.get("rule_id"),
                        "status": f.get("status"),
                        "expectation": f.get("expectation"),
                        "unexpected_count": f.get("unexpected_count"),
                        "total_count": f.get("total_count"),
                        "explanation": f.get("explanation"),
                        "details": json.loads(f.get("details_json", "{}")) if isinstance(f.get("details_json"), str) else (f.get("details_json") or {}),
                    })
                return {"limit": limit, "items": items}
        except Exception as e:
            logging.getLogger(__name__).warning(f"Failed to fetch global failures from Firestore: {e}")

    # Case 3: Global recent failures from fallback history storage.
    try:
        from app.services.config_store import enrich_rule_severities
        items = get_latest_failures(limit=limit, connection_id=connection_id)
        if items:
            enriched = enrich_rule_severities(items)
            if not RbacScopeService.is_super_admin(current_user):
                enriched = [
                    it
                    for it in enriched
                    if RbacScopeService.table_allowed(
                        current_user,
                        str(it.get("datasource") or "databricks"),
                        it.get("connection_id"),
                        None,
                        str(it.get("table_name") or ""),
                    )
                ]
            return {"limit": limit, "items": enriched}
    except Exception:
        pass

    # Case 4: Fallback to rule_results.db (local dev only; not used on Databricks)
    if settings.platform != "databricks":
        try:
            from app.services.results.rule_results_store import _get_sqlite_engine
            from sqlalchemy import text  # type: ignore
            engine = _get_sqlite_engine()
            with engine.connect() as conn:
                rows = conn.execute(
                    text("""
                        SELECT execution_id, datasource, table_name, rule_id, expectation,
                               status, unexpected_count, total_count, execution_ts, details_json,
                               connection_id, explanation
                        FROM rule_execution_results
                        WHERE status IN ('FAIL', 'ERROR')
                        ORDER BY execution_ts DESC
                        LIMIT :lim
                    """),
                    {"lim": int(limit)},
                ).fetchall()
            items = []
            for r in rows:
                details = {}
                try:
                    import json as _json
                    details = _json.loads(r[9]) if r[9] else {}
                except Exception:
                    pass
                items.append({
                    "execution_id": str(r[0]),
                    "ts": str(r[8]),
                    "datasource": str(r[1]),
                    "table_name": str(r[2]),
                    "rule_id": str(r[3]),
                    "status": str(r[5]),
                    "expectation": str(r[4]) if r[4] else None,
                    "unexpected_count": r[6],
                    "total_count": r[7],
                    "details": details,
                    "connection_id": r[10] if len(r) > 10 else None,
                    "explanation": r[11] if len(r) > 11 else None,
                })
            return {"limit": limit, "items": items}
        except Exception as e:
            logging.getLogger(__name__).warning(f"rule_results.db fallback failed: {e}")

    return {"limit": limit, "items": []}


@admin_router.post("/purge")
def admin_purge(days: int = Query(7, ge=1, le=3650), _admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    deleted = purge_older_than(days=days)
    return {"status": "success", "deleted_runs": deleted, "days": days}


@admin_router.post("/rebuild-metrics")
def admin_rebuild_metrics(
    connection_id: str = Query(...), 
    _admin: User = Depends(require_super_admin)
) -> dict[str, Any]:
    """
    Manually trigger a full metrics reconciliation for a connection.
    Rebuilds Firestore table_summaries from BigQuery/SQL history.
    """
    from app.services.platform.summary_service import rebuild_table_summaries
    try:
        result = rebuild_table_summaries(connection_id)
        return {"status": "success", "result": result}
    except Exception as e:
        logging.getLogger(__name__).exception("Rebuild metrics failed")
        raise HTTPException(status_code=500, detail=str(e))


@admin_router.get("/diagnostics")
def admin_diagnostics(_admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    """
    Lightweight diagnostics to validate Databricks-backed platform access:
    - Config store read/write
    - Results store read/write
    - Secret store API reachability
    """

    settings = get_settings()
    platform = settings.platform
    env = settings.environment.value

    gcp_info: dict[str, Any] = {}
    if platform == "gcp":
        try:
            gcp_settings = settings.gcp
            gcp_info = {
                "PROJECT_ID": gcp_settings.gcp_project_id,
                "REGION": gcp_settings.gcp_region,
                "GCS_RESULTS_BUCKET": gcp_settings.gcs_results_bucket,
            }
        except Exception as e:
            gcp_info = {"error": str(e)}

    report: dict[str, Any] = {
        "environment": env,
        "flags": {
            "ENABLE_ANOMALY_DETECTION": bool(settings.enable_anomaly_detection),
        },
        "platform": platform,
        "gcp": gcp_info,
        "checks": {},
    }

    # Secret Store reachability
    try:
        from app.services.platform.store_factory import get_secret_store
        # Try a read on a non-existent name; not-found/forbidden still tests API reachability
        try:
            _ = get_secret_store().load_secret("diagnostics", "diagnostics")
            report["checks"]["secret_store"] = {"ok": True}
        except Exception as e:
            # If it's just not found, the API path is still reachable.
            msg = str(e)
            if "ResourceNotFound" in msg or "SecretNotFound" in msg or "404" in msg:
                report["checks"]["secret_store"] = {"ok": True, "note": "API reachable (resource not found)"}
            else:
                raise
    except Exception as e:
        report["checks"]["secret_store"] = {"ok": False, "error": str(e)}

    # Config store read/write
    try:
        from app.services.platform.store_factory import get_config_store
        # Light check: list tables
        _ = get_config_store().list_tables(env, "databricks")
        report["checks"]["config_store"] = {"ok": True}
    except Exception as e:
        report["checks"]["config_store"] = {"ok": False, "error": str(e)}

    # Results store read/write
    try:
        from app.services.platform.store_factory import get_results_store
        # Light check: read history for a dummy table
        _ = get_results_store().read_last_n_days(env, "databricks", "__diagnostics__", days=1)
        report["checks"]["results_store"] = {"ok": True}
    except Exception as e:
        report["checks"]["results_store"] = {"ok": False, "error": str(e)}

    overall_ok = all(
        v.get("ok", True) is True
        for k, v in report["checks"].items()
        if isinstance(v, dict) and "skipped" not in v
    )
    report["status"] = "ok" if overall_ok else "degraded"
    try:
        from app.services.cache.metadata import get_metadata_cache_service

        report["metadata_cache"] = get_metadata_cache_service().diagnostics_payload()
    except Exception as exc:
        report["metadata_cache"] = {"error": str(exc)}
    report["concurrency"] = get_concurrency_controller().stats()
    return report


@admin_router.get("/ops/status")
def admin_ops_status(_admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    """Operational telemetry: cache hit ratios, execution concurrency slots, and Lakebase status."""
    from app.providers.databricks.lakebase import healthcheck as lakebase_healthcheck
    from app.services.cache.metadata import get_metadata_cache_service

    settings = get_settings()
    return {
        "environment": settings.environment.value,
        "platform": settings.platform,
        "metadata_cache": get_metadata_cache_service().diagnostics_payload(),
        "concurrency": get_concurrency_controller().stats(),
        "lakebase": lakebase_healthcheck(),
    }


@admin_router.post("/cache/invalidate")
def admin_cache_invalidate(
    prefix: str | None = Query(None, description="Optional cache key prefix; omit to clear all entries."),
    admin: User = Depends(require_super_admin),
) -> dict[str, Any]:
    """Clear all or prefix-matched metadata cache entries (Super Admin only)."""
    from app.services.audit_service import audit_service
    from app.services.cache.metadata import get_metadata_cache_service

    cache = get_metadata_cache_service()
    if prefix and prefix.strip():
        removed = cache.invalidate_prefix(prefix.strip())
        mode = f"prefix:{prefix.strip()}"
    else:
        removed = cache.clear_all()
        mode = "all"

    audit_service.log_activity(
        user=admin,
        action="CACHE_INVALIDATE",
        resource_type="METADATA_CACHE",
        resource_id=mode,
        details={"entries_removed": removed},
    )
    return {
        "status": "ok",
        "mode": mode,
        "entries_removed": removed,
        "metadata_cache": cache.diagnostics_payload(),
    }

