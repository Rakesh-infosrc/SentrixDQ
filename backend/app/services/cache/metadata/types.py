"""Types for the Metadata Serving Layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class WriteEvent(str, Enum):
    RULE_UPSERT = "rule_upsert"
    RULE_DELETE = "rule_delete"
    CONFIG_SAVE = "config_save"
    CONFIG_DELETE = "config_delete"
    SCHEDULE_SAVE = "schedule_save"
    SCHEDULE_DELETE = "schedule_delete"
    CONNECTION_SAVE = "connection_save"
    CONNECTION_DELETE = "connection_delete"
    SCOPE_SAVE = "scope_save"
    EXECUTION_PERSIST = "execution_persist"
    CATALOG_REFRESH = "catalog_refresh"


@dataclass
class CacheEntry:
    value: Any
    version: int
    updated_at: float
    expires_at: float
    namespace: str
    key: str


@dataclass
class KeyStats:
    key: str
    namespace: str
    hits: int = 0


@dataclass
class CacheStats:
    enabled: bool = True
    provider: str = "memory"
    entries: int = 0
    memory_bytes: int = 0
    hits: int = 0
    misses: int = 0
    stale_served: int = 0
    refreshes: int = 0
    refresh_failures: int = 0
    refresh_duration_ms_total: float = 0.0
    warehouse_queries_avoided: int = 0
    refresh_queue_length: int = 0

    @property
    def hit_ratio(self) -> float:
        total = self.hits + self.misses
        if total <= 0:
            return 0.0
        return round(self.hits / total, 4)

    @property
    def avg_refresh_ms(self) -> float:
        if self.refreshes <= 0:
            return 0.0
        return round(self.refresh_duration_ms_total / self.refreshes, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "entries": self.entries,
            "memory_bytes": self.memory_bytes,
            "hits": self.hits,
            "misses": self.misses,
            "hit_ratio": self.hit_ratio,
            "stale_served": self.stale_served,
            "refreshes": self.refreshes,
            "refresh_failures": self.refresh_failures,
            "avg_refresh_ms": self.avg_refresh_ms,
            "refresh_queue_length": self.refresh_queue_length,
            "warehouse_queries_avoided": self.warehouse_queries_avoided,
        }


@dataclass
class _KeyMetrics:
    hits: int = 0
