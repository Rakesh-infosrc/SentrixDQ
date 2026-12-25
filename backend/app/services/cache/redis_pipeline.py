"""
Redis pipeline helpers for batched SETEX (optional, feature-flagged).
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from app.cache.redis_client import get_redis_client
from app.core.config import get_settings

logger = logging.getLogger(__name__)


def batch_setex(items: Iterable[tuple[str, str, int]]) -> int:
    """
    Execute SETEX commands, optionally via a pipeline. Returns count attempted.

    Items are ``(key, value, ttl_seconds)``.
    """
    r = get_redis_client()
    if r is None:
        return 0
    settings = get_settings()
    rows = list(items)
    if not rows:
        return 0
    if not settings.redis_pipeline_batch:
        n = 0
        for key, val, ttl in rows:
            try:
                r.setex(key, max(1, int(ttl)), val)
                n += 1
            except Exception as e:
                logger.debug("[redis_pipeline] setex failed: %s", e)
        return n

    chunk = max(1, min(int(settings.redis_pipeline_batch_size), 256))
    done = 0
    buf: list[tuple[str, str, int]] = []
    for row in rows:
        buf.append(row)
        if len(buf) >= chunk:
            done += _flush_pipeline(r, buf)
            buf = []
    if buf:
        done += _flush_pipeline(r, buf)
    return done


def _flush_pipeline(r: Any, rows: list[tuple[str, str, int]]) -> int:
    try:
        pipe = r.pipeline(transaction=False)
        for key, val, ttl in rows:
            pipe.setex(key, max(1, int(ttl)), val)
        pipe.execute()
        return len(rows)
    except Exception as e:
        logger.debug("[redis_pipeline] pipeline flush failed: %s", e)
        return 0
