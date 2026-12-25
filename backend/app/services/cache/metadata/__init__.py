"""Enterprise Metadata Serving Layer on top of Delta Lake."""

from app.services.cache.metadata import keys
from app.services.cache.metadata.invalidation import on_write
from app.services.cache.metadata.service import MetadataCacheService, get_metadata_cache_service
from app.services.cache.metadata.types import CacheStats, KeyStats, WriteEvent
from app.services.cache.metadata.ttl_policy import all_ttl_by_namespace, ttl_seconds

__all__ = [
    "MetadataCacheService",
    "get_metadata_cache_service",
    "keys",
    "on_write",
    "WriteEvent",
    "CacheStats",
    "KeyStats",
    "ttl_seconds",
    "all_ttl_by_namespace",
]
