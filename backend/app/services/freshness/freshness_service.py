"""
Merge Firestore / hint freshness fields into API metadata dicts (no blocking I/O).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

_FRESHNESS_KEYS = frozenset(
    {
        "freshness_score",
        "refresh_priority",
        "criticality",
        "sla_minutes",
        "last_refresh_reason",
        "snapshot_age_seconds",
    }
)


def _pick_freshness_block(snapshot_doc: dict[str, Any] | None, hint_doc: dict[str, Any] | None) -> dict[str, Any]:
    base: dict[str, Any] = {}
    if snapshot_doc:
        for k in _FRESHNESS_KEYS:
            if k not in snapshot_doc:
                continue
            v = snapshot_doc[k]
            if v is not None:
                base[k] = v
    if hint_doc:
        for k in _FRESHNESS_KEYS:
            if k not in hint_doc:
                continue
            v = hint_doc[k]
            if v is not None:
                base[k] = v
    return base


def snapshot_age_seconds_from_envelope(doc: dict[str, Any] | None) -> float:
    """Wall-clock age from ``updated_at`` ISO on snapshot envelope; 0 if missing or parse fails."""
    if not doc:
        return 0.0
    raw = doc.get("updated_at")
    if not raw or not isinstance(raw, str):
        return 0.0
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds())
    except Exception:
        return 0.0


def merge_freshness_into_meta(
    meta: dict[str, Any],
    snapshot_doc: dict[str, Any] | None,
    hint_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Attach a ``freshness`` object to *meta* when any freshness keys exist on *snapshot_doc* or *hint_doc*.

    Safe no-op when both sources lack freshness keys.
    """
    block = _pick_freshness_block(snapshot_doc, hint_doc)
    if not block:
        return meta
    out = dict(meta)
    out["freshness"] = block
    return out
