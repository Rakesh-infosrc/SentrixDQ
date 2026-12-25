"""In-memory cache provider."""

from __future__ import annotations

import sys
import threading
from typing import Any

from app.services.cache.metadata.types import CacheEntry


class MemoryCacheProvider:
    name = "memory"

    def __init__(self, *, max_entries: int = 10000) -> None:
        self._lock = threading.RLock()
        self._entries: dict[str, CacheEntry] = {}
        self._max_entries = max(100, int(max_entries))

    def get(self, key: str) -> CacheEntry | None:
        with self._lock:
            return self._entries.get(key)

    def set(self, entry: CacheEntry) -> None:
        with self._lock:
            if len(self._entries) >= self._max_entries and entry.key not in self._entries:
                self._evict_one()
            self._entries[entry.key] = entry

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._entries.pop(key, None) is not None

    def delete_prefix(self, prefix: str) -> int:
        with self._lock:
            to_remove = [k for k in self._entries if k.startswith(prefix)]
            for k in to_remove:
                del self._entries[k]
            return len(to_remove)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def entry_count(self) -> int:
        with self._lock:
            return len(self._entries)

    def approximate_memory_bytes(self) -> int:
        with self._lock:
            total = sys.getsizeof(self._entries)
            for entry in self._entries.values():
                total += sys.getsizeof(entry)
                total += sys.getsizeof(entry.key)
                total += sys.getsizeof(entry.value)
            return total

    def list_keys(self) -> list[str]:
        with self._lock:
            return list(self._entries.keys())

    def _evict_one(self) -> None:
        if not self._entries:
            return
        oldest_key = min(self._entries, key=lambda k: self._entries[k].updated_at)
        del self._entries[oldest_key]
