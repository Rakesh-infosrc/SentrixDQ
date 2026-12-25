"""
Bounded Pub/Sub attributes for refresh priority (additive; consumers may ignore).
"""

from __future__ import annotations

from typing import Any

_ALLOWED_REASONS = frozenset({"warmup", "stale", "delta", "scheduled", "miss", "materialized"})


def normalize_pubsub_refresh_reason(reason: str | None) -> str:
    r = (reason or "scheduled").strip().lower()
    if r in _ALLOWED_REASONS:
        return r
    if r in ("stale_while_revalidate", "swr"):
        return "stale"
    if r in ("empty", "deferred", "absent"):
        return "miss"
    if r in ("cron", "timer", "nightly"):
        return "scheduled"
    if r.startswith("cli"):
        return "scheduled"
    return "delta"


def default_priority_for_reason(reason: str | None) -> int:
    """1 = urgent, 2 = normal, 3 = low (bounded)."""
    r = normalize_pubsub_refresh_reason(reason)
    if r == "stale":
        return 1
    if r in ("miss", "delta"):
        return 2
    if r == "materialized":
        return 3
    return 3


def refresh_priority_pubsub_attributes(
    *,
    refresh_priority_enqueue: bool,
    reason: str | None,
    priority: int | None = None,
) -> dict[str, str]:
    """
    Return kwargs-compatible attribute dict for ``publisher.publish`` (string values only).

    Empty when ``refresh_priority_enqueue`` is false (rollback-safe).
    """
    if not refresh_priority_enqueue:
        return {}
    r = normalize_pubsub_refresh_reason(reason)
    p = int(priority) if priority is not None else default_priority_for_reason(r)
    if p < 1:
        p = 1
    if p > 3:
        p = 3
    return {"priority": str(p), "reason": r}
