"""Backward-compatible shim — delegates to MetadataCacheService.

Deprecated: import from app.services.cache.metadata instead.
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

from app.services.cache.metadata.service import get_metadata_cache_service

T = TypeVar("T")


def get_or_load(namespace: str, key_parts: tuple[str, ...], loader: Callable[[], T | None]) -> T | None:
    key = f"{namespace}:" + ":".join(str(p) for p in key_parts)
    return get_metadata_cache_service().get_or_load(key, namespace=namespace, loader=loader)


def invalidate(namespace: str, *key_parts: str) -> None:
    key = f"{namespace}:" + ":".join(str(p) for p in key_parts)
    get_metadata_cache_service().invalidate(key)


def invalidate_prefix(namespace: str, prefix_parts: tuple[str, ...]) -> None:
    prefix = f"{namespace}:" + ":".join(str(p) for p in prefix_parts)
    get_metadata_cache_service().invalidate_prefix(prefix)


def clear_all() -> None:
    get_metadata_cache_service().clear_all()
