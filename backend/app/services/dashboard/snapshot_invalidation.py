"""
Targeted snapshot invalidation (no Redis / Pub/Sub).

Primary use: schedule async drilldown materialization when authoritative sources change
(DQ persist, incident lifecycle). DQ runs keep the last snapshot (stale-while-revalidate)
while refresh runs; incident patches may hard-delete when stale fields would mislead.

Dashboard widget snapshots remain TTL-driven: doc ids are scoped by user + hashed
connection list, so selective per-table invalidation would require collection scans.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_INCIDENT_V2_KEYS_AFFECTING_ASSET_SUMMARY = frozenset({
    "status",
    "severity",
    "priority",
    "team_id",
    "team_name",
    "assigned_user",
    "assigned_user_id",
    "assigned_user_name",
    "connection_id",
    "datasource",
    "table_name",
    "impact",
    "urgency",
    "sla_status",
    "resolution",
    "root_cause",
})


def log_snapshot_invalidate(
    *,
    target: str,
    reason: str,
    datasource: str = "",
    table_name: str = "",
    connection_id: str | None = None,
    deleted: int | None = None,
    **extra: Any,
) -> None:
    """Structured log; grep ``[snapshot_invalidate]`` in log stack."""
    msg = (
        f"[snapshot_invalidate] target={target} reason={reason} "
        f"datasource={datasource!r} table={table_name!r} connection_id={connection_id!r}"
    )
    if deleted is not None:
        msg += f" deleted={deleted}"
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        msg += f" {k}={v}"
    logger.info(msg)


def incident_v2_firestore_patch_keys_affect_asset_summary(keys: set[str]) -> bool:
    """Use keys gathered before auto SLA fields are merged into the Firestore patch."""
    if not keys:
        return False
    if keys <= {"watchers"}:
        return False
    return bool(keys & _INCIDENT_V2_KEYS_AFFECTING_ASSET_SUMMARY)


_PRIORITY_REFRESH_REASONS = frozenset({"dq_persist_run", "dq_failure_sync"})


def invalidate_asset_drilldown_snapshot(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    reason: str,
    execution_id: str | None = None,
    delete_snapshot: bool = True,
) -> int:
    """
    Optionally delete the Firestore drilldown doc, then schedule async materialization.

    For DQ runs (``dq_persist_run``), keep the last snapshot so the UI can serve it
    immediately while refresh runs (stale-while-revalidate). Hard deletes are still used
    for incident lifecycle changes where stale incident fields would mislead.

    Returns number of documents deleted (0 or 1).
    """
    from app.core.container import get_snapshot_repository

    snapshots = get_snapshot_repository()
    ds = (datasource or "").strip()
    tn = (table_name or "").strip()
    if not ds or not tn:
        log_snapshot_invalidate(
            target="asset_drilldown",
            reason=reason,
            datasource=ds,
            table_name=tn,
            connection_id=connection_id,
            deleted=0,
            skipped="missing_ds_or_table",
        )
        return 0

    ck = connection_id or ""
    deleted = 0
    if delete_snapshot:
        deleted = 1 if snapshots.delete_drilldown_snapshot(ds, ck, tn) else 0
    refresh_scheduled = False
    refresh_mode = ""
    try:
        from app.services.dashboard.drilldown_refresh_schedule import schedule_drilldown_snapshot_refresh

        sched = schedule_drilldown_snapshot_refresh(
            datasource=ds,
            table_name=tn,
            connection_id=connection_id,
            refresh_reason=reason,
            skip_coalesce=reason in _PRIORITY_REFRESH_REASONS,
        )
        refresh_scheduled = bool(sched.get("scheduled"))
        refresh_mode = str(sched.get("mode") or sched.get("reason") or "")
    except Exception as e:
        logger.warning(
            "[snapshot_invalidate] refresh schedule failed ds=%s table=%s: %s",
            ds,
            tn,
            e,
        )
    log_snapshot_invalidate(
        target="asset_drilldown",
        reason=reason,
        datasource=ds,
        table_name=tn,
        connection_id=connection_id,
        deleted=deleted,
        execution_id=execution_id,
        refresh_enqueued=refresh_scheduled,
        refresh_mode=refresh_mode,
    )
    return deleted


def invalidate_asset_drilldown_after_persist(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    execution_id: str | None = None,
) -> int:
    """Call after ``persist_run`` commits DQ rows for this asset."""
    return invalidate_asset_drilldown_snapshot(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        reason="dq_persist_run",
        execution_id=execution_id,
        delete_snapshot=False,
    )
