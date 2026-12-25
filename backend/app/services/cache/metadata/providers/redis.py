"""Redis cache provider stub — future multi-instance support."""

from __future__ import annotations

import logging

from app.services.cache.metadata.types import CacheEntry

logger = logging.getLogger(__name__)


class RedisCacheProvider:
    """Stub: not enabled until fully implemented."""

    name = "redis"

    def __init__(self) -> None:
        logger.warning(
            "RedisCacheProvider is a stub; set DQ_CACHE_PROVIDER=memory or implement Redis provider."
        )

    def get(self, key: str) -> CacheEntry | None:
        return None

    def set(self, entry: CacheEntry) -> None:
        return None

    def delete(self, key: str) -> bool:
        return False

    def delete_prefix(self, prefix: str) -> int:
        return 0

    def clear(self) -> None:
        return None

    def entry_count(self) -> int:
        return 0

    def approximate_memory_bytes(self) -> int:
        return 0

    def list_keys(self) -> list[str]:
        return []
