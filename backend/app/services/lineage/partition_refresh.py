"""
Partition-scoped lineage refresh orchestration.

Today: falls back to publishing a **full** table lineage refresh when delta scope is too large
or partitions are disabled. Future: narrow UC queries per partition.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.config import get_settings
from app.services.lineage.graph_partitioning import partition_enabled


@dataclass(frozen=True)
class PartitionRefreshPlan:
    mode: str  # "delta_stub" | "full"
    partition_ids: tuple[str, ...]
    edge_estimate: int


def plan_refresh(
    *,
    partition_ids: list[str],
    max_hops: int,
) -> PartitionRefreshPlan:
    settings = get_settings()
    ids = [str(x) for x in partition_ids if x]
    lim = max(1, int(settings.lineage_delta_max_partitions))
    if not partition_enabled() or not ids or len(ids) > lim:
        return PartitionRefreshPlan(mode="full", partition_ids=tuple(ids[:lim]), edge_estimate=0)
    hops = max(1, min(int(max_hops), 6))
    est = min(10_000, len(ids) * max(1, hops) * 8)
    return PartitionRefreshPlan(mode="delta_stub", partition_ids=tuple(ids[:lim]), edge_estimate=est)


def run_partition_refresh_or_enqueue_full(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_seconds: int,
    partition_ids: list[str],
    max_hops: int,
    lineage_version: int = 1,
) -> str:
    """
    Enqueue lineage refresh via existing Pub/Sub contract (snapshot-first workers execute UC).

    Returns plan mode: ``"delta_stub"`` or ``"full"``.
    """
    from app.services.dashboard.lineage_refresh_publish import publish_lineage_refresh_request

    plan = plan_refresh(partition_ids=partition_ids, max_hops=max_hops)
    if not connection_id:
        return "full"
    pri = 1 if plan.mode == "full" else 2
    publish_lineage_refresh_request(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        env=env,
        ttl_seconds=ttl_seconds,
        reason="delta",
        lineage_version=lineage_version,
        priority=pri,
    )
    return plan.mode
