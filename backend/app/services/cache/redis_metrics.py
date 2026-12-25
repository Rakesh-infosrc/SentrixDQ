"""
Redis-oriented observability helpers (low-cardinality only; no PII).
"""

from __future__ import annotations

from app.telemetry.metrics import (
    record_redis_compression_bytes_saved,
    record_redis_op_duration_ms,
    record_redis_op_total,
    record_redis_payload_bytes,
)


def observe_payload_shape(*, surface: str, byte_len: int, compressed: bool) -> None:
    _ = compressed
    record_redis_payload_bytes(surface=surface, byte_len=byte_len)


def observe_compression_saved(*, algorithm: str, saved_bytes: int) -> None:
    algo = algorithm if algorithm in ("zlib", "lz4", "none") else "zlib"
    record_redis_compression_bytes_saved(algorithm=algo, saved_bytes=saved_bytes)


def observe_op_timing(*, surface: str, op: str, duration_ms: float, result: str) -> None:
    record_redis_op_duration_ms(surface=surface, op=op, duration_ms=duration_ms)
    record_redis_op_total(surface=surface, op=op, result=result)
