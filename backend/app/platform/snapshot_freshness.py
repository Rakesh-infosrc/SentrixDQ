"""Cloud-neutral snapshot freshness helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def is_snapshot_fresh_by_updated_at(data: dict[str, Any], *, ttl_sec: int) -> bool:
    raw = data.get("updated_at")
    if not raw or not isinstance(raw, str):
        return False
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        return 0 <= age <= ttl_sec
    except Exception:
        return False
