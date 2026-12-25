import logging

from fastapi import APIRouter, Depends, BackgroundTasks, HTTPException, Query
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.dashboard_lineage_service import lineage_sync_service
from app.services.lineage.lineage_orchestration_service import (
    LineageOrchestrationService,
    UnsupportedLineageError,
)
from typing import Any

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/lineage", tags=["lineage"])


@router.get("/capabilities")
async def list_lineage_capabilities(
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Capability flags per warehouse (table/column/pipeline/dashboard lineage).

    BigQuery never uses Unity Catalog; Databricks may use UC when legacy fallbacks are enabled.
    """
    _ = current_user
    return {"providers": LineageOrchestrationService().list_all_capabilities()}


@router.get("/capabilities/{datasource}")
async def get_lineage_capabilities(
    datasource: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Capability flags for one datasource (UI gating)."""
    _ = current_user
    try:
        return LineageOrchestrationService().get_capabilities(datasource)
    except UnsupportedLineageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/refresh-all")
async def refresh_all_lineage(
    background_tasks: BackgroundTasks,
    datasource: str | None = Query(
        None,
        description="When bigquery/bq, requires connection_id and runs BQ bulk table refresh instead of Lakeview.",
    ),
    connection_id: str | None = Query(None),
    source: str = Query(
        "config",
        description="BigQuery table list source: config (registered tables) or catalog (BQ API discovery).",
    ),
    schema_filter: str | None = Query(None, description="Optional BigQuery dataset id when source=catalog."),
    max_tables: int | None = Query(None, ge=1, le=5000),
    wait: bool = Query(False, description="Run BigQuery bulk refresh synchronously on the request thread."),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
  Triggers global lineage extraction.

  - Default (no datasource): Databricks dashboard / Lakeview scan.
  - ``datasource=bigquery`` + ``connection_id``: bulk per-table lineage for that BQ connection.
    """
    ds = (datasource or "").strip().lower()
    if ds in ("bigquery", "bq"):
        if not connection_id:
            raise HTTPException(
                status_code=400,
                detail="connection_id is required for BigQuery bulk lineage refresh.",
            )
        return await _refresh_bigquery_connection_lineage(
            connection_id=connection_id,
            background_tasks=background_tasks,
            source=source,
            schema_filter=schema_filter,
            max_tables=max_tables,
            wait=wait,
            reason=f"manual_bulk:{current_user.user_id}",
        )

    def _run_global() -> None:
        import asyncio

        asyncio.run(lineage_sync_service.extract_all_lineage(f"manual:{current_user.user_id}"))

    background_tasks.add_task(_run_global)
    return {
        "message": "Global lineage extraction triggered.",
        "status": "started",
        "refresh_mode": "databricks_global",
    }


@router.post("/refresh-connection/{connection_id}")
async def refresh_connection_lineage(
    connection_id: str,
    background_tasks: BackgroundTasks,
    datasource: str = Query("bigquery", description="Warehouse datasource (bigquery supported)."),
    source: str = Query("config", description="config | catalog"),
    schema_filter: str | None = Query(None),
    max_tables: int | None = Query(None, ge=1, le=5000),
    wait: bool = Query(False),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Bulk table lineage refresh for all tables under one integration connection."""
    _ = current_user
    ds = (datasource or "").strip().lower()
    if ds not in ("bigquery", "bq"):
        raise HTTPException(
            status_code=400,
            detail="Only bigquery is supported for connection bulk refresh in this release.",
        )
    return await _refresh_bigquery_connection_lineage(
        connection_id=connection_id,
        background_tasks=background_tasks,
        source=source,
        schema_filter=schema_filter,
        max_tables=max_tables,
        wait=wait,
        reason="api_refresh_connection",
    )


async def _refresh_bigquery_connection_lineage(
    *,
    connection_id: str,
    background_tasks: BackgroundTasks,
    source: str,
    schema_filter: str | None,
    max_tables: int | None,
    wait: bool,
    reason: str,
) -> dict[str, Any]:
    from app.services.dashboard.lineage_refresh_connection_job import (
        execute_bigquery_connection_lineage_refresh,
        resolve_bigquery_connection_tables,
    )
    from app.services.lineage.extractors.bigquery_table_catalog import TableSource

    try:
        LineageOrchestrationService().get_capabilities("bigquery")
    except UnsupportedLineageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    src: TableSource = "catalog" if (source or "").strip().lower() == "catalog" else "config"
    conn = (connection_id or "").strip()
    if not conn:
        raise HTTPException(status_code=400, detail="connection_id is required")

    try:
        preview_tables = resolve_bigquery_connection_tables(
            conn,
            source=src,
            schema_filter=schema_filter,
            max_tables=max_tables,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if wait:

        def _run() -> dict[str, Any]:
            return execute_bigquery_connection_lineage_refresh(
                conn,
                source=src,
                schema_filter=schema_filter,
                max_tables=max_tables,
                reason=f"{reason}_wait",
            ).to_dict()

        import asyncio

        payload = await asyncio.to_thread(_run)
        payload["status"] = "completed"
        payload["message"] = (
            f"Bulk lineage refresh completed for {payload.get('tables_discovered', 0)} table(s)."
        )
        return payload

    def _run_background() -> None:
        execute_bigquery_connection_lineage_refresh(
            conn,
            source=src,
            schema_filter=schema_filter,
            max_tables=max_tables,
            reason=reason,
        )

    background_tasks.add_task(_run_background)
    return {
        "status": "started",
        "refresh_mode": "queued",
        "message": (
            f"Bulk BigQuery lineage refresh started for {len(preview_tables)} table(s). "
            "Poll GET /api/kpi/lineage per table or use wait=true."
        ),
        "datasource": "bigquery",
        "connection_id": conn,
        "source": src,
        "tables_discovered": len(preview_tables),
        "tables_queued": len(preview_tables),
    }


@router.post("/refresh-table/{datasource}/{table_name:path}")
async def refresh_table_lineage(
    datasource: str,
    table_name: str,
    background_tasks: BackgroundTasks,
    connection_id: str | None = Query(None),
    wait: bool = Query(
        False,
        description="When true, run provider extraction on the request thread (dev/small tables).",
    ),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    **Primary** table lineage refresh for all warehouses.

    - **bigquery / bq:** ``LineageOrchestrationService`` → Firestore/Redis snapshot (Dataplex + JOBS).
      Optionally runs business-impact catalog scan. Requires ``connection_id``.
    - **databricks:** Same snapshot path + optional Lakeview dashboard scan.

    ``refresh_mode``: ``pubsub`` | ``queued`` | ``inline`` (when ``wait=true``).
    Prefer this route over deprecated ``POST /lineage/refresh-table-v2/…``.
    """
    _ = current_user
    try:
        caps = LineageOrchestrationService().get_capabilities(datasource)
    except UnsupportedLineageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if not caps.get("table_lineage"):
        raise HTTPException(status_code=400, detail="Table lineage not supported for this datasource")

    from app.services.dashboard.lineage_refresh_job import (
        dispatch_lineage_table_refresh,
        run_lineage_table_refresh_background,
        execute_lineage_refresh_job,
        build_lineage_refresh_job,
    )

    dispatch = dispatch_lineage_table_refresh(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        reason="api_refresh_table",
    )
    if dispatch.refresh_mode == "skipped":
        raise HTTPException(
            status_code=400,
            detail="connection_id is required for table lineage refresh (or enable LINEAGE_REFRESH_ALLOW_BACKGROUND_FALLBACK with Pub/Sub configured).",
        )

    ds_norm = (datasource or "").strip().lower()
    run_dbx_scan = ds_norm == "databricks"
    run_bq_business_scan = ds_norm in ("bigquery", "bq")

    if wait and dispatch.refresh_mode == "queued":
        job = build_lineage_refresh_job(
            datasource=datasource,
            table_name=table_name,
            connection_id=(connection_id or "").strip(),
            reason="api_refresh_table_wait",
        )
        timings = await execute_lineage_refresh_job(job, refresh_correlation_id="api-wait")
        if run_dbx_scan or run_bq_business_scan:
            await lineage_sync_service.refresh_single_table(datasource, table_name, connection_id)
        return {
            "message": f"Table lineage refresh completed for {table_name}.",
            "status": "completed",
            "refresh_mode": "inline",
            "table_name": table_name,
            "datasource": ds_norm,
            "timings_ms": timings,
        }

    if dispatch.refresh_mode == "queued":

        def _run_inline() -> None:
            run_lineage_table_refresh_background(
                datasource=datasource,
                table_name=table_name,
                connection_id=(connection_id or "").strip(),
                reason="api_refresh_table",
                refresh_correlation_id="api-bg",
                run_databricks_dashboard_scan=run_dbx_scan,
                run_bigquery_business_scan=run_bq_business_scan,
            )

        background_tasks.add_task(_run_inline)
    elif dispatch.refresh_mode == "pubsub" and run_dbx_scan:

        def _run_databricks_scan() -> None:
            import asyncio

            try:
                asyncio.run(
                    lineage_sync_service.refresh_single_table(datasource, table_name, connection_id)
                )
            except Exception as e:
                logger.warning("[lineage_refresh] databricks dashboard scan failed: %s", e)

        background_tasks.add_task(_run_databricks_scan)

    mode_messages = {
        "pubsub": "Lineage refresh published to worker queue.",
        "queued": "Lineage refresh running in background (no Pub/Sub). Poll GET /api/kpi/lineage.",
    }
    return {
        "message": mode_messages.get(dispatch.refresh_mode, f"Table lineage refresh started for {table_name}."),
        "status": "started",
        "refresh_mode": dispatch.refresh_mode,
        "message_id": dispatch.message_id,
        "table_name": table_name,
        "datasource": ds_norm,
    }


@router.post("/refresh-columns/{datasource}/{table_name:path}")
async def refresh_column_lineage(
    datasource: str,
    table_name: str,
    background_tasks: BackgroundTasks,
    columns: str = Query(..., description="Comma-separated column names"),
    connection_id: str | None = Query(None),
    wait: bool = Query(False),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Refresh column lineage snapshot for specific columns (BigQuery: Dataplex + jobs fallback)."""
    _ = current_user
    target_cols = [c.strip() for c in columns.split(",") if c.strip()]
    if not target_cols:
        raise HTTPException(status_code=400, detail="columns query parameter is required")
    if not connection_id:
        raise HTTPException(status_code=400, detail="connection_id is required")

    try:
        caps = LineageOrchestrationService().get_capabilities(datasource)
    except UnsupportedLineageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if not caps.get("column_lineage"):
        raise HTTPException(status_code=400, detail="Column lineage not supported for this datasource")

    from app.services.dashboard.column_lineage_refresh_job import (
        ColumnLineageRefreshJob,
        execute_column_lineage_refresh_job,
        normalize_columns_key,
    )
    from app.services.lineage.column_lineage_compute import compute_column_lineage_payload
    from app.core.config import get_settings

    settings = get_settings()
    columns_key = normalize_columns_key(target_cols)
    conn = connection_id.strip()

    if wait:

        def _run() -> dict[str, Any]:
            return compute_column_lineage_payload(
                datasource=datasource,
                connection_id=conn,
                table_name=table_name,
                target_columns=target_cols,
            )

        import asyncio

        payload = await asyncio.to_thread(_run)
        return {
            "status": "completed",
            "refresh_mode": "inline",
            "table_name": table_name,
            "columns_key": columns_key,
            "result": payload,
        }

    job = ColumnLineageRefreshJob(
        datasource=(datasource or "").strip().lower(),
        table_name=table_name,
        connection_id=conn,
        columns=tuple(target_cols),
        columns_key=columns_key,
        env=settings.environment.value,
        ttl_seconds=int(settings.column_lineage_snapshot_ttl_seconds or 600),
        reason="api_refresh_columns",
        lineage_version=1,
    )

    def _run_bg() -> None:
        import asyncio

        try:
            asyncio.run(execute_column_lineage_refresh_job(job, refresh_correlation_id="api-col-bg"))
        except Exception as e:
            logger.warning("[lineage_refresh] column refresh background failed: %s", e)

    background_tasks.add_task(_run_bg)
    return {
        "status": "started",
        "refresh_mode": "queued",
        "message": "Column lineage refresh running in background. Poll GET /api/kpi/lineage/columns.",
        "table_name": table_name,
        "columns_key": columns_key,
        "datasource": (datasource or "").strip().lower(),
    }


@router.get("/status")
async def get_extraction_status(
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Returns the last extraction run metadata (status, timestamps, stats)."""
    return lineage_sync_service.get_extraction_status()


@router.get("/all")
async def get_all_lineage(
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Returns all cached table → dashboard mappings (admin / debug)."""
    data = lineage_sync_service.get_all_table_lineage()
    return {"total": len(data), "mappings": data}


@router.get("/dashboards/{datasource}/{table_name:path}")
async def get_dashboards_for_table(
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Returns cached dashboard links for a specific table (reads lineage / Delta catalog)."""
    _ = current_user
    if connection_id and datasource.lower() == "databricks":
        try:
            from app.services.dashboard.dashboard_catalog_service import read_widgets_for_table

            payload = read_widgets_for_table(connection_id, table_name, datasource=datasource)
            dashboards = list(payload.get("dashboards") or [])
            if dashboards:
                return {
                    "table_name": table_name,
                    "datasource": datasource,
                    "connection_id": connection_id,
                    "dashboards": dashboards,
                    "count": len(dashboards),
                    "read_mode": "delta_catalog",
                }
        except Exception as exc:
            logger.debug("dashboard catalog read failed: %s", exc)
    dashboards = lineage_sync_service.get_dashboards_for_table(
        table_name,
        connection_id=connection_id,
    )
    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "dashboards": dashboards,
        "count": len(dashboards),
        "read_mode": "dashboard_lineage",
    }


@router.post("/dashboard-catalog/{connection_id}/extract")
async def extract_dashboard_catalog(
    connection_id: str,
    background_tasks: BackgroundTasks,
    datasource: str = Query("databricks"),
    build_lineage_index: bool = Query(True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Extract all Lakeview dashboards into Delta catalog tables (background)."""
    _ = current_user

    async def _run() -> None:
        from app.services.dashboard.dashboard_catalog_service import (
            extract_dashboard_catalog_for_connection,
        )

        try:
            await extract_dashboard_catalog_for_connection(
                connection_id,
                datasource=datasource,
                build_lineage_index=build_lineage_index,
            )
        except Exception as exc:
            logger.error("[dashboard-catalog] extract failed connection=%s: %s", connection_id, exc)

    background_tasks.add_task(_run)
    return {
        "status": "started",
        "connection_id": connection_id,
        "message": "Dashboard catalog extraction started in background.",
    }


@router.get("/dashboard-catalog/{connection_id}")
async def get_dashboard_catalog(
    connection_id: str,
    datasource: str = Query("databricks"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List all dashboards stored in Delta catalog for a connection."""
    _ = current_user
    from app.services.dashboard.dashboard_catalog_service import read_dashboard_catalog

    return read_dashboard_catalog(connection_id, datasource=datasource)


@router.get("/dashboard-catalog/{connection_id}/tables/{table_name:path}/widgets")
async def get_dashboard_catalog_widgets_for_table(
    connection_id: str,
    table_name: str,
    datasource: str = Query("databricks"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Fast read: widgets (with SQL) that reference a table from Delta catalog."""
    _ = current_user
    from app.services.dashboard.dashboard_catalog_service import read_widgets_for_table

    return read_widgets_for_table(connection_id, table_name, datasource=datasource)


@router.post(
    "/refresh-table-v2/{datasource}/{table_name:path}",
    deprecated=True,
    summary="[Deprecated] Refresh table lineage — use POST /lineage/refresh-table/…",
)
async def refresh_table_lineage_v2(
    datasource: str,
    table_name: str,
    background_tasks: BackgroundTasks,
    connection_id: str | None = Query(None, description="Required for BigQuery; optional for Databricks."),
    wait: bool = Query(False, description="Run provider extraction synchronously when inline fallback is used."),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    **Deprecated** — delegates to :func:`refresh_table_lineage`.

    - **BigQuery:** provider snapshot refresh (+ optional business-impact catalog scan).
    - **Databricks:** provider/UC snapshot refresh + Lakeview dashboard scan when applicable.

    Prefer ``POST /api/lineage/refresh-table/{datasource}/{table_name}``.
    """
    return await refresh_table_lineage(
        datasource=datasource,
        table_name=table_name,
        background_tasks=background_tasks,
        connection_id=connection_id,
        wait=wait,
        current_user=current_user,
    )
