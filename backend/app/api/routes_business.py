"""
Business Impact API
===================
Reads from the Firestore `dashboard_lineage` cache populated by the
DashboardLineageService extraction pipeline.

GET /business/impact/{datasource}/{table_name}
  → Returns dashboards, widgets count, downstream tables, and an impact score
    derived solely from the Firestore cache — no live Databricks calls at
    request time, so response is always fast.

GET /business/impact/{datasource}/{table_name}/refresh
  → Triggers a targeted re-extraction for just this table's connection
    (background task).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.dependencies import get_current_user
from app.core.config import get_settings
from app.domain.auth_models import User
from app.domain.models import DatasourceType
from app.services.dashboard_lineage_service import lineage_sync_service
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/business", tags=["business"])

# Simple memory cache for connection performance
_CONN_CACHE = {}


def _firestore_value_to_iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        try:
            return val.isoformat()
        except Exception:
            return str(val)
    return str(val)


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------

class WidgetImpactItem(BaseModel):
    id: str
    title: str
    type: str = "unknown"
    sql: Optional[str] = None


class DashboardImpactItem(BaseModel):
    id: str
    name: str
    url: str = ""
    connection_name: str = ""
    widgets_count: int = 0
    impact_level: str = "MEDIUM"
    widgets: list[WidgetImpactItem] = []


class DownstreamTableItem(BaseModel):
    table_name: str


class BusinessImpactResponse(BaseModel):
    datasource: str
    table_name: str
    # Summary numbers
    dashboard_count: int
    widget_count: int
    impact_score: int
    critical_impact: bool
    # Data lists
    dashboards: list[DashboardImpactItem]
    downstream_tables: list[str]
    # Human-readable
    summary: str
    # Lineage freshness
    lineage_cached: bool
    extraction_status: str
    progress: Optional[dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/impact/{datasource}/{table_name:path}/refresh")
async def refresh_business_impact(
    datasource: str,
    table_name: str,
    background_tasks: BackgroundTasks,
    connection_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Trigger a per-table Lakeview / dashboard catalog scan (background)."""
    _ = current_user

    def _run() -> None:
        import asyncio

        try:
            asyncio.run(
                lineage_sync_service.refresh_single_table(datasource, table_name, connection_id)
            )
        except Exception as exc:
            logger.warning("[business] impact refresh failed table=%s: %s", table_name, exc)

    background_tasks.add_task(_run)
    return {
        "status": "started",
        "message": f"Business impact refresh started for {table_name}.",
        "table_name": table_name,
        "datasource": (datasource or "").strip().lower(),
    }


@router.get("/impact/{datasource}/{table_name:path}")
def get_business_impact(
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Downstream business impact (dashboards + downstream tables).

    **bigquery / bq:** SQL catalog scan + snapshot downstream; no Lakeview/UC.
    **databricks:** Firestore ``dashboard_lineage`` cache (+ optional UC when enabled).
    """
    from app.services.dashboard.business_tab_serving import resolve_business_impact

    return resolve_business_impact(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )


@router.get("/asset-context")
def get_asset_context(
    datasource: str,
    connection_id: str,
    table_name: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Returns extended metadata for a table or physical source."""
    logger.info("Asset context search: %s (ds=%s, conn=%s)", table_name, datasource, connection_id)
    ds_norm = (datasource or "").strip().lower()
    if ds_norm in ("bigquery", "bq"):
        try:
            from app.services.lineage.extractors.bigquery_table_context import fetch_bigquery_table_context

            return fetch_bigquery_table_context(
                table_name,
                connection_id,
                skip_profiling=True,
            )
        except Exception as exc:
            logger.error("Failed to fetch BQ asset context for %s: %s", table_name, exc)
            return {"name": table_name, "error": str(exc)}

    try:
        from app.services.lineage_service import LineageService
        lineage_service = LineageService(datasource, connection_id)
        if "src_" in table_name or table_name.startswith("/") or "s3://" in table_name:
            return {
                "name": table_name,
                "type": "PHYSICAL_PATH",
                "format": "parquet/csv",
                "last_modified": "Traced from Delta Transaction Logs",
                "row_count": "Unknown (Landing zone)",
                "size_bytes": 0,
                "owner": "External System",
            }
        return lineage_service.get_table_metadata(table_name)
    except Exception as exc:
        logger.error("Failed to fetch asset context for %s: %s", table_name, exc)
        return {"name": table_name, "error": str(exc)}


@router.get("/pipeline/{datasource}/{table_name:path}")
def get_upstream_pipeline(
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Returns the upstream process that populates this table (Databricks job/DLT/notebook or BigQuery job).
    Redis-first when ``REDIS_ENABLED``, else Firestore lineage cache (+ optional live discovery).
    """
    from app.services.dashboard.business_tab_serving import resolve_pipeline

    try:
        return resolve_pipeline(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
    except Exception as exc:
        logger.error("Failed to fetch upstream pipeline for %s: %s", table_name, exc)
        return {"found": False, "error": str(exc)}
