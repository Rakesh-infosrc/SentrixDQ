"""MetadataCacheService — enterprise Metadata Serving Layer singleton."""

from __future__ import annotations

import copy
import logging
import threading
import time
from functools import lru_cache
from typing import Any, Callable, TypeVar

from app.core.config import get_settings
from app.services.cache.metadata.providers.memory import MemoryCacheProvider
from app.services.cache.metadata.providers.redis import RedisCacheProvider
from app.services.cache.metadata.refresh import BackgroundRefreshExecutor
from app.services.cache.metadata.ttl_policy import all_ttl_by_namespace, ttl_seconds
from app.services.cache.metadata.types import CacheEntry, CacheStats, KeyStats, _KeyMetrics

logger = logging.getLogger(__name__)

T = TypeVar("T")

_SENTINEL = object()


def _copy_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return copy.deepcopy(value)
    return value


class MetadataCacheService:
    def __init__(self) -> None:
        settings = get_settings()
        provider_name = str(getattr(settings, "dq_cache_provider", "memory") or "memory").lower()
        max_entries = int(getattr(settings, "dq_cache_max_entries", 10000) or 10000)
        if provider_name == "redis":
            self._provider = RedisCacheProvider()
        else:
            self._provider = MemoryCacheProvider(max_entries=max_entries)
        self._lock = threading.RLock()
        self._versions: dict[str, int] = {}
        self._key_metrics: dict[str, _KeyMetrics] = {}
        self._stats = CacheStats(provider=self._provider.name)
        self._miss_inflight: dict[str, threading.Event] = {}
        self._refresh = BackgroundRefreshExecutor(
            self,
            max_workers=int(getattr(settings, "dq_cache_refresh_max_workers", 4) or 4),
            timeout_sec=float(getattr(settings, "dq_cache_refresh_timeout_sec", 60) or 60),
            retry_seconds=float(getattr(settings, "dq_cache_refresh_retry_seconds", 30) or 30),
            max_retries=int(getattr(settings, "dq_cache_refresh_max_retries", 3) or 3),
        )

    @property
    def enabled(self) -> bool:
        return bool(getattr(get_settings(), "dq_metadata_cache_enabled", True))

    def get_or_load(
        self,
        key: str,
        *,
        namespace: str,
        loader: Callable[[], T | None],
        allow_none: bool = False,
    ) -> T | None:
        if not self.enabled:
            return loader()

        now = time.monotonic()
        entry = self._provider.get(key)

        if entry is not None and entry.expires_at > now:
            self._record_hit(namespace, key, stale=False)
            return _copy_value(entry.value)  # type: ignore[return-value]

        if entry is not None:
            stale_max = float(getattr(get_settings(), "dq_cache_stale_max_seconds", 3600) or 3600)
            stale_age = now - entry.expires_at
            if stale_age > stale_max:
                return self._load_miss(key, namespace=namespace, loader=loader, allow_none=allow_none)
            self._record_hit(namespace, key, stale=True)
            self._refresh.schedule(
                key,
                namespace=namespace,
                loader=loader,
                started_version=entry.version,
            )
            return _copy_value(entry.value)  # type: ignore[return-value]

        return self._load_miss(key, namespace=namespace, loader=loader, allow_none=allow_none)

    def _load_miss(
        self,
        key: str,
        *,
        namespace: str,
        loader: Callable[[], T | None],
        allow_none: bool,
    ) -> T | None:
        event: threading.Event | None = None
        is_leader = False
        with self._lock:
            if key in self._miss_inflight:
                event = self._miss_inflight[key]
            else:
                event = threading.Event()
                self._miss_inflight[key] = event
                is_leader = True

        if not is_leader and event is not None:
            event.wait(timeout=120.0)
            entry = self._provider.get(key)
            if entry is not None:
                self._record_hit(namespace, key, stale=False)
                return _copy_value(entry.value)  # type: ignore[return-value]
            return loader()

        try:
            self._record_miss(namespace, key)
            value = loader()
            if value is not None or allow_none:
                self.put(key, value, namespace=namespace)
            return value
        finally:
            with self._lock:
                ev = self._miss_inflight.pop(key, None)
            if ev is not None:
                ev.set()

    def put(self, key: str, value: Any, *, namespace: str, version: int | None = None) -> None:
        now = time.monotonic()
        with self._lock:
            next_version = version if version is not None else self._versions.get(key, 0) + 1
            self._versions[key] = next_version
        entry = CacheEntry(
            value=value,
            version=next_version,
            updated_at=now,
            expires_at=now + ttl_seconds(namespace),
            namespace=namespace,
            key=key,
        )
        self._provider.set(entry)

    def apply_refresh_result(
        self,
        key: str,
        value: Any,
        *,
        namespace: str,
        started_version: int,
    ) -> bool:
        if value is None:
            return False
        current = self._provider.get(key)
        if current is not None and current.version > started_version:
            return False
        with self._lock:
            live_version = self._versions.get(key, started_version)
            if live_version > started_version:
                return False
            next_version = live_version + 1
            self._versions[key] = next_version
        now = time.monotonic()
        entry = CacheEntry(
            value=value,
            version=next_version,
            updated_at=now,
            expires_at=now + ttl_seconds(namespace),
            namespace=namespace,
            key=key,
        )
        self._provider.set(entry)
        return True

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._versions[key] = self._versions.get(key, 0) + 1
        self._provider.delete(key)

    def invalidate_prefix(self, prefix: str) -> int:
        with self._lock:
            for k in self._provider.list_keys():
                if k.startswith(prefix):
                    self._versions[k] = self._versions.get(k, 0) + 1
        return self._provider.delete_prefix(prefix)

    def clear_all(self) -> None:
        with self._lock:
            self._versions.clear()
            self._key_metrics.clear()
        self._provider.clear()

    def get_stats(self) -> CacheStats:
        stats = CacheStats(
            enabled=self.enabled,
            provider=self._provider.name,
            entries=self._provider.entry_count(),
            memory_bytes=self._provider.approximate_memory_bytes(),
            hits=self._stats.hits,
            misses=self._stats.misses,
            stale_served=self._stats.stale_served,
            refreshes=self._stats.refreshes,
            refresh_failures=self._stats.refresh_failures,
            refresh_duration_ms_total=self._stats.refresh_duration_ms_total,
            warehouse_queries_avoided=self._stats.warehouse_queries_avoided,
            refresh_queue_length=self._refresh.queue_length(),
        )
        return stats

    def get_top_keys(self, limit: int = 20) -> list[KeyStats]:
        with self._lock:
            items = sorted(
                self._key_metrics.items(),
                key=lambda kv: kv[1].hits,
                reverse=True,
            )[:limit]
        out: list[KeyStats] = []
        for key, metrics in items:
            entry = self._provider.get(key)
            ns = entry.namespace if entry else "unknown"
            out.append(KeyStats(key=key, namespace=ns, hits=metrics.hits))
        return out

    def diagnostics_payload(self) -> dict[str, Any]:
        stats = self.get_stats()
        payload = stats.to_dict()
        payload["ttl_by_namespace"] = all_ttl_by_namespace()
        payload["top_keys"] = [
            {"key": k.key, "namespace": k.namespace, "hits": k.hits} for k in self.get_top_keys()
        ]
        return payload

    def record_refresh_success(self, namespace: str, duration_ms: float) -> None:
        self._stats.refreshes += 1
        self._stats.refresh_duration_ms_total += duration_ms
        self._emit_refresh_metric(namespace, "success", duration_ms)

    def record_refresh_failure(self, namespace: str) -> None:
        self._stats.refresh_failures += 1
        self._emit_refresh_metric(namespace, "failure", 0.0)

    def _record_hit(self, namespace: str, key: str, *, stale: bool) -> None:
        self._stats.hits += 1
        self._stats.warehouse_queries_avoided += 1
        with self._lock:
            m = self._key_metrics.setdefault(key, _KeyMetrics())
            m.hits += 1
        if stale:
            self._stats.stale_served += 1
        self._emit_hit_metric(namespace, stale=stale)

    def _record_miss(self, namespace: str, key: str) -> None:
        self._stats.misses += 1
        with self._lock:
            self._key_metrics.setdefault(key, _KeyMetrics())
        self._emit_miss_metric(namespace)

    def _emit_hit_metric(self, namespace: str, *, stale: bool) -> None:
        try:
            from app.telemetry.metrics import record_metadata_cache_hit

            record_metadata_cache_hit(namespace=namespace, stale=stale)
        except Exception:
            pass

    def _emit_miss_metric(self, namespace: str) -> None:
        try:
            from app.telemetry.metrics import record_metadata_cache_miss

            record_metadata_cache_miss(namespace=namespace)
        except Exception:
            pass

    def _emit_refresh_metric(self, namespace: str, outcome: str, duration_ms: float) -> None:
        try:
            from app.telemetry.metrics import record_metadata_cache_refresh

            record_metadata_cache_refresh(namespace=namespace, outcome=outcome, duration_ms=duration_ms)
        except Exception:
            pass


@lru_cache(maxsize=1)
def get_metadata_cache_service() -> MetadataCacheService:
    return MetadataCacheService()
