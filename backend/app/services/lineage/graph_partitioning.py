"""
Deterministic lineage graph partition metadata (bounded, additive).

Used when ``LINEAGE_PARTITIONS_ENABLED`` is true; callers may ignore partitions when false.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.core.config import get_settings


@dataclass(frozen=True)
class LineagePartition:
    partition_id: str
    edge_version: int
    boundary_nodes: tuple[str, ...]
    size_hint: int


def stable_partition_id(datasource: str, table_name: str, salt: str = "v1") -> str:
    raw = json.dumps(
        {"ds": (datasource or "").lower(), "tn": table_name, "s": salt},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def build_default_partition(
    *,
    datasource: str,
    table_name: str,
    boundary_nodes: list[str] | None = None,
    edge_version: int = 1,
) -> LineagePartition:
    """Single-table anchor partition (deterministic id)."""
    bn = tuple(sorted(set(boundary_nodes or [table_name])))[:32]
    return LineagePartition(
        partition_id=stable_partition_id(datasource, table_name),
        edge_version=int(edge_version),
        boundary_nodes=bn,
        size_hint=len(bn),
    )


def partition_enabled() -> bool:
    try:
        return bool(get_settings().lineage_partitions_enabled)
    except Exception:
        return False


def partition_metadata_dict(p: LineagePartition) -> dict[str, Any]:
    return {
        "partition_id": p.partition_id,
        "edge_version": p.edge_version,
        "boundary_table_ids": list(p.boundary_nodes),
        "size_hint": p.size_hint,
    }
