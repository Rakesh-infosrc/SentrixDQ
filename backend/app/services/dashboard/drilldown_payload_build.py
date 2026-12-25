"""Build full drilldown snapshot payloads (summary + execution + lineage preview)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)


def read_lineage_preview_from_snapshot(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any] | None:
    """Read cached lineage ids from lineage_snapshots — no Unity Catalog query."""
    if not connection_id:
        return None
    try:
        from app.core.config import get_settings
        from app.core.container import get_snapshot_repository

        snapshots = get_snapshot_repository()
        snap = snapshots.read_lineage_snapshot(datasource, connection_id, table_name)
        if not snap:
            return None
        ttl = int(get_settings().lineage_snapshot_ttl_seconds or snapshots.default_lineage_ttl_sec)
        fresh = snapshots.is_lineage_snapshot_fresh(snap, ttl_sec=ttl)
        inner = snap.get("payload") if isinstance(snap.get("payload"), dict) else snap
        upstream = list((inner or {}).get("upstream_table_ids") or [])
        downstream = list((inner or {}).get("downstream_table_ids") or [])
        return {
            "upstream": upstream,
            "downstream": downstream,
            "is_cached": True,
            "freshness_status": "fresh" if fresh else "stale",
        }
    except Exception as exc:
        logger.debug("[drilldown_build] lineage preview read skipped: %s", exc)
        return None


async def build_drilldown_snapshot_payload(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    """
    Live compute for snapshot materialization: governance drilldown + execution + lineage preview.
    """
    from app.services.dashboard.asset_summary_compute import compute_asset_governance_summary
    from app.services.dashboard.execution_details_serving import compute_table_execution_details_live

    base = await compute_asset_governance_summary(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    exec_details, lineage_preview = await asyncio.gather(
        asyncio.to_thread(
            compute_table_execution_details_live,
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        ),
        asyncio.to_thread(
            read_lineage_preview_from_snapshot,
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        ),
    )
    out = dict(base)
    out["execution_details"] = exec_details
    if lineage_preview:
        out["lineage_preview"] = lineage_preview
    return out
