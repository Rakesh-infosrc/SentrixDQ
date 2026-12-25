"""
Optional Redis client (lazy singleton).

Disabled when ``REDIS_ENABLED`` is false or ``REDIS_URL`` is unset.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings

if TYPE_CHECKING:
    from redis import Redis

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_client: Any | None = False  # False = uninitialized; None = disabled


def get_redis_client() -> Any | None:
    """
    Return a sync ``redis.Redis`` client or ``None`` if caching is disabled / unavailable.
    """
    global _client
    with _lock:
        if _client is not False:
            return _client
        settings = get_settings()
        if not settings.redis_enabled or not (settings.redis_url or "").strip():
            _client = None
            return None
        try:
            from redis import Redis
        except ImportError:
            logger.warning("[redis] redis package not installed; caching disabled")
            _client = None
            return None
        try:
            _client = Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_timeout=settings.redis_socket_timeout_sec,
                socket_connect_timeout=settings.redis_socket_timeout_sec,
            )
            _client.ping()
            logger.info("[redis] connected (drilldown cache layer enabled)")
        except Exception as e:
            logger.warning("[redis] connection failed, continuing without Redis: %s", e)
            _client = None
        return _client


def reset_redis_client_for_tests() -> None:
    global _client
    with _lock:
        if _client not in (None, False):
            try:
                _client.close()
            except Exception:
                pass
        _client = False
