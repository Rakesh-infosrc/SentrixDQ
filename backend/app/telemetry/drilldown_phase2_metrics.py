"""
Structured logs / counters for Phase 2 drilldown serving (Redis + snapshots + workers).

Pair with ``[drilldown_perf]`` from ``widget_snapshot_serving`` for end-to-end latency.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def log_phase2_cache(
    lg: logging.Logger,
    *,
    layer: str,
    hit: bool,
    datasource: str,
    table_name: str,
    connection_scope: str,
    duration_ms: float | None = None,
    **extra: Any,
) -> None:
    """``layer`` ∈ redis|firestore|live|process."""
    parts = [
        "[drilldown_phase2]",
        f"layer={layer}",
        f"hit={hit}",
        f"datasource={datasource}",
        f"table={table_name!r}",
        f"conn={connection_scope!r}",
    ]
    if duration_ms is not None:
        parts.append(f"duration_ms={duration_ms:.1f}")
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        parts.append(f"{k}={v}")
    freshness = extra.get("read_mode") or extra.get("freshness_status")
    log_extras: dict[str, Any] = {
        "cache_layer": str(layer)[:32],
        "cache_hit": bool(hit),
    }
    if freshness is not None:
        log_extras["freshness_status"] = str(freshness)[:32]
    (lg.info if hit else lg.debug)(" ".join(parts), extra=log_extras)


def log_worker_event(
    lg: logging.Logger,
    *,
    worker: str,
    event: str,
    asset_key: str | None = None,
    **extra: Any,
) -> None:
    msg = f"[worker] worker={worker} event={event}"
    if asset_key:
        msg += f" asset={asset_key!r}"
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        msg += f" {k}={v}"
    lg.info(msg)
