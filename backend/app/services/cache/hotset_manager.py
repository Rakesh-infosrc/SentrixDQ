"""
Redis ZSET hot-set for warmup candidates (bounded, no PII in metric labels).

Members are opaque SHA256 hashes of (datasource, connection_id, table_name); scores are warmup scores.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

from app.cache.redis_client import get_redis_client
from app.core.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_HOTSET_KEY = "ds:warmup:hotset"
INFLIGHT_KEY_PREFIX = "ds:warmup:inflight:"


def asset_member_token(datasource: str, connection_id: str | None, table_name: str) -> str:
    raw = json.dumps(
        {
            "ds": (datasource or "").lower(),
            "cid": connection_id or "",
            "tn": table_name,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def touch(member: str, score: float, *, key: str | None = None) -> None:
    r = get_redis_client()
    if r is None:
        return
    k = key or DEFAULT_HOTSET_KEY
    try:
        r.zadd(k, {member: float(score)})
    except Exception as e:
        logger.debug("[hotset] zadd failed: %s", e)


def trim(max_entries: int, *, key: str | None = None) -> int:
    """Remove lowest scores until at most ``max_entries`` remain. Returns removed count (best-effort)."""
    r = get_redis_client()
    if r is None:
        return 0
    k = key or DEFAULT_HOTSET_KEY
    lim = max(1, int(max_entries))
    try:
        n = int(r.zcard(k) or 0)
        if n <= lim:
            return 0
        # Remove lowest (n - lim) scores: rank 0 .. n-lim-1 inclusive
        to_drop = n - lim
        removed = r.zremrangebyrank(k, 0, to_drop - 1)
        return int(removed or 0)
    except Exception as e:
        logger.debug("[hotset] trim failed: %s", e)
        return 0


def prune_expired(ttl_seconds: int, *, key: str | None = None) -> int:
    """
    Drop members whose score encodes an expiry epoch in the fractional part (optional pattern).

    Current implementation: remove members with score < now - ttl (treating score as unix time)
    is NOT used — scores are warmup priorities. No-op prune except trimming stale inflight keys.
    """
    _ = ttl_seconds
    _ = key
    return 0


def inflight_try_lock(
    member: str,
    *,
    ttl_sec: int | None = None,
    prefix: str = INFLIGHT_KEY_PREFIX,
) -> bool:
    """Redis SET NX EX for dedupe across warmup workers. True if lock acquired."""
    r = get_redis_client()
    if r is None:
        return True
    settings = get_settings()
    ex = int(ttl_sec if ttl_sec is not None else settings.warmup_inflight_lock_sec)
    ex = max(10, min(ex, 900))
    key = f"{prefix}{member}"
    try:
        ok = bool(r.set(key, "1", nx=True, ex=ex))
        return ok
    except Exception as e:
        logger.debug("[hotset] inflight lock failed: %s", e)
        return True


def inflight_release(member: str, *, prefix: str = INFLIGHT_KEY_PREFIX) -> None:
    r = get_redis_client()
    if r is None:
        return
    try:
        r.delete(f"{prefix}{member}")
    except Exception:
        pass


def hotset_size(*, key: str | None = None) -> int:
    r = get_redis_client()
    if r is None:
        return 0
    k = key or DEFAULT_HOTSET_KEY
    try:
        return int(r.zcard(k) or 0)
    except Exception:
        return 0


def bump_from_inputs(
    datasource: str,
    connection_id: str | None,
    table_name: str,
    warmup_score: float,
) -> None:
    """Record asset in hot-set using deterministic member token (no raw table in Redis key name)."""
    member = asset_member_token(datasource, connection_id, table_name)
    touch(member, float(warmup_score) + time.time() * 1e-9)
    settings = get_settings()
    trim(settings.warmup_hotset_max_entries)
