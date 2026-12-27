from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.core.config import get_settings
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.catalog.catalog_scanner_service import (
    run_catalog_scan,
    run_catalog_scan_background,
)
from app.services.catalog.connection_scope_filter import (
    is_table_in_connection_scope,
    table_fqn_from_row,
    workspace_native_requires_scope,
)
from app.services.catalog.rbac_filter import filter_catalog_rows_for_user
from app.services.platform.catalog_stores import get_catalog_inventory_store, get_catalog_scan_run_store
from app.services.platform.store_factory import get_config_store, get_connections_store
from app.services.rbac_scope_service import RbacScopeService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/catalog", tags=["catalog"])

inventory_store = get_catalog_inventory_store()
scan_run_store = get_catalog_scan_run_store()


def _connection_meta(datasource: str, connection_id: str) -> tuple[dict[str, Any] | None, str | None]:
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        return None, None
    name = (conn.get("connection_name") or "").strip() or None
    return conn, name


def _require_connection_access(
    user: User,
    datasource: str,
    connection_id: str,
    conn_name: str | None,
) -> None:
    if RbacScopeService.is_super_admin(user):
        return
    if not RbacScopeService.connection_allowed(user, datasource, connection_id, conn_name):
        raise HTTPException(status_code=403, detail="Access denied to this connection.")


