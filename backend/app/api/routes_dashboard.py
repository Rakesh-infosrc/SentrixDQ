from __future__ import annotations

import logging
import time
import traceback
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Any, List, Optional
from fastapi import APIRouter, HTTPException, Query, Depends, status, BackgroundTasks

from app.core.config import get_settings
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.domain.models import DatasourceType

from app.services.platform.store_factory import get_summary_store, get_connections_store
from app.services.rbac_scope_service import RbacScopeService
from app.services.incident_service import incident_service
from app.domain.incident_models import IncidentStatus, SLAStatus
from app.core.container import (
    get_app_repository,
    get_incident_repository,
    get_snapshot_repository,
    get_team_repository,
)
from app.services.dashboard.asset_drilldown_serving import (
    _attach_slice_meta,
    resolve_asset_drilldown_full_payload,
    slice_asset_header,
    slice_asset_history,
    slice_asset_metrics,
    slice_asset_rules,
    slice_asset_summary,
    slice_asset_execution,
    slice_asset_lineage_preview,
)
from app.services.dashboard.widget_snapshot_serving import (
    build_widget_serving_meta,
    compute_snapshot_age_ms,
    log_drilldown_perf,
    log_shell_perf,
    log_widget_perf,
)

# Platform rule (serving layer): avoid new live multi-store aggregations on the critical
# dashboard path; prefer widget-scoped APIs + snapshot reads (see /widgets/kpi-context,
# /widgets/priority-assets, /widgets/feed-failures, /rule-trends).
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _assert_connection_scope(user: User, connection_id: str | None) -> None:
    if not connection_id or RbacScopeService.is_super_admin(user):
        return
    if not RbacScopeService.connection_id_allowed(user, connection_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for this connection.",
        )


def _normalize_connection_id_list(connection_ids: Optional[List[str]]) -> list[str]:
    """Flatten query list entries that may contain comma-separated values."""
    active: list[str] = []
    if not connection_ids:
        return active
    for c in connection_ids:
        if not c:
            continue
        if "," in c:
            active.extend([item.strip() for item in c.split(",") if item.strip()])
        else:
            s = c.strip()
            if s:
                active.append(s)
    return active


def _resolve_dashboard_scope(
    connection_ids: Optional[List[str]],
    current_user: User,
) -> list[str] | None:
    """
    Resolve dashboard connection scope without failing the request.

    - Super-admin: ``None`` means all connections (optional explicit filter).
    - Everyone else: intersect requested ids with accessible ids; if none match,
      fall back to all accessible ids (handles stale localStorage selections).
    """
    requested = _normalize_connection_id_list(connection_ids)

    if RbacScopeService.is_super_admin(current_user):
        return requested if requested else None

    accessible = RbacScopeService.list_accessible_connection_ids(current_user)
    if accessible is None:
        return requested if requested else None
    if not accessible:
        return []

    allowed_set = set(accessible)
    if requested:
        matched = [cid for cid in requested if cid in allowed_set]
        if matched:
            return matched
        logger.info(
            "Dashboard scope: user %s requested %s but none allowed; using all accessible (%d)",
            current_user.username,
            requested,
            len(accessible),
        )
        return accessible
    return accessible


def _dashboard_query_connection_ids(resolved_scope: list[str] | None) -> list[str]:
    """Resolve explicit connection scope; fall back to all registered connections when unset."""
    if resolved_scope:
        return resolved_scope
    try:
        from app.core.config import get_settings
        from app.services.platform.store_factory import get_connections_store

        env = get_settings().environment.value
        store = get_connections_store()
        ids: list[str] = []
        for ds in ("databricks", "snowflake", "bigquery"):
            try:
                rows = store.list_connections(ds, env=env) or []
            except TypeError:
                rows = store.list_connections(ds) or []
            except Exception:
                rows = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                cid = row.get("id") or row.get("connection_id")
                if cid and str(cid) not in ids:
                    ids.append(str(cid))
        return ids
    except Exception:
        return []


def _build_kpi_context_payload(env: str, active_ids: list[str] | None) -> dict[str, Any]:
    """Live compute for KPI widget (used on cache miss and for background materialization)."""
    from app.services.results_store import get_total_failures_window

    active_ids = _dashboard_query_connection_ids(active_ids)
    metrics: dict[str, Any] = {}
    failing_tables = 0
    try:
        summary_store = get_summary_store()
        metrics = summary_store.get_global_metrics(env, connection_id=active_ids) or {}
        metrics["total_fail_count_1d"] = get_total_failures_window(days=1, connection_id=active_ids) or 0
        metrics["total_fail_count_7d"] = get_total_failures_window(days=7, connection_id=active_ids) or 0
        metrics["total_fail_count_30d"] = get_total_failures_window(days=30, connection_id=active_ids) or 0
        metrics["total_fail_count_90d"] = get_total_failures_window(days=90, connection_id=active_ids) or 0
        raw_summaries = summary_store.list_summaries(env, connection_id=active_ids) or []
        failing_tables = sum(
            1
            for s in raw_summaries
            if isinstance(s, dict) and int(s.get("fail_count_24h") or 0) > 0
        )
        metrics["failing_tables_count"] = failing_tables
    except Exception as e:
        logger.warning("[DASHBOARD KPI] metrics fetch failed: %s", e)
        metrics = {
            "avg_dq_score": 100.0,
            "total_fail_count_24h": 0,
            "total_fail_count_1d": 0,
            "total_fail_count_7d": 0,
            "total_fail_count_30d": 0,
            "total_fail_count_90d": 0,
            "failing_tables_count": 0,
            "total_tables": 0,
        }

    open_incidents = 0
    p1_p2 = 0
    impacted_apps = 0
    breach_count = 0
    total_incidents_7d = 0
    try:
        all_incidents = get_incident_repository().list_incidents(connection_id=active_ids, limit=500) or []
        open_list = [
            i
            for i in all_incidents
            if getattr(i, "status", None) not in [IncidentStatus.RESOLVED, IncidentStatus.CLOSED, "RESOLVED", "CLOSED"]
        ]
        open_incidents = len(open_list)
        p1_p2 = sum(1 for i in open_list if str(getattr(i, "severity", "") or "") in ("P1", "P2"))
        apps = get_app_repository().list_apps(connection_id=active_ids) or []
        impacted_apps = len([a for a in apps if (getattr(a, "risk_score", None) or 0) > 0.7])
        breach_count = sum(
            1
            for i in all_incidents
            if getattr(i, "sla_status", None) == SLAStatus.BREACHED
            or str(getattr(i, "sla_status", "") or "") == "BREACHED"
        )
        total_incidents_7d = len(all_incidents)
    except Exception as e:
        logger.warning("[DASHBOARD KPI] incidents/apps fetch failed: %s", e)

    return {
        "metrics": metrics,
        "active_incidents_count": open_incidents,
        "p1_p2_incidents": p1_p2,
        "impacted_apps_count": impacted_apps,
        "breach_count": breach_count,
        "total_incidents_7d": total_incidents_7d,
        "dq_health": metrics.get("avg_dq_score", 100.0),
    }


