"""
APScheduler hook: periodic full dashboard lineage extraction to Firestore.

Runs only when ``ENABLE_LINEAGE_SCHEDULED_FULL_REFRESH`` is true. On the API
process, registration is skipped when ``ENABLE_LINEAGE_SCHEDULED_ON_API`` is false
(use ``python -m app.workers.lineage_worker --mode daemon`` with
``for_dedicated_worker=True``). Uses the same async pipeline as manual
``/lineage/refresh-all`` with overlap guards inside ``DashboardLineageService.extract_all_lineage``.

Cron fields are interpreted in ``LINEAGE_FULL_REFRESH_TIMEZONE`` (IANA, e.g. ``Asia/Kolkata``).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)

LINEAGE_FULL_JOB_ID = "lineage_dashboard_full_refresh"


def _lineage_cron_timezone() -> Any:
    """IANA zone for full-refresh cron (e.g. Asia/Kolkata for overnight IST)."""
    settings = get_settings()
    tz_str = (settings.lineage_full_refresh_timezone or "UTC").strip() or "UTC"
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(tz_str)
    except Exception:
        try:
            import pytz

            return pytz.timezone(tz_str)
        except Exception:
            from zoneinfo import ZoneInfo

            return ZoneInfo("UTC")


def run_scheduled_lineage_full_refresh() -> None:
    settings = get_settings()
    if not settings.enable_background_scheduler:
        logger.debug("[lineage_scheduler] skipped: ENABLE_BACKGROUND_SCHEDULER=False")
        return
    if not settings.enable_lineage_scheduled_full_refresh:
        logger.debug("[lineage_scheduler] skipped: ENABLE_LINEAGE_SCHEDULED_FULL_REFRESH=False")
        return
    try:
        from app.services.dashboard_lineage_service import lineage_sync_service

        stats = asyncio.run(lineage_sync_service.extract_all_lineage("scheduled"))
        logger.info("[lineage_scheduler] scheduled full lineage finished: %s", stats)
    except Exception:
        logger.exception("[lineage_scheduler] scheduled full lineage failed")


def register_lineage_scheduler_job(
    scheduler: Any,
    *,
    for_dedicated_worker: bool = False,
) -> None:
    """
    Register or remove the global lineage cron on the given APScheduler.

    When ``for_dedicated_worker`` is False (API process), registration is skipped if
    ``ENABLE_LINEAGE_SCHEDULED_ON_API`` is false so a separate worker can own the schedule.
    """
    from apscheduler.triggers.cron import CronTrigger

    settings = get_settings()
    try:
        scheduler.remove_job(LINEAGE_FULL_JOB_ID)
    except Exception:
        pass

    if not for_dedicated_worker and not settings.enable_lineage_scheduled_on_api:
        logger.info(
            "[lineage_scheduler] lineage full-refresh not registered on API process "
            "(ENABLE_LINEAGE_SCHEDULED_ON_API=False)."
        )
        return

    if not settings.enable_background_scheduler or not settings.enable_lineage_scheduled_full_refresh:
        logger.info("[lineage_scheduler] lineage full-refresh job not registered (disabled).")
        return

    parts = (settings.lineage_full_refresh_cron or "0 2 * * *").split()
    if len(parts) < 5:
        parts = ["0", "2", "*", "*", "*"]
    minute, hour, day, month, dow = parts[0], parts[1], parts[2], parts[3], parts[4]
    trigger = CronTrigger(
        minute=minute,
        hour=hour,
        day=day,
        month=month,
        day_of_week=dow,
        timezone=_lineage_cron_timezone(),
    )

    scheduler.add_job(
        run_scheduled_lineage_full_refresh,
        trigger=trigger,
        id=LINEAGE_FULL_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    logger.info(
        "[lineage_scheduler] registered job %s cron=%s tz=%s dedicated_worker=%s",
        LINEAGE_FULL_JOB_ID,
        settings.lineage_full_refresh_cron,
        settings.lineage_full_refresh_timezone,
        for_dedicated_worker,
    )
