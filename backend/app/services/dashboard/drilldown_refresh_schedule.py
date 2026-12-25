"""
Schedule asset drilldown snapshot refresh without FastAPI ``BackgroundTasks``.

Used after Firestore invalidation (DQ persist, incidents) so deletes are always
paired with an async rebuild — not left as a silent cache miss → live compute.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

from app.core.config import get_settings
from app.core.container import get_snapshot_repository
from app.services.dashboard.drilldown_refresh_job import DrilldownRefreshJob, execute_drilldown_refresh_job

logger = logging.getLogger(__name__)

# Coalesce duplicate schedules per asset within this window (seconds).
_COALESCE_SEC = 60.0
_last_scheduled: dict[str, float] = {}
_coalesce_lock = threading.Lock()


def _asset_schedule_key(datasource: str, table_name: str, connection_id: str | None) -> str:
    return f"{(datasource or '').lower()}|{connection_id or ''}|{(table_name or '').strip()}"


def _should_coalesce(key: str) -> bool:
    import time

    now = time.monotonic()
    with _coalesce_lock:
        prev = _last_scheduled.get(key)
        if prev is not None and (now - prev) < _COALESCE_SEC:
            return True
        _last_scheduled[key] = now
    return False


def _run_refresh_job(job: DrilldownRefreshJob, *, refresh_reason: str) -> None:
    try:
        asyncio.run(
            execute_drilldown_refresh_job(job, refresh_correlation_id=f"schedule:{refresh_reason}")
        )
    except Exception as e:
        logger.warning(
            "[drilldown_schedule] refresh failed ds=%s table=%s: %s",
            job.datasource,
            job.table_name,
            e,
        )


def schedule_drilldown_snapshot_refresh(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    refresh_reason: str = "invalidate",
    ttl_sec: int | None = None,
    skip_coalesce: bool = False,
) -> dict[str, Any]:
    """
    Enqueue drilldown materialization (Pub/Sub when configured, else daemon thread).

    Returns a small status dict for logs/tests.
    """
    ds = (datasource or "").strip().lower()
    tn = (table_name or "").strip()
    if not ds or not tn:
        return {"scheduled": False, "reason": "missing_ds_or_table"}

    key = _asset_schedule_key(ds, tn, connection_id)
    if not skip_coalesce and _should_coalesce(key):
        logger.info(
            "[drilldown_schedule] coalesced ds=%s table=%s reason=%s",
            ds,
            tn,
            refresh_reason,
        )
        return {"scheduled": False, "reason": "coalesced", "asset_key": key}

    settings = get_settings()
    env = settings.environment.value
    ttl = int(ttl_sec or get_snapshot_repository().default_drilldown_ttl_sec)
    job = DrilldownRefreshJob(
        datasource=ds,
        table_name=tn,
        connection_id=connection_id,
        env=env,
        ttl_seconds=ttl,
    )

    if settings.drilldown_refresh_use_pubsub:
        from app.services.dashboard.drilldown_refresh_publish import publish_drilldown_refresh_request

        mid = publish_drilldown_refresh_request(
            datasource=ds,
            table_name=tn,
            connection_id=connection_id,
            env=env,
            ttl_seconds=ttl,
            refresh_reason=refresh_reason,
        )
        if mid:
            logger.info(
                "[drilldown_schedule] pubsub ds=%s table=%s reason=%s message_id=%s",
                ds,
                tn,
                refresh_reason,
                mid,
            )
            return {"scheduled": True, "mode": "pubsub", "message_id": mid, "asset_key": key}

    if not settings.drilldown_refresh_allow_background_fallback:
        logger.warning(
            "[drilldown_schedule] skipped (no pubsub, fallback disabled) ds=%s table=%s",
            ds,
            tn,
        )
        return {"scheduled": False, "reason": "no_fallback", "asset_key": key}

    threading.Thread(
        target=_run_refresh_job,
        args=(job,),
        kwargs={"refresh_reason": refresh_reason},
        daemon=True,
        name=f"drilldown-refresh-{tn[:40]}",
    ).start()
    logger.info(
        "[drilldown_schedule] thread_started ds=%s table=%s reason=%s",
        ds,
        tn,
        refresh_reason,
    )
    return {"scheduled": True, "mode": "thread", "asset_key": key}