def _build_priority_assets_payload(
    env: str,
    active_ids: list[str] | None,
    current_user: User,
    limit: int,
) -> dict[str, Any]:
    """Live compute for priority-assets widget (cache miss + background materialization)."""
    active_ids = _dashboard_query_connection_ids(active_ids)
    all_summaries: list[dict[str, Any]] = []
    try:
        for ds in ("snowflake", "databricks", "bigquery"):
            try:
                res = get_summary_store().list_summaries(env, ds, limit=30, connection_id=active_ids)
                if res:
                    all_summaries.extend(res)
            except Exception:
                continue
        if active_ids is not None:
            all_summaries = [
                s
                for s in all_summaries
                if isinstance(s, dict)
                and RbacScopeService.table_allowed(
                    current_user,
                    s.get("datasource", ""),
                    s.get("connection_id"),
                    None,
                    s.get("table_name", ""),
                )
            ]
        all_summaries.sort(
            key=lambda x: (x.get("fail_count_24h") or 0) if isinstance(x, dict) else 0,
            reverse=True,
        )
    except Exception as e:
        logger.warning("[DASHBOARD PRIORITY] summaries failed: %s", e)

    sliced = all_summaries[:limit]
    return {"assets": sliced, "count": len(sliced)}


def _rule_trends_connection_param(
    connection_ids: Optional[List[str]],
    connection_id: str | None,
    current_user: User,
) -> str | list[str] | None:
    """Same connection resolution as ``GET /dashboard/rule-trends`` (legacy + multi-id)."""
    ids = _normalize_connection_id_list(connection_ids)
    if connection_id:
        cid = connection_id.strip()
        if cid and cid not in ids:
            ids.append(cid)
    resolved = _resolve_dashboard_scope(ids if ids else None, current_user)
    expanded = _dashboard_query_connection_ids(resolved)
    if expanded is None:
        return None
    if not expanded:
        return None
    if len(expanded) == 1:
        return expanded[0]
    return expanded


def _rule_trends_scope_key(conn_param: str | list[str] | None) -> str:
    if isinstance(conn_param, str):
        return get_snapshot_repository().kpi_connection_scope_key([conn_param])
    return get_snapshot_repository().kpi_connection_scope_key(conn_param if isinstance(conn_param, list) else None)


def _build_rule_trends_payload(conn_param: str | list[str] | None, days: int) -> dict[str, Any]:
    from app.services.results_store import get_global_rule_trends

    trends = get_global_rule_trends(days=days, connection_id=conn_param) or []
    return {"series": trends, "days": days}


