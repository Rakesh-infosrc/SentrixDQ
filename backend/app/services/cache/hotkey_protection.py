"""
Hot-key protection via bounded sharded logical keys (no global INCR on one key).
"""

from __future__ import annotations

import hashlib


def sharded_counter_key(base: str, *, shards: int = 64, label: str = "cnt") -> str:
    """
    Map an arbitrary high-cardinality base string onto a bounded shard space.

    ``base`` must not be emitted as metric labels; use only for Redis key derivation.
    """
    sh = max(8, min(int(shards), 4096))
    h = int(hashlib.sha256(base.encode("utf-8", errors="replace")).hexdigest()[:12], 16)
    idx = h % sh
    return f"ds:shard:{label}:{idx}"
