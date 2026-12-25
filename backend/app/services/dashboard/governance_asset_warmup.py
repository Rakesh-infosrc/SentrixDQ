"""
Bounded-parallel warmup for Governance Hub failure assets.

For each asset (up to ``GOVERNANCE_WARMUP_MAX_CONCURRENT`` at a time):
  1. Drilldown snapshot → Delta drilldown_snapshots (summary / rules / history / execution / lineage preview)

Lineage and business-impact warmup are **not** run on dashboard load (user-triggered only).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.config import get_settings
from app.core.container import get_snapshot_repository
from app.services.dashboard.business_tab_serving import warm_business_tabs_redis

logger = logging.getLogger(__name__)


@dataclass
class GovernanceAssetRef:
    datasource: str
    table_name: str
    connection_id: Optional[str] = None


@dataclass
class WarmupAssetResult:
    datasource: str
    table_name: str
    connection_id: Optional[str]
    drilldown_ok: bool = False
    lineage_ok: bool = False
    business_tabs_ok: bool = False
    error: Optional[str] = None
    duration_ms: float = 0.0


@dataclass
class WarmupBatchResult:
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    results: list[WarmupAssetResult] = field(default_factory=list)
    duration_ms: float = 0.0


def list_failure_assets(
    *,
    connection_ids: list[str] | None,
    mode: str = "monitored",
    limit: int = 200,
) -> list[GovernanceAssetRef]:
    """List governance failure-table assets from platform summaries (same filter as hub)."""
    from app.services.platform.store_factory import get_summary_store

    settings = get_settings()
    env = settings.environment.value
    # Warmup must scan enough summaries (default store limit is 100).
    scan_limit = max(int(limit), 500)
    raw = get_summary_store().list_summaries(
        env, connection_id=connection_ids, limit=scan_limit
    )
    refs: list[GovernanceAssetRef] = []

    for asset in raw:
        if not isinstance(asset, dict):
            continue
        table_name = (asset.get("table_name") or "").strip()
        if not table_name:
            continue
        ds = (asset.get("datasource") or "databricks").strip().lower()
        cid = asset.get("connection_id")
        if cid is not None:
            cid = str(cid).strip() or None

        if mode == "monitored":
            fail_24h = int(asset.get("fail_count_24h") or 0)
            has_inc = bool(asset.get("has_active_incident"))
            sla = str(asset.get("sla_status") or "").upper()
            if fail_24h <= 0 and not has_inc and sla not in {"BREACHED", "APPROACHING"}:
                continue

        refs.append(GovernanceAssetRef(datasource=ds, table_name=table_name, connection_id=cid))
        if len(refs) >= limit:
            break

    return refs


async def warm_single_asset(
    ref: GovernanceAssetRef,
    *,
    warm_drilldown: bool = True,
    warm_lineage: bool = True,
    warm_business_tabs: bool = True,
) -> WarmupAssetResult:
    settings = get_settings()
    env = settings.environment.value
    t0 = time.perf_counter()
    result = WarmupAssetResult(
        datasource=ref.datasource,
        table_name=ref.table_name,
        connection_id=ref.connection_id,
    )

    if not ref.connection_id:
        result.error = "missing connection_id"
        result.duration_ms = (time.perf_counter() - t0) * 1000.0
        return result

    try:
        if warm_drilldown:
            from app.services.dashboard.drilldown_refresh_job import (
                DrilldownRefreshJob,
                execute_drilldown_refresh_job,
            )

            job = DrilldownRefreshJob(
                datasource=ref.datasource,
                table_name=ref.table_name,
                connection_id=ref.connection_id,
                env=env,
                ttl_seconds=get_snapshot_repository().default_drilldown_ttl_sec,
            )
            await execute_drilldown_refresh_job(job, refresh_correlation_id="governance-warmup")
            result.drilldown_ok = True

        if warm_lineage:
            from app.services.dashboard.lineage_refresh_job import (
                LineageRefreshJob,
                execute_lineage_refresh_job,
            )

            ttl = int(settings.lineage_snapshot_ttl_seconds or 600)
            ljob = LineageRefreshJob(
                datasource=ref.datasource,
                table_name=ref.table_name,
                connection_id=ref.connection_id,
                env=env,
                ttl_seconds=ttl,
                reason="governance_warmup",
                lineage_version=1,
            )
            await execute_lineage_refresh_job(ljob, refresh_correlation_id="governance-warmup")
            result.lineage_ok = True

        if warm_business_tabs:
            await asyncio.to_thread(
                warm_business_tabs_redis,
                datasource=ref.datasource,
                table_name=ref.table_name,
                connection_id=ref.connection_id,
            )
            result.business_tabs_ok = True

    except Exception as e:
        logger.warning(
            "[governance_warmup] failed ds=%s table=%s: %s",
            ref.datasource,
            ref.table_name,
            e,
        )
        result.error = str(e)

    result.duration_ms = (time.perf_counter() - t0) * 1000.0
    return result


async def warm_assets_bounded(
    refs: list[GovernanceAssetRef],
    *,
    max_concurrent: int = 3,
    warm_drilldown: bool = True,
    warm_lineage: bool = True,
    warm_business_tabs: bool = True,
) -> WarmupBatchResult:
    """Warm failure-hub assets with bounded parallelism (Phase 4)."""
    t0 = time.perf_counter()
    batch = WarmupBatchResult(total=len(refs))
    if not refs:
        return batch

    sem = asyncio.Semaphore(max(1, max_concurrent))
    completed = 0
    lock = asyncio.Lock()

    async def _one(ref: GovernanceAssetRef) -> WarmupAssetResult:
        nonlocal completed
        async with sem:
            async with lock:
                completed += 1
                idx = completed
            logger.info(
                "[governance_warmup] (%s/%s) ds=%s table=%s concurrency=%s",
                idx,
                len(refs),
                ref.datasource,
                ref.table_name,
                max_concurrent,
            )
            return await warm_single_asset(
                ref,
                warm_drilldown=warm_drilldown,
                warm_lineage=warm_lineage,
                warm_business_tabs=warm_business_tabs,
            )

    results = await asyncio.gather(*[_one(r) for r in refs], return_exceptions=True)
    for item in results:
        if isinstance(item, BaseException):
            batch.failed += 1
            batch.results.append(
                WarmupAssetResult(
                    datasource="?",
                    table_name="?",
                    connection_id=None,
                    error=str(item),
                )
            )
            continue
        batch.results.append(item)
        if item.error:
            batch.failed += 1
        else:
            batch.succeeded += 1

    batch.duration_ms = (time.perf_counter() - t0) * 1000.0
    return batch


async def warm_assets_sequential(
    refs: list[GovernanceAssetRef],
    *,
    warm_drilldown: bool = True,
    warm_lineage: bool = True,
    warm_business_tabs: bool = True,
    pause_sec: float = 0.5,
) -> WarmupBatchResult:
    """Legacy sequential warmup (tests / low-resource hosts)."""
    t0 = time.perf_counter()
    batch = WarmupBatchResult(total=len(refs))

    for i, ref in enumerate(refs):
        logger.info(
            "[governance_warmup] (%s/%s) ds=%s table=%s",
            i + 1,
            len(refs),
            ref.datasource,
            ref.table_name,
        )
        one = await warm_single_asset(
            ref,
            warm_drilldown=warm_drilldown,
            warm_lineage=warm_lineage,
            warm_business_tabs=warm_business_tabs,
        )
        batch.results.append(one)
        if one.error:
            batch.failed += 1
        else:
            batch.succeeded += 1
        if pause_sec > 0 and i + 1 < len(refs):
            await asyncio.sleep(pause_sec)

    batch.duration_ms = (time.perf_counter() - t0) * 1000.0
    return batch


def run_governance_warmup_background(
    *,
    connection_ids: list[str] | None,
    mode: str = "monitored",
    limit: int = 200,
) -> None:
    """Entry point for FastAPI BackgroundTasks (sync wrapper)."""
    refs = list_failure_assets(connection_ids=connection_ids, mode=mode, limit=limit)
    if not refs:
        logger.info("[governance_warmup] no failure assets to warm")
        return
    settings = get_settings()
    max_c = int(settings.governance_warmup_max_concurrent or 3)
    logger.info(
        "[governance_warmup] starting warmup for %s assets (max_concurrent=%s)",
        len(refs),
        max_c,
    )
    batch = asyncio.run(
        warm_assets_bounded(
            refs,
            max_concurrent=max_c,
            warm_drilldown=True,
            warm_lineage=False,
            warm_business_tabs=False,
        )
    )
    logger.info(
        "[governance_warmup] done total=%s ok=%s fail=%s duration_ms=%.0f",
        batch.total,
        batch.succeeded,
        batch.failed,
        batch.duration_ms,
    )