@router.get("/shell")
def dashboard_shell(
    connection_ids: Optional[List[str]] = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Lightweight dashboard bootstrap (serving-layer v1).

    Intentionally avoids Firestore/SQL fan-out so the UI can render immediately while
    widgets hydrate via dedicated endpoints. Future: shell fields may be populated
    from a persisted dashboard_snapshot document instead of live RBAC only.
    """
    t0 = time.perf_counter()
    now = datetime.now(timezone.utc).isoformat()
    try:
        env = get_settings().environment.value
    except Exception:
        env = "DEV"

    active_ids = _resolve_dashboard_scope(connection_ids, current_user)
    scope_key = get_snapshot_repository().kpi_connection_scope_key(active_ids)
    uid = current_user.user_id

    out = {
        "snapshot_version": 1,
        "updated_at": now,
        "sources_freshness": {
            "shell": "live",
            "widgets": "deferred",
        },
        "shell": {
            "environment": env,
            "username": current_user.username,
            "is_super_admin": RbacScopeService.is_super_admin(current_user),
            # None means “all connections” for super-admin; widgets use the same convention.
            "active_scope_connection_ids": active_ids,
        },
        # Contract for a future persisted snapshot (worker-filled). Placeholders only.
        "widgets": {
            "governance": None,
            "incidents": None,
            "risk": None,
            "trends": None,
            # Phase 2 (incremental): KPI widget may be served from Firestore lazy snapshots.
            "kpi-context": {"storage": "firestore", "lazy_materialize": True, "ttl_seconds": 90},
            "priority-assets": {"storage": "firestore", "lazy_materialize": True, "ttl_seconds": 120},
            "rule-trends": {"storage": "firestore", "lazy_materialize": True, "ttl_seconds": 300},
            "feed-failures": {"storage": "firestore", "lazy_materialize": True, "ttl_seconds": 90},
            "governance": {"storage": "delta", "lazy_materialize": True, "ttl_seconds": 60},
        },
    }
    log_shell_perf(
        logger,
        duration_ms=(time.perf_counter() - t0) * 1000.0,
        user_id=uid,
        scope_key=scope_key,
    )
    return out


@router.get("/widgets/kpi-context")
def dashboard_widget_kpi_context(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None),
    bypass_snapshot: bool = Query(
        False,
        description="If true, skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    KPI strip: snapshot-first read (Phase 2 — widget 1), then live compute on miss/stale.

    Observability: structured log line ``[widget_perf]`` with duration + read_mode.
    """
    t0 = time.perf_counter()
    env = get_settings().environment.value
    active_ids = _resolve_dashboard_scope(connection_ids, current_user)
    scope_key = get_snapshot_repository().kpi_connection_scope_key(active_ids)
    uid = current_user.user_id

    read_mode = "live"
    snapshot_age_ms: float | None = None
    snap_version = 1
    ttl_sec = get_snapshot_repository().default_kpi_ttl_sec

    if not bypass_snapshot:
        try:
            snap = get_snapshot_repository().get_kpi_context_snapshot(uid, scope_key)
            if snap and get_snapshot_repository().is_kpi_snapshot_fresh(snap, ttl_sec=ttl_sec):
                payload = dict(snap.get("payload") or {})
                read_mode = "snapshot"
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_widget_perf(
                    logger,
                    widget="kpi-context",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    user_id=uid,
                    scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    snapshot_age_ms=snapshot_age_ms,
                )
                payload["_meta"] = build_widget_serving_meta(
                    read_mode=read_mode,
                    snapshot_version=snap_version,
                    snapshot_age_ms=snapshot_age_ms,
                    connection_scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    updated_at=doc_updated,
                )
                return payload
        except Exception as e:
            logger.warning("[DASHBOARD KPI] snapshot read failed, falling back to live: %s", e)

    payload = _build_kpi_context_payload(env, active_ids)
    background_tasks.add_task(
        get_snapshot_repository().materialize_kpi_context_snapshot,
        uid,
        scope_key,
        env,
        dict(payload),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log_widget_perf(
        logger,
        widget="kpi-context",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
    )
    out = dict(payload)
    out["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=scope_key,
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    return out


@router.get("/widgets/priority-assets")
def dashboard_widget_priority_assets(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None),
    limit: int = Query(10, ge=1, le=50),
    bypass_snapshot: bool = Query(
        False,
        description="If true, skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Top table summaries by recent failure pressure — snapshot-first (Phase 2 — widget 2),
    then live compute on miss/stale.
    """
    t0 = time.perf_counter()
    env = get_settings().environment.value
    active_ids = _resolve_dashboard_scope(connection_ids, current_user)
    scope_key = get_snapshot_repository().kpi_connection_scope_key(active_ids)
    uid = current_user.user_id

    read_mode = "live"
    snapshot_age_ms: float | None = None
    snap_version = 1
    ttl_sec = get_snapshot_repository().default_priority_assets_ttl_sec

    if not bypass_snapshot:
        try:
            snap = get_snapshot_repository().get_priority_assets_snapshot(uid, scope_key, limit)
            if snap and get_snapshot_repository().is_priority_assets_snapshot_fresh(snap, ttl_sec=ttl_sec):
                payload = dict(snap.get("payload") or {})
                read_mode = "snapshot"
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_widget_perf(
                    logger,
                    widget="priority-assets",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    user_id=uid,
                    scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    snapshot_age_ms=snapshot_age_ms,
                    limit=limit,
                )
                payload["_meta"] = build_widget_serving_meta(
                    read_mode=read_mode,
                    snapshot_version=snap_version,
                    snapshot_age_ms=snapshot_age_ms,
                    connection_scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    updated_at=doc_updated,
                )
                return payload
        except Exception as e:
            logger.warning("[DASHBOARD PRIORITY] snapshot read failed, falling back to live: %s", e)

    payload = _build_priority_assets_payload(env, active_ids, current_user, limit)
    background_tasks.add_task(
        get_snapshot_repository().materialize_priority_assets_snapshot,
        uid,
        scope_key,
        limit,
        env,
        dict(payload),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log_widget_perf(
        logger,
        widget="priority-assets",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
        limit=limit,
    )
    out = dict(payload)
    out["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=scope_key,
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    return out


def _build_feed_failures_payload(
    active_ids: list[str] | None,
    current_user: User,
    limit: int,
) -> dict[str, Any]:
    """Live compute for feed-failures widget (cache miss + background materialization)."""
    from app.services.results_store import get_latest_failures
    from app.services.config_store import enrich_rule_metadata

    try:
        failures = get_latest_failures(limit=limit, connection_id=active_ids) or []
        failures = enrich_rule_metadata(failures)
        if not RbacScopeService.is_super_admin(current_user):
            allowed_rows = []
            for f in failures:
                ds = str(f.get("datasource") or "")
                tn = str(f.get("table_name") or "")
                cid = f.get("connection_id")
                cname = None
                if cid and ds:
                    c = get_connections_store().get_connection(ds, cid)
                    cname = (c.get("connection_name") or "").strip() if c else None
                if RbacScopeService.table_allowed(current_user, ds, cid, cname, tn):
                    allowed_rows.append(f)
            failures = allowed_rows
        out: list[dict[str, Any]] = []
        for f in failures:
            item = dict(f)
            item["downstream_impact_count"] = 0
            out.append(item)
        return {"items": out}
    except Exception as e:
        logger.warning("[DASHBOARD FEED] failures failed: %s", e)
        return {"items": []}


@router.get("/widgets/feed-failures")
def dashboard_widget_feed_failures(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    bypass_snapshot: bool = Query(
        False,
        description="If true, skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Observation feed rows — snapshot-first (Phase 2 — widget 4), then live on miss/stale.

    Response shape: ``{ items: [...], _meta?: {...} }`` (``items`` preserves prior row contract).
    """
    t0 = time.perf_counter()
    try:
        env = get_settings().environment.value
    except Exception:
        env = "DEV"

    active_ids = _resolve_dashboard_scope(connection_ids, current_user)
    scope_key = get_snapshot_repository().kpi_connection_scope_key(active_ids)
    uid = current_user.user_id

    read_mode = "live"
    snapshot_age_ms: float | None = None
    snap_version = 1
    ttl_sec = get_snapshot_repository().default_feed_failures_ttl_sec

    if not bypass_snapshot:
        try:
            snap = get_snapshot_repository().get_feed_failures_snapshot(uid, scope_key, limit)
            if snap and get_snapshot_repository().is_feed_failures_snapshot_fresh(snap, ttl_sec=ttl_sec):
                raw_payload = dict(snap.get("payload") or {})
                items = raw_payload.get("items")
                if not isinstance(items, list):
                    items = []
                read_mode = "snapshot"
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                item_count = len(items)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_widget_perf(
                    logger,
                    widget="feed-failures",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    user_id=uid,
                    scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    snapshot_age_ms=snapshot_age_ms,
                    limit=limit,
                    item_count=item_count,
                )
                return {
                    "items": items,
                    "_meta": build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=scope_key,
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    ),
                }
        except Exception as e:
            logger.warning("[DASHBOARD FEED] snapshot read failed, falling back to live: %s", e)

    payload = _build_feed_failures_payload(active_ids, current_user, limit)
    items = payload.get("items")
    if not isinstance(items, list):
        items = []
    item_count = len(items)
    background_tasks.add_task(
        get_snapshot_repository().materialize_feed_failures_snapshot,
        uid,
        scope_key,
        limit,
        env,
        dict(payload),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log_widget_perf(
        logger,
        widget="feed-failures",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
        limit=limit,
        item_count=item_count,
    )
    return {
        "items": items,
        "_meta": build_widget_serving_meta(
            read_mode=read_mode,
            snapshot_version=snap_version,
            snapshot_age_ms=snapshot_age_ms,
            connection_scope_key=scope_key,
            ttl_seconds=ttl_sec,
            updated_at="",
        ),
    }


@router.get("/global-summary")
def dashboard_global_summary(
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _assert_connection_scope(current_user, connection_id)

    env = get_settings().environment.value
    from app.services.results_store import get_total_failures_window
    try:
        metrics = get_summary_store().get_global_metrics(env, connection_id=connection_id)
        
        # Inject 7-day failures from SQLite
        metrics["total_fail_count_7d"] = get_total_failures_window(days=7, connection_id=connection_id)
        
        return metrics
    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("Global summary failed")
        raise HTTPException(
            status_code=500,
            detail={"message": "Failed to load global summary metrics.", "error": str(e)},
        )


@router.get("/top-risk-apps")
def dashboard_top_risk_apps(
    connection_ids: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return top 5 high-risk applications for the current connection scope."""
    active_ids = []
    if connection_ids:
        active_ids = [c.strip() for c in connection_ids.split(",") if c.strip()]
        # Verify scope
        if not RbacScopeService.is_super_admin(current_user):
            for cid in active_ids:
                _assert_connection_scope(current_user, cid)
    
    if not active_ids:
        active_ids = RbacScopeService.get_allowed_connections(current_user)
        
    apps = get_app_repository().list_apps(connection_id=active_ids)
    
    # Enrich with team names
    teams = get_team_repository().list_teams()
    team_map = {t.team_id: t.name for t in teams}
    
    # High risk = Low Health Score or High Risk Score
    # Sort by Health ASC, then Risk DESC
    sorted_apps = sorted(apps, key=lambda x: (x.health_score or 100, -(x.risk_score or 0)))
    
    result_apps = []
    for a in sorted_apps[:5]:
        d = a.model_dump()
        if a.team_owner_id:
            d["team_name"] = team_map.get(a.team_owner_id, "Unknown Team")
        else:
            d["team_name"] = "Unassigned"
        result_apps.append(d)
        
    return {
        "apps": result_apps,
        "count": len(apps)
    }


@router.get("/summaries/{datasource}")
def dashboard_list_summaries(
    datasource: DatasourceType,
    limit: int = Query(100, ge=1, le=500),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    import logging
    from app.services.platform.store_factory import get_connections_store

    env = get_settings().environment.value
    logger = logging.getLogger(__name__)
    
    try:
        items = get_summary_store().list_summaries(
            env, 
            datasource.value, 
            limit=limit,
            connection_id=connection_id
        )
        
        if not RbacScopeService.is_super_admin(current_user):
            all_conns = get_connections_store().list_connections(datasource.value)
            conn_map = {c["id"]: c.get("connection_name") or c["id"] for c in all_conns if "id" in c}

            filtered = []
            for item in items:
                tname = item.get("table_name", "")
                cid = connection_id or item.get("connection_id")
                conn_name = conn_map.get(cid) if cid else None
                if RbacScopeService.table_allowed(
                    current_user, datasource.value, cid, conn_name, tname
                ):
                    filtered.append(item)
            items = filtered
    except Exception as e:
        error_msg = str(e)
        logger.exception("Failed to list dashboard summaries for %s", datasource.value)
        
        # Provide more helpful error messages
        if "TABLE_SUMMARIES" in error_msg or "Failed to resolve SSM parameter" in error_msg:
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "Summary storage not configured correctly. Check environment variables.",
                    "error": error_msg,
                    "hint": "Ensure the active platform summary store is configured.",
                },
            )
        else:
            raise HTTPException(
                status_code=500,
                detail={"message": "Failed to list dashboard summaries.", "error": error_msg},
            )
    return {"datasource": datasource.value, "summaries": items}


@router.get("/summaries/{datasource}/{table_name}")
def dashboard_get_summary(
    datasource: DatasourceType, 
    table_name: str,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    env = get_settings().environment.value
    try:
        item = get_summary_store().get_summary(env, datasource.value, table_name)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"message": "Failed to load dashboard summary.", "error": str(e)},
        )
    if not item:
        raise HTTPException(status_code=404, detail="Summary not found.")

    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store

        cid = item.get("connection_id")
        conn_name = None
        if cid:
            conn = get_connections_store().get_connection(datasource.value, cid)
            if conn:
                conn_name = conn.get("connection_name") or cid

        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, conn_name, table_name
        ):
            raise HTTPException(status_code=403, detail="Access denied to this table summary.")

    return {"datasource": datasource.value, "summary": item}


@router.get("/rule-trends")
def dashboard_rule_trends(
    background_tasks: BackgroundTasks,
    days: int = Query(7, ge=1, le=90),
    connection_id: str | None = Query(None),
    connection_ids: Optional[List[str]] = Query(
        None,
        description="Optional multi-connection scope (preferred for dashboard widgets).",
    ),
    bypass_snapshot: bool = Query(
        False,
        description="If true, skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Global rule pass/fail trends — snapshot-first (Phase 2 — widget 3), then live on miss/stale.

    Legacy callers may still pass ``connection_id``; dashboard widgets prefer ``connection_ids``.
    """
    t0 = time.perf_counter()
    try:
        env = get_settings().environment.value
    except Exception:
        env = "DEV"

    conn_param = _rule_trends_connection_param(connection_ids, connection_id, current_user)
    scope_key = _rule_trends_scope_key(conn_param)
    uid = current_user.user_id

    read_mode = "live"
    snapshot_age_ms: float | None = None
    snap_version = 1
    ttl_sec = get_snapshot_repository().default_rule_trends_ttl_sec

    if not bypass_snapshot:
        try:
            snap = get_snapshot_repository().get_rule_trends_snapshot(uid, scope_key, days)
            if snap and get_snapshot_repository().is_rule_trends_snapshot_fresh(snap, ttl_sec=ttl_sec):
                payload = dict(snap.get("payload") or {})
                read_mode = "snapshot"
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_widget_perf(
                    logger,
                    widget="rule-trends",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    user_id=uid,
                    scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    snapshot_age_ms=snapshot_age_ms,
                    days=days,
                )
                payload["_meta"] = build_widget_serving_meta(
                    read_mode=read_mode,
                    snapshot_version=snap_version,
                    snapshot_age_ms=snapshot_age_ms,
                    connection_scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    updated_at=doc_updated,
                )
                return payload
        except Exception as e:
            logger.warning("[DASHBOARD RULE_TRENDS] snapshot read failed, falling back to live: %s", e)

    try:
        payload = _build_rule_trends_payload(conn_param, days)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"message": "Failed to load global rule trends.", "error": str(e)},
        ) from e

    background_tasks.add_task(
        get_snapshot_repository().materialize_rule_trends_snapshot,
        uid,
        scope_key,
        days,
        env,
        dict(payload),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log_widget_perf(
        logger,
        widget="rule-trends",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
        days=days,
    )
    out = dict(payload)
    out["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=scope_key,
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    return out


@router.get("/recent-failures")
def dashboard_recent_failures(
    limit: int = Query(20, ge=1, le=100),
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    _assert_connection_scope(current_user, connection_id)
    from app.services.results_store import get_latest_failures
    try:
        from app.services.config_store import enrich_rule_metadata
        conn_param: str | list[str] | None = connection_id
        if not conn_param:
            scoped = _dashboard_query_connection_ids(None) or []
            if len(scoped) == 1:
                conn_param = scoped[0]
            elif scoped:
                conn_param = scoped
        failures = get_latest_failures(limit=limit, connection_id=conn_param)

        failures = enrich_rule_metadata(failures)

        if not RbacScopeService.is_super_admin(current_user):
            allowed_rows = []
            for f in failures:
                ds = str(f.get("datasource") or "")
                tn = str(f.get("table_name") or "")
                cid = f.get("connection_id") or connection_id
                cname = None
                if cid and ds:
                    c = get_connections_store().get_connection(ds, cid)
                    cname = (c.get("connection_name") or "").strip() if c else None
                if RbacScopeService.table_allowed(current_user, ds, cid, cname, tn):
                    allowed_rows.append(f)
            failures = allowed_rows

        out = []
        for i, f in enumerate(failures):
            item = dict(f)
            item["downstream_impact_count"] = 0
            
            # Simple heuristic: only compute lineage for Databricks to avoid N+1 across systems for now
            if i < 5 and f.get("datasource") == "databricks":
                try:
                    from app.services.lineage_service import LineageService
                    # Use the same connection_id if available
                    cid = f.get("connection_id") or connection_id
                    if cid:
                        service = LineageService("databricks", cid)
                        item["downstream_impact_count"] = service.get_downstream_impact_count(f.get("table_name"))
                except Exception:
                    pass
            
            out.append(item)
            
        return out
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Dashboard recent failures failed: {e}")
        return []


@router.get("/init")
def dashboard_init(
    days: int = Query(7),
    connection_ids: Optional[List[str]] = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    ULTRA-DEFENSIVE Dashboard Initialization.
    Guaranteed to never return 500. Returns fallback data on failure.
    """
    import logging
    import time
    import traceback
    from datetime import datetime, timezone
    
    logger = logging.getLogger(__name__)
    req_id = f"{current_user.username}-{int(time.time())}"
    env = "DEV"
    try:
        from app.core.config import get_settings
        env = get_settings().environment.value
    except: pass

    # --- FALLBACK RESPONSE ---
    fallback_resp = {
        "id": req_id,
        "summary": {
            "total_tables": 0,
            "total_rules": 0,
            "avg_dq_score": 100.0,
            "total_fail_count_24h": 0,
            "total_anomalies_open": 0,
            "total_fail_count_7d": 0
        },
        "incidents": [],
        "apps": [],
        "top_risks": [],
        "active_scope": None,
        "failures": [],
        "trends": [],
        "anomalies": {"active_alerts_count": 0, "last_24h_alerts": []},
        "assets": [],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dq_health": 100.0,
        "active_incidents": 0,
        "impacted_apps": 0,
        "high_risk_assets": [],
        "rule_trends": []
    }

    try:
        # 1. Scope Determination (Harden with safe parsing)
        active_ids = []
        if connection_ids:
            try:
                for c in connection_ids:
                    if not c: continue
                    if "," in c:
                        active_ids.extend([item.strip() for item in c.split(",") if item.strip()])
                    else:
                        if c.strip():
                            active_ids.append(c.strip())
            except Exception as scope_err:
                logger.warning(f" [DASHBOARD INIT] Scope parsing failed: {scope_err}")
        
        if not active_ids:
            try:
                if RbacScopeService.is_super_admin(current_user):
                    active_ids = None
                else:
                    active_ids = RbacScopeService.get_allowed_connections(current_user)
            except Exception as rbac_err:
                logger.warning(f" [DASHBOARD INIT] RBAC lookup failed: {rbac_err}")
                active_ids = []

        # 2. Sequential Fetch with Internal Guards
        from app.services.results_store import get_latest_failures, get_global_rule_trends, get_total_failures_window
        from app.services.config_store import enrich_rule_metadata

        # Metrics
        metrics = {}
        try:
            metrics = get_summary_store().get_global_metrics(env, connection_id=active_ids) or {}
            metrics["total_fail_count_7d"] = get_total_failures_window(days=7, connection_id=active_ids) or 0
        except Exception as met_err:
            logger.error(f" [DASHBOARD INIT] Metrics fetch failed: {met_err}")
            metrics = fallback_resp["summary"]

        # Failures & Trends
        failures, enriched_failures, trends = [], [], []
        try:
            failures = get_latest_failures(limit=25, connection_id=active_ids) or []
            enriched_failures = enrich_rule_metadata(failures) or []
            trends = get_global_rule_trends(days=days, connection_id=active_ids) or []
        except Exception as fail_err:
            logger.error(f" [DASHBOARD INIT] Failures/Trends fetch failed: {fail_err}")

        # Anomalies
        alerts_24h = []
        try:
            from app.services.platform.store_factory import get_anomaly_observations_store
            obs_store = get_anomaly_observations_store()
            for ds in ["snowflake", "databricks", "bigquery"]:
                try:
                    ds_obs = obs_store.fetch_latest_observations_batch(ds, days=1)
                    if isinstance(ds_obs, dict):
                        for _, obs in ds_obs.items():
                            if isinstance(obs, dict) and obs.get("status") == "ALERT":
                                alerts_24h.append(obs)
                except: continue
        except Exception as obs_err:
            logger.warning(f" [DASHBOARD INIT] Anomaly fetch failed: {obs_err}")
        
        # Assets (Top 10 Summaries)
        all_summaries = []
        try:
            for ds in ["snowflake", "databricks", "bigquery"]:
                try:
                    res = get_summary_store().list_summaries(env, ds, limit=20, connection_id=active_ids)
                    if res: all_summaries.extend(res)
                except: continue
                
            if active_ids is not None: # Not SuperAdmin
                all_summaries = [s for s in all_summaries if isinstance(s, dict) and RbacScopeService.table_allowed(
                    current_user, s.get("datasource", ""), s.get("connection_id"), None, s.get("table_name", "")
                )]
            all_summaries.sort(key=lambda x: (x.get("fail_count_24h") or 0) if isinstance(x, dict) else 0, reverse=True)
        except Exception as asset_err:
            logger.error(f" [DASHBOARD INIT] Assets fetch failed: {asset_err}")

        # Incidents & Apps
        incidents, apps = [], []
        try:
            all_scope_incidents = get_incident_repository().list_incidents(connection_id=active_ids) or []
            incidents = [
                i for i in all_scope_incidents
                if getattr(i, "status", None) not in [IncidentStatus.RESOLVED, IncidentStatus.CLOSED, "RESOLVED", "CLOSED"]
            ]
            apps = get_app_repository().list_apps(connection_id=active_ids) or []
        except Exception as store_err:
            logger.warning(f" [DASHBOARD INIT] Incident/App store fetch failed: {store_err}")

        # 3. Final Construction (Safe Mapping)
        try:
            def _safe_dump(obj):
                if hasattr(obj, "model_dump"): return obj.model_dump(mode="json")
                if hasattr(obj, "to_dict"): return obj.to_dict()
                return str(obj)

            resp = {
                "id": req_id,
                "summary": metrics,
                "incidents": [_safe_dump(i) for i in incidents],
                "apps": [_safe_dump(a) for a in apps],
                "top_risks": sorted([_safe_dump(a) for a in apps], key=lambda a: a.get("risk_score", 0) or 0, reverse=True)[:5],
                "active_scope": active_ids,
                "failures": enriched_failures,
                "trends": trends,
                "anomalies": {
                    "active_alerts_count": len(alerts_24h), 
                    "last_24h_alerts": [
                        {**a, "execution_ts": a.get("execution_ts").isoformat() if isinstance(a.get("execution_ts"), datetime) else str(a.get("execution_ts")),
                         "observation_id": str(a.get("observation_id")) if a.get("observation_id") else None} 
                        for a in alerts_24h[:10]
                    ]
                },
                "assets": all_summaries[:10],
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "dq_health": metrics.get("avg_dq_score", 100.0),
                "active_incidents": len(incidents),
                "impacted_apps": len([a for a in apps if (a.risk_score or 0) > 0.7]) if hasattr(apps[0] if apps else None, 'risk_score') else 0,
                "high_risk_assets": all_summaries[:5],
                "rule_trends": trends
            }
            logger.info(f" [DASHBOARD INIT] SUCCESS | assets={len(all_summaries)} | incidents={len(incidents)}")
            return resp
        except Exception as build_err:
            logger.error(f" [DASHBOARD INIT] Response assembly failed: {build_err}\n{traceback.format_exc()}")
            return fallback_resp

    except Exception as e:
        logger.error(f" [DASHBOARD INIT] UNEXPECTED CRITICAL: {e}\n{traceback.format_exc()}")
        return fallback_resp


@router.get("/governance")
def dashboard_governance(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None, description="Connection IDs"),
    mode: str = Query("monitored"),
    failure_hours: int = Query(
        24,
        ge=1,
        le=2160,
        description="Include tables whose latest summary shows failures within this window",
    ),
    bypass_snapshot: bool = Query(
        False,
        description="If true, skip widget snapshot read (ops/debug). Still materializes after live compute.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Governance hub — ``results.table_summaries`` only (no table_runs / rule_results joins).

    Read path: in-memory cache (60s) → ``snapshots.widget_snapshots`` (60s) → live summaries.
    """
    from app.services.dashboard.governance_serving import (
        build_governance_hub_payload,
        governance_cache_get,
        governance_cache_set,
    )

    env = get_settings().environment.value
    t0 = time.perf_counter()

    active_ids: list[str] | None = []
    if connection_ids:
        for c in connection_ids:
            if "," in c:
                active_ids.extend([item.strip() for item in c.split(",") if item.strip()])
            elif c.strip():
                active_ids.append(c.strip())

    if not active_ids:
        if RbacScopeService.is_super_admin(current_user):
            active_ids = None
        else:
            active_ids = RbacScopeService.get_allowed_connections(current_user)
            if not active_ids:
                return {
                    "assets": [],
                    "summary": {
                        "fail_count_1d": 0,
                        "fail_count_7d": 0,
                        "fail_count_30d": 0,
                        "active_incidents_count": 0,
                        "total_tables": 0,
                        "monitored_tables": 0,
                    },
                    "scope": {"applied_connection_ids": []},
                }

    active_ids = _dashboard_query_connection_ids(active_ids)
    cache_scope = ",".join(sorted(active_ids)) if active_ids else "all"
    cache_key = f"{current_user.user_id}:{mode}:{cache_scope}:{failure_hours}"
    cached = governance_cache_get(cache_key)
    if cached is not None:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "[GOVERNANCE] memory cache hit scope=%s mode=%s elapsed_ms=%.0f",
            cache_scope,
            mode,
            elapsed_ms,
        )
        out = dict(cached)
        out["_meta"] = {
            "read_mode": "memory_cache",
            "elapsed_ms": round(elapsed_ms, 1),
            "delta_queries": 0,
            "ttl_seconds": 60,
        }
        return out

    snapshots = get_snapshot_repository()
    scope_key = snapshots.kpi_connection_scope_key(active_ids)
    uid = current_user.user_id
    snapshot_cid = active_ids[0] if active_ids and len(active_ids) == 1 else None
    ttl_sec = int(getattr(snapshots, "default_governance_ttl_sec", 60))
    read_mode = "live"
    snapshot_age_ms: float | None = None
    snap_version = 1

    if not bypass_snapshot and hasattr(snapshots, "get_governance_snapshot"):
        try:
            snap = snapshots.get_governance_snapshot(
                uid,
                scope_key,
                mode,
                failure_hours,
                connection_id=snapshot_cid,
            )
            is_fresh_fn = getattr(snapshots, "is_governance_snapshot_fresh", None)
            if snap and is_fresh_fn and is_fresh_fn(snap, ttl_sec=ttl_sec):
                payload = dict(snap.get("payload") or {})
                read_mode = "snapshot"
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_widget_perf(
                    logger,
                    widget="governance",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    user_id=uid,
                    scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    snapshot_age_ms=snapshot_age_ms,
                )
                payload["_meta"] = build_widget_serving_meta(
                    read_mode=read_mode,
                    snapshot_version=snap_version,
                    snapshot_age_ms=snapshot_age_ms,
                    connection_scope_key=scope_key,
                    ttl_seconds=ttl_sec,
                    updated_at=doc_updated,
                )
                payload["_meta"]["elapsed_ms"] = round(elapsed_ms, 1)
                payload["_meta"]["delta_queries"] = 0
                governance_cache_set(cache_key, payload)
                return payload
        except Exception as snap_err:
            logger.warning("[GOVERNANCE] snapshot read failed, falling back to live: %s", snap_err)

    query_metrics: dict[str, int] = {"delta_queries": 0}
    try:
        response = build_governance_hub_payload(
            env=env,
            active_ids=active_ids,
            mode=mode,
            failure_hours=failure_hours,
            current_user=current_user,
            query_metrics=query_metrics,
        )
    except Exception as e:
        logger.error("[GOVERNANCE] CRITICAL FAILURE: %s\n%s", e, traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e)) from e

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    build_meta = dict(response.pop("_build_meta", {}))
    delta_q = int(build_meta.get("delta_queries") or query_metrics.get("delta_queries") or 0)
    logger.info(
        "[GOVERNANCE] live built assets=%s mode=%s delta_queries=%s elapsed_ms=%.0f",
        len(response.get("assets") or []),
        mode,
        delta_q,
        elapsed_ms,
    )
    log_widget_perf(
        logger,
        widget="governance",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
    )
    response["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=scope_key,
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    response["_meta"]["elapsed_ms"] = round(elapsed_ms, 1)
    response["_meta"]["delta_queries"] = delta_q
    response["_meta"]["source"] = "table_summaries"

    governance_cache_set(cache_key, response)
    if hasattr(snapshots, "materialize_governance_snapshot"):
        background_tasks.add_task(
            snapshots.materialize_governance_snapshot,
            uid,
            scope_key,
            mode,
            failure_hours,
            env,
            dict(response),
            connection_id=snapshot_cid,
        )
    return response


@router.post("/governance/warm-assets")
async def governance_warm_assets(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None),
    mode: str = Query("monitored", description="monitored = failure tables only; all = every summary"),
    limit: int = Query(200, ge=1, le=500),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Pre-materialize drilldown snapshots + per-table lineage + business-tab Redis for governance assets.

    Runs in a **background task** with bounded parallelism (``GOVERNANCE_WARMUP_MAX_CONCURRENT``).
    Requires ``REDIS_ENABLED=true`` for millisecond tab reads after warmup completes.
    """
    from app.services.dashboard.governance_asset_warmup import list_failure_assets, run_governance_warmup_background
    from app.services.rbac_scope_service import RbacScopeService

    scoped: list[str] | None = None
    if connection_ids:
        scoped = []
        for c in connection_ids:
            if "," in c:
                scoped.extend([item.strip() for item in c.split(",") if item.strip()])
            elif c.strip():
                scoped.append(c.strip())
    if not RbacScopeService.is_super_admin(current_user):
        allowed = RbacScopeService.get_allowed_connections(current_user) or []
        if scoped:
            scoped = [cid for cid in scoped if cid in allowed]
        else:
            scoped = allowed

    preview = list_failure_assets(connection_ids=scoped, mode=mode, limit=limit)
    background_tasks.add_task(
        run_governance_warmup_background,
        connection_ids=scoped,
        mode=mode,
        limit=limit,
    )
    settings = get_settings()
    return {
        "status": "accepted",
        "queued": len(preview),
        "mode": mode,
        "redis_enabled": bool(settings.redis_enabled),
        "max_concurrent": int(settings.governance_warmup_max_concurrent or 3),
        "message": (
            f"Drilldown warmup started in background (max {int(settings.governance_warmup_max_concurrent or 3)} concurrent). "
            "Preloads Summary/Rules/History only — lineage loads on user action."
        ),
        "assets": [
            {
                "datasource": r.datasource,
                "table_name": r.table_name,
                "connection_id": r.connection_id,
            }
            for r in preview[:20]
        ],
    }


@router.post("/rebuild-summaries")
async def dashboard_rebuild_summaries(
    connection_id: str = Query(...),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Repair/Rebuild the table_summaries collection from SQL history.
    """
    if not RbacScopeService.is_super_admin(current_user):
        raise HTTPException(status_code=403, detail="Only super admins can trigger a summary rebuild.")
    
    from app.services.platform.summary_service import rebuild_table_summaries
    return rebuild_table_summaries(connection_id)


def _build_executive_overview_payload(active_ids: list[str] | None) -> dict[str, Any]:
    """Live aggregate for executive dashboard (snapshot materialization + live path)."""
    from app.services.team_service import team_service
    from app.services.sre_metrics_service import sre_metrics_service

    if active_ids == []:
        return {
            "apps_at_risk": [],
            "critical_teams": [],
            "top_domains": [],
            "kpis": {},
            "scope": {"applied_connection_ids": []},
        }

    apps = get_app_repository().list_apps(connection_id=active_ids)
    incidents = get_incident_repository().list_incidents(connection_id=active_ids, time_range="7d", limit=500)
    teams = get_team_repository().list_teams()

    apps_sorted = sorted(apps, key=lambda a: ((a.health_score or 100), -(a.risk_score or 0)))
    apps_at_risk = [a.model_dump(mode="json") for a in apps_sorted[:10]]

    critical_teams = []
    for t in teams:
        try:
            if active_ids is not None and getattr(t, "connection_id", None) not in (active_ids or []):
                continue
            metrics = team_service.compute_team_metrics(t.team_id)
            if getattr(metrics, "workload_state", "HEALTHY") in {"LOADED", "OVERLOADED"}:
                critical_teams.append({**t.model_dump(mode="json"), "metrics": metrics.model_dump(mode="json")})
        except Exception:
            continue
    critical_teams = sorted(
        critical_teams,
        key=lambda x: (
            0 if x.get("metrics", {}).get("workload_state") == "OVERLOADED" else 1,
            -(x.get("metrics", {}).get("workload_score") or 0),
        ),
    )[:10]

    domains: dict[str, int] = {}
    for inc in incidents:
        key = (
            getattr(inc, "app_name", None)
            or getattr(inc, "app_id", None)
            or getattr(inc, "datasource", None)
            or "unknown"
        ).strip()
        domains[key] = domains.get(key, 0) + 1
    top_domains = [{"domain": k, "count": v} for k, v in sorted(domains.items(), key=lambda kv: kv[1], reverse=True)[:10]]

    sre = sre_metrics_service.get_rollup(
        scope="global",
        scope_id=None,
        window="7d",
        connection_ids=active_ids if isinstance(active_ids, list) else None,
        force_recompute=False,
    )

    active_open = [i for i in incidents if str(getattr(i, "status", "")).upper() not in {"RESOLVED", "CLOSED"}]
    p1 = [i for i in active_open if str(getattr(i, "severity", "")).upper() == "P1"]
    breached = [i for i in active_open if str(getattr(i, "sla_status", "")).upper() == "BREACHED"]

    return {
        "apps_at_risk": apps_at_risk,
        "critical_teams": critical_teams,
        "top_domains": top_domains,
        "kpis": {
            "avg_mttr_minutes": sre.avg_mttr_minutes,
            "avg_mtta_minutes": sre.avg_mtta_minutes,
            "sla_compliance_pct": sre.sla_compliance_pct,
            "active_incidents": len(active_open),
            "active_p1": len(p1),
            "sla_breached": len(breached),
        },
        "scope": {"applied_connection_ids": active_ids},
    }


@router.get("/asset-summary/{datasource}/{table_name}")
async def dashboard_asset_governance_summary(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(
        False,
        description="Skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    stale_while_revalidate: bool = Query(
        True,
        description="If true, return an expired snapshot immediately while refreshing in the background.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Legacy full drilldown payload. Prefer split ``/asset-drill/*`` endpoints for smaller responses.
    """
    if connection_id:
        _assert_connection_scope(current_user, connection_id)
    out = await resolve_asset_drilldown_full_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        background_tasks=background_tasks,
        user_id=current_user.user_id,
    )
    if isinstance(out.get("_meta"), dict):
        out["_meta"]["endpoint"] = "asset-summary"
    return out


async def _asset_drill_tab_response(
    *,
    slice_fn: Any,
    tab: str,
    endpoint: str,
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    bypass_snapshot: bool,
    stale_while_revalidate: bool,
    current_user: User,
) -> dict[str, Any]:
    if connection_id:
        _assert_connection_scope(current_user, connection_id)
    t0 = time.perf_counter()
    full = await resolve_asset_drilldown_full_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        background_tasks=background_tasks,
        user_id=current_user.user_id,
    )
    meta = full.get("_meta") if isinstance(full.get("_meta"), dict) else {}
    body = slice_fn(full)
    out = _attach_slice_meta(body, full_meta=meta, endpoint=endpoint, tab=tab)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log_drilldown_perf(
        logger,
        endpoint=endpoint,
        read_mode=str(meta.get("read_mode") or "unknown"),
        duration_ms=elapsed_ms,
        snapshot_version=int(meta.get("snapshot_version") or 1),
        ttl_seconds=int(meta.get("ttl_seconds") or get_snapshot_repository().default_drilldown_ttl_sec),
        user_id=current_user.user_id,
        datasource=datasource,
        table_name=table_name,
        snapshot_age_ms=meta.get("snapshot_age_ms"),
        tab=tab,
        cache_hit=bool(meta.get("cache_hit")),
    )
    return out


@router.get("/asset-drill/header/{datasource}/{table_name}")
async def asset_drill_header(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(False),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await _asset_drill_tab_response(
        slice_fn=slice_asset_header,
        tab="header",
        endpoint="asset-drill-header",
        background_tasks=background_tasks,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        current_user=current_user,
    )


@router.get("/asset-drill/summary/{datasource}/{table_name}")
async def asset_drill_summary(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(False),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await _asset_drill_tab_response(
        slice_fn=slice_asset_summary,
        tab="summary",
        endpoint="asset-drill-summary",
        background_tasks=background_tasks,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        current_user=current_user,
    )


@router.get("/asset-drill/rules/{datasource}/{table_name}")
async def asset_drill_rules(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(False),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await _asset_drill_tab_response(
        slice_fn=slice_asset_rules,
        tab="rules",
        endpoint="asset-drill-rules",
        background_tasks=background_tasks,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        current_user=current_user,
    )


@router.get("/asset-drill/history/{datasource}/{table_name}")
async def asset_drill_history(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(False),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await _asset_drill_tab_response(
        slice_fn=slice_asset_history,
        tab="history",
        endpoint="asset-drill-history",
        background_tasks=background_tasks,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        current_user=current_user,
    )


@router.get("/asset-drill/execution/{datasource}/{table_name}")
def asset_drill_execution(
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """DQ execution details: last run, schedule, failures, duration, trend (Delta-backed)."""
    if connection_id:
        _assert_connection_scope(current_user, connection_id)
    from app.services.dashboard.execution_details_serving import resolve_table_execution_details

    return resolve_table_execution_details(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )


@router.get("/assets/{datasource}/{table_name}/bundle")
async def asset_drill_bundle(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Single read-model payload for drilldown UI (Phase 6).

    Returns full drilldown blob + slices + freshness meta — one round-trip for Summary/Rules/History/Execution.
    Lineage full graph remains on ``/kpi/lineage``; bundle includes ``lineage_preview`` when cached.
    """
    if connection_id:
        _assert_connection_scope(current_user, connection_id)
    full = await resolve_asset_drilldown_full_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=False,
        stale_while_revalidate=stale_while_revalidate,
        background_tasks=background_tasks,
        user_id=current_user.user_id,
    )
    meta = full.get("_meta") if isinstance(full.get("_meta"), dict) else {}
    return {
        "header": slice_asset_header(full),
        "summary": slice_asset_summary(full),
        "rules": slice_asset_rules(full),
        "history": slice_asset_history(full),
        "metrics": slice_asset_metrics(full),
        "execution": slice_asset_execution(full),
        "lineage_preview": slice_asset_lineage_preview(full),
        "_meta": {**meta, "endpoint": "asset-bundle", "tab": "bundle"},
    }


@router.get("/asset-drill/metrics/{datasource}/{table_name}")
async def asset_drill_metrics(
    background_tasks: BackgroundTasks,
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    bypass_snapshot: bool = Query(False),
    stale_while_revalidate: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await _asset_drill_tab_response(
        slice_fn=slice_asset_metrics,
        tab="metrics",
        endpoint="asset-drill-metrics",
        background_tasks=background_tasks,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        bypass_snapshot=bypass_snapshot,
        stale_while_revalidate=stale_while_revalidate,
        current_user=current_user,
    )


@router.get("/executive")
def dashboard_executive_overview(
    background_tasks: BackgroundTasks,
    connection_ids: Optional[List[str]] = Query(None),
    bypass_snapshot: bool = Query(
        False,
        description="Skip Firestore snapshot read (ops/debug). Still materializes after live compute.",
    ),
    stale_while_revalidate: bool = Query(
        True,
        description="If true, return an expired snapshot while recomputing in the background.",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Executive/business mode payload: snapshot-first with live fallback."""
    t0 = time.perf_counter()
    env = get_settings().environment.value
    active_ids: list[str] | None = []
    if connection_ids:
        active_ids = []
        for c in connection_ids:
            if "," in c:
                active_ids.extend([item.strip() for item in c.split(",") if item.strip()])
            elif c.strip():
                active_ids.append(c.strip())
    if not active_ids:
        active_ids = None if RbacScopeService.is_super_admin(current_user) else (RbacScopeService.get_allowed_connections(current_user) or [])
    if active_ids == [] and not RbacScopeService.is_super_admin(current_user):
        return {"apps_at_risk": [], "critical_teams": [], "top_domains": [], "kpis": {}, "scope": {"applied_connection_ids": []}}

    for cid in active_ids or []:
        _assert_connection_scope(current_user, cid)

    scope_key = get_snapshot_repository().kpi_connection_scope_key(active_ids)
    uid = current_user.user_id
    ttl_sec = get_snapshot_repository().default_executive_ttl_sec
    read_mode = "live"
    snap_version = 1
    snapshot_age_ms: float | None = None
    doc_updated = ""

    if not bypass_snapshot:
        try:
            snap = get_snapshot_repository().get_executive_snapshot(uid, scope_key)
            if snap:
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                if get_snapshot_repository().is_executive_snapshot_fresh(snap, ttl_sec=ttl_sec):
                    payload = dict(snap.get("payload") or {})
                    read_mode = "snapshot"
                    payload["_meta"] = build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=scope_key,
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    )
                    payload["_meta"]["widget"] = "executive"
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    log_widget_perf(
                        logger,
                        widget="executive",
                        read_mode=read_mode,
                        duration_ms=elapsed_ms,
                        snapshot_version=snap_version,
                        user_id=uid,
                        scope_key=scope_key,
                        ttl_seconds=ttl_sec,
                        snapshot_age_ms=snapshot_age_ms,
                    )
                    return payload
                if stale_while_revalidate:
                    payload = dict(snap.get("payload") or {})
                    read_mode = "stale"
                    payload["_meta"] = build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=scope_key,
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    )
                    payload["_meta"]["widget"] = "executive"
                    payload["_meta"]["stale_while_revalidate"] = True

                    def _exec_refresh() -> None:
                        try:
                            live = _build_executive_overview_payload(active_ids)
                            get_snapshot_repository().materialize_executive_snapshot(uid, scope_key, env, dict(live))
                        except Exception as e:
                            logger.warning("[executive] snapshot refresh failed: %s", e)

                    background_tasks.add_task(_exec_refresh)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    log_widget_perf(
                        logger,
                        widget="executive",
                        read_mode=read_mode,
                        duration_ms=elapsed_ms,
                        snapshot_version=snap_version,
                        user_id=uid,
                        scope_key=scope_key,
                        ttl_seconds=ttl_sec,
                        snapshot_age_ms=snapshot_age_ms,
                        swr=True,
                    )
                    return payload
        except Exception as e:
            logger.warning("[executive] snapshot read failed, falling back to live: %s", e)

    payload = _build_executive_overview_payload(active_ids)
    background_tasks.add_task(get_snapshot_repository().materialize_executive_snapshot, uid, scope_key, env, dict(payload))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    read_mode = "live"
    out = dict(payload)
    out["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=scope_key,
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    out["_meta"]["widget"] = "executive"
    log_widget_perf(
        logger,
        widget="executive",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        user_id=uid,
        scope_key=scope_key,
        ttl_seconds=ttl_sec,
        snapshot_age_ms=snapshot_age_ms,
    )
    return out


@router.get("/war-room")
def dashboard_war_room(
    connection_ids: Optional[List[str]] = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Major Incident (War Room) mode payload."""
    active_ids: list[str] | None = []
    if connection_ids:
        active_ids = []
        for c in connection_ids:
            if "," in c:
                active_ids.extend([item.strip() for item in c.split(",") if item.strip()])
            elif c.strip():
                active_ids.append(c.strip())
    if not active_ids:
        active_ids = None if RbacScopeService.is_super_admin(current_user) else (RbacScopeService.get_allowed_connections(current_user) or [])
    if active_ids == [] and not RbacScopeService.is_super_admin(current_user):
        return {"major_incident": False, "p1_incidents": [], "affected_apps": [], "scope": {"applied_connection_ids": []}}

    incidents = get_incident_repository().list_incidents(connection_id=active_ids, time_range="24h", limit=500)
    active_open = [i for i in incidents if str(getattr(i, "status", "")).upper() not in {"RESOLVED", "CLOSED"}]
    p1 = [i for i in active_open if str(getattr(i, "severity", "")).upper() == "P1"]
    breached = [i for i in active_open if str(getattr(i, "sla_status", "")).upper() == "BREACHED"]

    # Major incident trigger: multiple P1 or widespread SLA breaches
    major = len(p1) >= 2 or len(breached) >= 5

    affected_apps = sorted({(getattr(i, "app_name", None) or getattr(i, "app_id", None) or "Unmapped") for i in p1}, key=str.lower)
    return {
        "major_incident": major,
        "p1_incidents": [i.model_dump(mode="json") for i in sorted(p1, key=lambda x: (x.created_at.timestamp() if x.created_at else 0), reverse=True)[:50]],
        "sla_breached_count": len(breached),
        "affected_apps": affected_apps,
        "scope": {"applied_connection_ids": active_ids},
    }
