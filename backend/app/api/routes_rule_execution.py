"""
Rule execution view APIs: latest status, history (chart-ready), failed samples, execution summary.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
import anyio
from pydantic import BaseModel, Field


from app.core.config import get_settings
from app.domain.models import DatasourceType
from app.domain.schemas import ExecutionRequest, RunMode, RuleStatus
from app.services.platform.store_factory import get_config_store
from app.services.dq_runner import run_table_checks
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.services.results.rule_results_store import (
    coerce_execution_ts,
    fetch_failed_samples,
    fetch_latest_rule_result,
    fetch_rule_history,
    fetch_table_results_history,
    format_execution_ts_iso,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tables", tags=["rule-execution"])


async def _post_manual_run_async(
    env: str,
    ds: str,
    tn: str,
    results: Any,
    req: ExecutionRequest,
) -> None:
    """Background: persist Delta results/history, rule metadata, then dashboard refresh."""
    import anyio

    from app.services.dashboard_sync_service import refresh_dashboard_summary
    from app.services import results_store as sqlite_store
    from app.services.dq_runner import _persist_rule_metadata, flush_deferred_table_run_persistence
    from app.services.config_store import load_table_config
    from app.domain.models import DatasourceType

    exec_id = str(results.execution_id)
    cid = req.connection_id
    logger.info(
        "[DQ_PERSIST] manual-run background start execution_id=%s table_name=%s connection_id=%s",
        exec_id,
        tn,
        cid,
    )

    deferred = getattr(results, "deferred_persistence", None)
    deferred_bundle = getattr(results, "deferred_bundle", None)
    bundle_flushed = False
    if deferred_bundle is not None:
        try:
            from functools import partial
            from app.services.persistence.writer import flush_deferred_bundle

            await anyio.to_thread.run_sync(
                partial(
                    flush_deferred_bundle,
                    deferred_bundle,
                    include_table_run=True,
                    include_metadata=True,
                )
            )
            bundle_flushed = True
            logger.info(
                "[DQ_PERSIST] manual-run deferred bundle flushed execution_id=%s table_name=%s",
                exec_id,
                tn,
            )
        except Exception as exc:
            logger.warning(
                "[DQ_PERSIST] manual-run deferred bundle FAILED execution_id=%s table_name=%s: %s",
                exec_id,
                tn,
                exc,
            )
    elif deferred:
        try:
            await anyio.to_thread.run_sync(flush_deferred_table_run_persistence, deferred)
            logger.info(
                "[DQ_PERSIST] manual-run deferred rule_results flushed execution_id=%s table_name=%s count=%s",
                exec_id,
                tn,
                len(deferred),
            )
        except Exception as exc:
            logger.warning(
                "[DQ_PERSIST] manual-run deferred flush FAILED execution_id=%s table_name=%s: %s",
                exec_id,
                tn,
                exc,
            )

    if not bundle_flushed and not getattr(results, "bulk_persist_completed", False):
        try:
            cfg = load_table_config(DatasourceType(ds), tn, connection_id=req.connection_id)
            if cfg and results.rule_results:
                await anyio.to_thread.run_sync(
                    _persist_rule_metadata, cfg, results.rule_results, results.execution_ts
                )
        except Exception as exc:
            logger.warning("[manual-run] rule metadata persist failed for %s: %s", tn, exc)

    if not bundle_flushed and not getattr(results, "bulk_persist_completed", False):
        try:
            await anyio.to_thread.run_sync(sqlite_store.persist_run, req, results)
        except Exception as exc:
            logger.error(
                "[DQ_PERSIST] manual-run table_runs FAILED execution_id=%s table_name=%s connection_id=%s: %s",
                exec_id,
                tn,
                cid,
                exc,
            )

    try:
        await refresh_dashboard_summary(env, ds, tn, results, connection_id=req.connection_id)
    except Exception as exc:
        logger.warning(
            "[DQ_PERSIST] manual-run table_summaries refresh FAILED execution_id=%s table_name=%s: %s",
            exec_id,
            tn,
            exc,
        )


async def _update_dashboard_summary_async(
    env: str,
    ds: str,
    tn: str,
    results: Any,
    req: ExecutionRequest,
) -> None:
    """Background task to refresh trend and summary for scheduled / multi-rule runs."""
    from app.services.dashboard_sync_service import refresh_dashboard_summary
    from app.services import results_store as results_store_module
    from app.services.dq_runner import _persist_rule_metadata
    from app.services.config_store import load_table_config
    from app.domain.models import DatasourceType

    exec_id = str(results.execution_id)
    cid = req.connection_id
    logger.info(
        "[DQ_PERSIST] table-run background start execution_id=%s table_name=%s connection_id=%s",
        exec_id,
        tn,
        cid,
    )

    if not getattr(results, "bulk_persist_completed", False):
        try:
            results_store_module.persist_run(req, results)
        except Exception as exc:
            logger.error(
                "[DQ_PERSIST] table-run persist FAILED execution_id=%s table_name=%s connection_id=%s: %s",
                exec_id,
                tn,
                cid,
                exc,
            )

    try:
        await refresh_dashboard_summary(env, ds, tn, results, connection_id=req.connection_id)
    except Exception as exc:
        logger.warning(
            "[DQ_PERSIST] table-run summary refresh FAILED execution_id=%s table_name=%s: %s",
            exec_id,
            tn,
            exc,
        )

    if not getattr(results, "deferred_persistence", None) and not getattr(
        results, "bulk_persist_completed", False
    ):
        try:
            cfg = load_table_config(DatasourceType(ds), tn, connection_id=req.connection_id)
            if cfg and results.rule_results:
                _persist_rule_metadata(cfg, results.rule_results, results.execution_ts)
        except Exception as e:
            logger.warning(" [DASHBOARD SYNC] Rule metadata persist failed for %s: %s", tn, e)

MANUAL_RULE_RUN_TIMEOUT_SEC = 600


def _normalize_summary_status(status: Any) -> str | None:
    if status is None:
        return None
    s = str(status).upper().replace("RULESTATUS.", "").strip()
    if s in {"PASS", "SUCCESS", "PASSED"}:
        return "PASS"
    if s in {"FAIL", "FAILED", "ERROR"}:
        return "FAIL" if s != "ERROR" else "ERROR"
    if s in {"SKIPPED", "SKIP"}:
        return "SKIPPED"
    return s or None


class RunRuleOnTableRequest(BaseModel):
    """Run a single rule against the real table (same path as scheduler)."""
    rule_id: str = Field(..., min_length=1)
    connection_id: Optional[str] = Field(default=None)
    limit: Optional[int] = Field(default=None, description="Max rows to scan (sampling). If None, validates all rows. Default: None.")



@router.post("/{datasource}/{table_name}/rules/run")
async def run_rule_on_table(
    datasource: DatasourceType,
    table_name: str,
    body: RunRuleOnTableRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.audit_service import audit_service
    audit_service.log_activity(
        user=current_user,
        action="MANUAL_EXECUTION",
        resource_type="DQ_RULE",
        resource_id=body.rule_id,
        details={"table": table_name, "datasource": datasource.value}
    )

    """
    Run a single rule against the real table (same execution path as scheduler).
    Returns PASS/FAIL/ERROR from actual data so manual run and scheduler behave the same.
    """
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=body.connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Table config not found.")
    
    config = item["config_json"]

    if not RbacScopeService.is_super_admin(current_user):
        cid = body.connection_id or config.get("connection_id")
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    rules_list = config.get("rules") or []

    rule_ids = [r.get("rule_id") for r in rules_list if isinstance(r, dict) and r.get("rule_id")]
    if body.rule_id not in rule_ids:
        raise HTTPException(status_code=400, detail=f"Rule {body.rule_id!r} not found in table config.")

    manual_limit = body.limit

    req = ExecutionRequest(
        datasource=datasource.value,
        table_name=table_name,
        rules_subset=[body.rule_id],
        run_mode=RunMode.manual,
        connection_id=body.connection_id or config.get("connection_id"),
        max_rows=manual_limit
    )

    from app.services.execution.concurrency_control import ConcurrencyLimitExceeded, get_concurrency_controller

    def _run_with_concurrency():
        with get_concurrency_controller().execution_slot(datasource.value, table_name):
            return run_table_checks(req)

    try:
        # Wait for execution using anyio.to_thread.run_sync to avoid blocking the event loop.
        # This allows other concurrent requests to be handled while the rule is running.
        results = await anyio.to_thread.run_sync(_run_with_concurrency)
    except ConcurrencyLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    try:

        # Return immediately when DQ_ASYNC_POST_RUN=true; otherwise persist inline.
        if getattr(get_settings(), "dq_async_post_run", True):
            background_tasks.add_task(
                _post_manual_run_async,
                env,
                datasource.value,
                table_name,
                results,
                req,
            )
        else:
            await _post_manual_run_async(
                env,
                datasource.value,
                table_name,
                results,
                req,
            )

        # Transform for UI compatibility (single rule execution)
        if results.rule_results:
            rr = results.rule_results[0]
            pres = (rr.details or {}).get("result_presentation") or {}
            show_row_counts = bool(pres.get("show_row_counts", True))
            total = rr.total_count if show_row_counts else None
            failed = rr.unexpected_count if show_row_counts else None
            passed = (int(total) - int(failed)) if total is not None and failed is not None else None
            duration_s = None
            if rr.details and isinstance(rr.details.get("execution_duration_ms"), (int, float)):
                duration_s = round(float(rr.details["execution_duration_ms"]) / 1000.0, 2)
            return_payload = {
                "success": rr.status == RuleStatus.PASS,
                "expectation": body.rule_id,
                "status": rr.status.value,
                "error": (rr.details or {}).get("error") if rr.status in (RuleStatus.ERROR, RuleStatus.SKIPPED) else None,
                "execution_ts": results.execution_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "explanation": rr.explanation,
                "total_count": total,
                "unexpected_count": failed,
                "rows_passed": passed,
                "duration_seconds": duration_s,
                "details": {
                    "unexpected_count": failed,
                    "element_count": total,
                    "total_count": total,
                    "rows_failed": failed,
                    "rows_passed": passed,
                    "rows_checked": total,
                    "explanation": rr.explanation,
                    "execution_id": str(results.execution_id),
                    "actual_value": rr.actual_value,
                    "expected_value": rr.expected_value,
                    **(rr.details or {}),
                },
            }
            return return_payload
        
        return {
            "success": False,
            "expectation": body.rule_id,
            "error": "Execution completed but returned no rule results.",
            "details": {}
        }

    except anyio.EndOfStream:
        logger.error(f"Manual rule run timed out (connection lost or worker died) for table {table_name}")
        raise HTTPException(
            status_code=408, 
            detail=f"Rule execution timed out or was interrupted. Try scheduling it or check table size."
        )
    except Exception as e:
        logger.exception(f"Manual rule run failed for table {table_name}")
        return {
            "success": False,
            "expectation": body.rule_id,
            "error": str(e),
            "details": {"exception": type(e).__name__}
        }

@router.get("/{datasource}/{table_name}/rules/{rule_id}/latest")
def get_latest_rule_status(
    datasource: DatasourceType,
    table_name: str,
    rule_id: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    res = fetch_latest_rule_result(datasource.value, table_name, rule_id, connection_id=connection_id)
    if not res:
        raise HTTPException(status_code=404, detail="No execution data found for this rule.")
    return res


@router.get("/{datasource}/{table_name}/rules/{rule_id}/history")
def get_rule_history(
    datasource: DatasourceType,
    table_name: str,
    rule_id: str,
    days: int = Query(7, ge=1, le=90),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    raw_history = fetch_rule_history(datasource.value, table_name, rule_id, days, connection_id=connection_id)
    trend = []
    for r in raw_history:
        trend.append({
            "date": format_execution_ts_iso(r.execution_ts),
            "status": r.status,
            "unexpected": r.unexpected_count if r.unexpected_count is not None else 0,
            "actual_value": r.actual_value,
            "execution_id": str(r.execution_id)
        })
    
    return {
        "datasource": datasource.value,
        "table_name": table_name,
        "rule_id": rule_id,
        "days": days,
        "trend": trend,
    }


@router.get("/{datasource}/{table_name}/rules/{rule_id}/failed-samples")
def get_failed_samples(
    datasource: DatasourceType,
    table_name: str,
    rule_id: str,
    execution_id: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    rows, rec = fetch_failed_samples(execution_id, rule_id)
    if not rec:
        return {
            "execution_id": execution_id,
            "rule_id": rule_id,
            "count": 0,
            "sample_failed_rows": [],
            "error": "Execution record not found."
        }
    
    return {
        "execution_id": str(rec.execution_id),
        "rule_id": rec.rule_id,
        "count": len(rows),
        "sample_failed_rows": rows,
        "actual_value": rec.actual_value,
        "expected_value": rec.expected_value,
        "unexpected_count": rec.unexpected_count,
        "total_count": rec.total_count,
        "execution_ts": format_execution_ts_iso(rec.execution_ts),
    }


@router.get("/{datasource}/{table_name}/trend")
def get_table_trend(
    datasource: DatasourceType,
    table_name: str,
    days: int = Query(7, ge=1, le=90),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    config = item.get("config_json") or {} if item else {}
    rules_list = config.get("rules") or []
    # 1. Discover all rules that exist for this table (from config + historical records)
    # This ensures that even if a rule was removed from config, we still see its historical trend.
    raw_history = fetch_table_results_history(datasource.value, table_name, [], days=max(30, days), connection_id=connection_id)
    
    config_rule_ids = set()
    rules_list = config.get("rules") or []
    for r in rules_list:
        if isinstance(r, dict):
            rid = r.get("rule_id") or r.get("id") or r.get("ruleID")
            if rid: config_rule_ids.add(str(rid).lower())
            
    # Also find rules that are only in history
    history_rule_ids = {r.rule_id.lower() for r in raw_history}
    all_rule_ids = sorted(list(config_rule_ids | history_rule_ids))
    
    # Generate the time window labels
    today = datetime.now(timezone.utc).date()
    dates = [(today - timedelta(days=i)) for i in range(days + 1)]
    dates.reverse() # chronogical: [7 days ago, ..., today]
    
    daily_stats = []
    
    # Pre-sort history to make latest-status lookup efficient
    # newest first so we can break early
    history_sorted = sorted(
        raw_history, key=lambda x: coerce_execution_ts(x.execution_ts), reverse=True
    )

    for d in dates:
        latest_statuses = {}
        for r in history_sorted:
            rid_low = r.rule_id.lower()
            exec_day = coerce_execution_ts(r.execution_ts).date()
            if rid_low not in latest_statuses and exec_day <= d:
                latest_statuses[rid_low] = r.status.upper()
        
        pass_count = 0
        fail_count = 0
        skip_count = 0
        
        for rid in all_rule_ids:
            st = latest_statuses.get(rid)
            if st == "PASS": pass_count += 1
            elif st in ("FAIL", "ERROR"): fail_count += 1
            elif st == "SKIPPED": skip_count += 1
            
        total = len(all_rule_ids)
        untracked_count = max(0, total - (pass_count + fail_count + skip_count))
        dq_score = (pass_count / total * 100) if total > 0 else 100.0
            
        daily_stats.append({
            "date": d.isoformat(),
            "dq_score": round(dq_score, 1),
            "pass_count": pass_count,
            "fail_count": fail_count,
            "skip_count": skip_count,
            "untracked_count": untracked_count,
            "total_rules": total
        })

    return {
        "datasource": datasource.value,
        "table_name": table_name,
        "days": days,
        "dq_score_trend": daily_stats, 
        "stats_trend": daily_stats,
    }


@router.get("/{datasource}/{table_name}/rules/execution-summary")
def get_execution_summary(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    """Return latest status for all rules in the table (from stored rule results)."""
    env = get_settings().environment.value

    # Primary lookup with connection_id
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)

    # Fallback: if config not found with connection_id, try without (handles legacy/mismatch configs)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)

    config = item["config_json"] if (item and isinstance(item.get("config_json"), dict)) else {}
    rules_list = config.get("rules") or []

    from app.services.rule_identity_service import rule_name_lookup

    name_by_id = rule_name_lookup(rules_list)
    config_rule_set: set[str] = set()
    for r in rules_list:
        if isinstance(r, dict) and r.get("rule_id"):
            config_rule_set.add(r["rule_id"])

    from app.services.results.rule_results_store import fetch_latest_table_results
    from app.services.results_store import enrich_execution_summary_from_history

    # Single query to get all latest results for this table (with connection_id scope)
    latest_recs = fetch_latest_table_results(
        datasource.value, table_name, connection_id=connection_id, days=90
    )

    # If connection-scoped query returns nothing, broaden to all results for this table
    if not latest_recs and connection_id:
        latest_recs = fetch_latest_table_results(
            datasource.value, table_name, connection_id=None, days=90
        )

    summaries: list[dict[str, Any]] = []
    seen_rule_ids: set[str] = set()

    for rec in latest_recs:
        if rec.rule_id in seen_rule_ids:
            continue
        seen_rule_ids.add(rec.rule_id)
        summaries.append({
            "rule_id": rec.rule_id,
            "rule_name": name_by_id.get(rec.rule_id),
            "status": _normalize_summary_status(rec.status),
            "execution_ts": format_execution_ts_iso(rec.execution_ts),
            "execution_id": str(rec.execution_id),
            "unexpected_count": rec.unexpected_count,
            "details": rec.details_json or {},
            "explanation": rec.explanation,
            "message": (rec.details_json.get("error") if rec.details_json else None) or (rec.details_json.get("exception_info") if rec.details_json else None)
        })

    # History tab stores runs even when rule_results / Cloud SQL are empty
    summaries, seen_rule_ids = enrich_execution_summary_from_history(
        summaries,
        seen_rule_ids,
        table_name=table_name,
        connection_id=connection_id,
        config_rule_ids=config_rule_set if config_rule_set else None,
    )

    # For rules defined in config but never executed, add them with null status
    # so the UI shows them in the rules list (not just hidden until first run)
    for rule_id in config_rule_set:
        if rule_id not in seen_rule_ids:
            summaries.append({
                "rule_id": rule_id,
                "rule_name": name_by_id.get(rule_id),
                "status": None,
                "execution_ts": None,
                "execution_id": None,
                "unexpected_count": None,
                "details": {},
                "explanation": None,
                "message": None,
            })

    return {
        "datasource": datasource.value,
        "table_name": table_name,
        "rules": summaries,
    }


@router.get("/{datasource}/{table_name}/upstream-health")
def get_upstream_table_health(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Lineage upstream tables + latest DQ fail/total rule counts (informational; does not gate runs)."""
    from app.services.upstream_table_health import get_upstream_health_for_table

    if not RbacScopeService.is_super_admin(current_user):
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
        cid = item["config_json"].get("connection_id") if item and isinstance(item.get("config_json"), dict) else None
        connection_name = None
        if cid:
            from app.services.platform.store_factory import get_connections_store

            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account.",
            )

    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    cfg_cid = (
        str(item["config_json"].get("connection_id") or "").strip()
        if item and isinstance(item.get("config_json"), dict)
        else ""
    )
    lineage_cid = (connection_id or "").strip() or cfg_cid

    return get_upstream_health_for_table(
        datasource=datasource.value,
        connection_id=lineage_cid,
        table_name=table_name,
    )