def _config_table_names_for_connection(
    env: str,
    datasource: str,
    connection_id: str,
    user: User,
    conn_name: str | None,
    conn: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Lightweight configured tables not necessarily in inventory."""
    try:
        items = get_config_store().list_tables(env, datasource)
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for item in items:
        tname = str(item.get("table_name") or "").strip()
        if not tname:
            continue
        cfg = item.get("config_json") if isinstance(item.get("config_json"), dict) else {}
        cid = cfg.get("connection_id")
        cid_str = str(cid).strip() if cid else ""
        if cid_str and cid_str != connection_id:
            continue
        if not cid_str:
            continue
        if conn and not is_table_in_connection_scope(tname, conn):
            continue
        if not RbacScopeService.is_super_admin(user) and not RbacScopeService.table_allowed(
            user, datasource, connection_id, conn_name, tname
        ):
            continue
        parts = tname.split(".")
        if len(parts) >= 3:
            db, sch, leaf = parts[0], parts[1], parts[-1]
        elif len(parts) == 2:
            db, sch, leaf = "default", parts[0], parts[1]
        else:
            db, sch, leaf = "default", "default", parts[0]
        out.append(
            {
                "qualified_name": tname,
                "database": db,
                "schema": sch,
                "table_name": leaf,
                "table_type": "TABLE",
                "source": "config",
                "is_active": True,
            }
        )
    return out


def _merge_inventory_and_config(
    inventory: list[dict[str, Any]],
    config_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_qn: dict[str, dict[str, Any]] = {}
    for row in inventory:
        qn = row.get("qualified_name") or ""
        if not qn:
            continue
        r = dict(row)
        r["source"] = "inventory"
        by_qn[qn] = r
    for row in config_rows:
        qn = row.get("qualified_name") or ""
        if not qn:
            continue
        if qn in by_qn:
            by_qn[qn]["source"] = "both"
        else:
            by_qn[qn] = row
    return sorted(by_qn.values(), key=lambda x: x.get("qualified_name") or "")


def _live_catalog_rows_for_connection(
    datasource: str,
    connection_id: str,
    conn: dict[str, Any],
    user: User,
    conn_name: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Fallback browse path using saved per-connection credentials."""
    try:
        from app.services.catalog.scoped_discovery_service import discover_tables_for_connection
        from app.services.platform.store_factory import get_secret_store

        creds = get_secret_store().load_secret(datasource, connection_id)
        if not creds:
            return []
        scoped_rows = discover_tables_for_connection(
            datasource,
            creds,
            conn,
            cache_key=f"{datasource}:{connection_id}",
        )
    except Exception as exc:
        logger.warning(
            "Live catalog fallback failed for %s connection %s: %s",
            datasource,
            connection_id,
            exc,
        )
        return []

    rows: list[dict[str, Any]] = []
    for row in scoped_rows:
        qn = table_fqn_from_row(row)
        if not qn:
            continue
        parts = qn.split(".")
        if len(parts) >= 3:
            db, sch, leaf = parts[0], parts[1], parts[-1]
        elif len(parts) == 2:
            db, sch, leaf = "default", parts[0], parts[1]
        else:
            db, sch, leaf = "default", "default", parts[0]
        rows.append(
            {
                "qualified_name": qn,
                "database": db,
                "schema": sch,
                "table_name": leaf,
                "table_type": row.get("table_type") or "TABLE",
                "owner": row.get("owner"),
                "source": "live",
                "is_active": True,
            }
        )
    return filter_catalog_rows_for_user(
        user, datasource, connection_id, conn, conn_name, rows
    )[:limit]


@router.get("/settings")
def catalog_settings() -> dict[str, Any]:
    settings = get_settings()
    return {
        "catalog_read_mode": getattr(settings, "catalog_read_mode", "inventory"),
        "catalog_stale_hours": getattr(settings, "catalog_stale_hours", 24),
    }


@router.get("/connections/{connection_id}/summary")
def get_catalog_summary(
    connection_id: str,
    datasource: str = Query(..., description="snowflake | databricks | bigquery"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    conn, conn_name = _connection_meta(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    _require_connection_access(current_user, datasource, connection_id, conn_name)

    if datasource.lower() == "databricks":
        if workspace_native_requires_scope(conn):
            return {
                "datasource": datasource,
                "connection_id": connection_id,
                "connection_name": conn_name,
                "table_count": 0,
                "inventory_table_count": 0,
                "last_discovered_at": conn.get("catalog_last_discovered_at"),
                "catalog_scan_status": "scope_required",
                "test_status": conn.get("test_status"),
            }
        live_rows = _live_catalog_rows_for_connection(
            datasource, connection_id, conn, current_user, conn_name, 10000
        )
        return {
            "datasource": datasource,
            "connection_id": connection_id,
            "connection_name": conn_name,
            "table_count": len(live_rows),
            "inventory_table_count": conn.get("inventory_table_count", 0),
            "last_discovered_at": conn.get("catalog_last_discovered_at"),
            "catalog_scan_status": conn.get("catalog_scan_status") or "live",
            "test_status": conn.get("test_status"),
        }

    try:
        inv_rows = inventory_store.list_by_connection(connection_id, datasource, active_only=True)
    except Exception as exc:
        logger.warning(
            "Catalog summary inventory read failed for %s connection %s: %s",
            datasource,
            connection_id,
            exc,
        )
        inv_rows = []
    filtered_rows = filter_catalog_rows_for_user(
        current_user, datasource, connection_id, conn or {}, conn_name, inv_rows
    )
    filtered_count = len(filtered_rows)
    try:
        summary = inventory_store.get_connection_summary(connection_id, datasource)
    except Exception:
        summary = {}

    return {
        "datasource": datasource,
        "connection_id": connection_id,
        "connection_name": conn_name,
        "table_count": filtered_count,
        "inventory_table_count": summary.get("table_count", 0),
        "last_discovered_at": conn.get("catalog_last_discovered_at")
        or summary.get("last_discovered_at"),
        "catalog_scan_status": conn.get("catalog_scan_status") or "idle",
        "test_status": conn.get("test_status"),
    }


@router.get("/connections/{connection_id}/tables")
def list_catalog_tables(
    connection_id: str,
    datasource: str = Query(...),
    include_configured: bool = Query(True, description="Union tables that have DQ configs"),
    limit: int = Query(5000, ge=1, le=10000),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    conn, conn_name = _connection_meta(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    _require_connection_access(current_user, datasource, connection_id, conn_name)

    env = get_settings().environment.value
    if datasource.lower() == "databricks":
        if workspace_native_requires_scope(conn):
            return {
                "datasource": datasource,
                "connection_id": connection_id,
                "tables": [],
                "count": 0,
                "scope_required": True,
                "access_filtered": not RbacScopeService.is_super_admin(current_user),
                "last_discovered_at": conn.get("catalog_last_discovered_at"),
            }
        try:
            inv_rows = inventory_store.list_by_connection(
                connection_id, datasource, active_only=True, limit=limit
            )
        except Exception as exc:
            logger.warning(
                "Catalog inventory read failed for %s connection %s: %s",
                datasource,
                connection_id,
                exc,
            )
            inv_rows = []
        inv_rows = filter_catalog_rows_for_user(
            current_user, datasource, connection_id, conn or {}, conn_name, inv_rows
        )

        config_rows: list[dict[str, Any]] = []
        if include_configured:
            config_rows = _config_table_names_for_connection(
                env, datasource, connection_id, current_user, conn_name, conn
            )

        tables = _merge_inventory_and_config(inv_rows, config_rows)[:limit]
        if not tables and conn.get("test_status") == "connected":
            tables = _live_catalog_rows_for_connection(
                datasource, connection_id, conn, current_user, conn_name, limit
            )

        return {
            "datasource": datasource,
            "connection_id": connection_id,
            "tables": tables,
            "count": len(tables),
            "access_filtered": not RbacScopeService.is_super_admin(current_user),
            "last_discovered_at": conn.get("catalog_last_discovered_at"),
        }

    try:
        inv_rows = inventory_store.list_by_connection(
            connection_id, datasource, active_only=True, limit=limit
        )
    except Exception as exc:
        logger.warning(
            "Catalog inventory read failed for %s connection %s: %s",
            datasource,
            connection_id,
            exc,
        )
        inv_rows = []
    inv_rows = filter_catalog_rows_for_user(
        current_user, datasource, connection_id, conn or {}, conn_name, inv_rows
    )

    config_rows: list[dict[str, Any]] = []
    if include_configured:
        config_rows = _config_table_names_for_connection(
            env, datasource, connection_id, current_user, conn_name, conn
        )

    tables = _merge_inventory_and_config(inv_rows, config_rows)[:limit]
    if not tables and conn.get("test_status") == "connected":
        tables = _live_catalog_rows_for_connection(
            datasource, connection_id, conn, current_user, conn_name, limit
        )

    return {
        "datasource": datasource,
        "connection_id": connection_id,
        "tables": tables,
        "count": len(tables),
        "access_filtered": not RbacScopeService.is_super_admin(current_user),
        "last_discovered_at": conn.get("catalog_last_discovered_at"),
    }


@router.post("/connections/{connection_id}/refresh")
def refresh_catalog(
    connection_id: str,
    background_tasks: BackgroundTasks,
    datasource: str = Query(...),
    sync_mode: bool = Query(False, description="If true, run scan inline (for tests)"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    conn, conn_name = _connection_meta(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    _require_connection_access(current_user, datasource, connection_id, conn_name)

    if conn.get("test_status") != "connected":
        raise HTTPException(
            status_code=400,
            detail="Connection must be tested successfully before refresh.",
        )

    try:
        get_connections_store().update_catalog_metadata(
            datasource, connection_id, scan_status="running"
        )
    except Exception:
        pass

    if sync_mode:
        result = run_catalog_scan(datasource, connection_id, trigger="manual")
        result["message"] = "Catalog refresh completed."
        return result

    background_tasks.add_task(run_catalog_scan_background, datasource, connection_id, "manual")
    return {
        "message": "Catalog refresh started.",
        "status": "running",
    }


@router.get("/scan-runs/{scan_run_id}")
def get_scan_run(
    scan_run_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    run = scan_run_store.get_run(scan_run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Scan run not found.")
    ds = run.get("datasource") or ""
    cid = run.get("connection_id") or ""
    _, conn_name = _connection_meta(ds, cid)
    _require_connection_access(current_user, ds, cid, conn_name)
    return run
