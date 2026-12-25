"""
Impacted lineage partition detection (bounded, no warehouse I/O).

Returns partition ids and hop radius for downstream ``partition_refresh`` orchestration.
"""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.services.lineage.graph_partitioning import build_default_partition, partition_enabled, partition_metadata_dict


def detect_impacted_partitions(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    change_kind: str = "unknown",
    column_names: list[str] | None = None,
    max_partitions: int | None = None,
) -> dict[str, Any]:
    """
    Output contract::

        {"partition_ids": [...], "max_hops": int, "reason": "delta"|"full"}
    """
    settings = get_settings()
    hops = max(1, min(int(settings.lineage_delta_max_hops), 6))

    if not partition_enabled():
        return {"partition_ids": [], "max_hops": hops, "reason": "full"}

    p = build_default_partition(datasource=datasource, table_name=table_name, boundary_nodes=[table_name])
    meta = partition_metadata_dict(p)
    _ = (connection_id, change_kind, column_names, max_partitions)
    return {"partition_ids": [meta["partition_id"]], "max_hops": hops, "reason": "delta"}
