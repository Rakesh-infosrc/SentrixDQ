"""
Low-cardinality label constants and validation for dashboard-safe OTEL metrics.

Never add table names, connection UUIDs, or unbounded IDs as metric labels.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# --- Worker / queue / surface (bounded enums) ---

WORKER_SNAPSHOT = "snapshot"
WORKER_LINEAGE = "lineage"
WORKER_COLUMN_LINEAGE = "column_lineage"
ALLOWED_WORKERS = frozenset({WORKER_SNAPSHOT, WORKER_LINEAGE, WORKER_COLUMN_LINEAGE})

SURFACE_ASSET_DRILLDOWN = "asset_drilldown"
SURFACE_LINEAGE = "lineage"
SURFACE_COLUMN_LINEAGE = "column_lineage"
SURFACE_UPSTREAM_HEALTH = "upstream_health"
ALLOWED_SURFACES = frozenset(
    {SURFACE_ASSET_DRILLDOWN, SURFACE_LINEAGE, SURFACE_COLUMN_LINEAGE, SURFACE_UPSTREAM_HEALTH}
)

QUEUE_DRILLDOWN = "drilldown"
QUEUE_LINEAGE = "lineage"
QUEUE_COLUMN_LINEAGE = "column_lineage"
ALLOWED_QUEUES = frozenset({QUEUE_DRILLDOWN, QUEUE_LINEAGE, QUEUE_COLUMN_LINEAGE})

RESULT_OK = "ok"
RESULT_ERROR = "error"
RESULT_MISS = "miss"
RESULT_FAIL = "fail"
ALLOWED_RESULTS = frozenset({RESULT_OK, RESULT_ERROR, RESULT_MISS, RESULT_FAIL})

REDIS_OP_GET = "get"
REDIS_OP_SET = "set"
REDIS_OP_DELETE = "delete"
ALLOWED_REDIS_OPS = frozenset({REDIS_OP_GET, REDIS_OP_SET, REDIS_OP_DELETE})

UC_PHASE_TABLE_LINEAGE = "table_lineage_uc"
UC_PHASE_COLUMN_LINEAGE = "column_lineage_uc"
ALLOWED_UC_PHASES = frozenset({UC_PHASE_TABLE_LINEAGE, UC_PHASE_COLUMN_LINEAGE})

# Keys allowed on any custom counter/histogram (extend carefully)
ALLOWED_LABEL_KEYS_COMMON = frozenset(
    {
        "worker",
        "result",
        "surface",
        "kind",
        "queue",
        "http.method",
        "http.status_code",
        "op",
        "phase",
        "size_class",
    }
)


def _sanitize_token(raw: str, *, max_len: int = 64) -> str:
    s = (raw or "").strip().lower()
    if not s:
        return "unknown"
    out = []
    for ch in s[:max_len]:
        if ch.isalnum() or ch in ("_", "-", "."):
            out.append(ch)
        else:
            out.append("_")
    return "".join(out) or "unknown"


def validate_worker(worker: str) -> str:
    w = _sanitize_token(worker)
    if w not in ALLOWED_WORKERS:
        logger.debug("[telemetry] coercing unknown worker=%r to %s", worker, WORKER_SNAPSHOT)
        return WORKER_SNAPSHOT
    return w


def validate_surface(surface: str) -> str:
    s = _sanitize_token(surface)
    if s not in ALLOWED_SURFACES:
        return SURFACE_ASSET_DRILLDOWN
    return s


def validate_queue(queue: str) -> str:
    q = _sanitize_token(queue)
    if q not in ALLOWED_QUEUES:
        return QUEUE_DRILLDOWN
    return q


def validate_result(result: str) -> str:
    r = _sanitize_token(result)
    if r in ("ok", "success"):
        return RESULT_OK
    if r in ("error", "err"):
        return RESULT_ERROR
    if r == "miss":
        return RESULT_MISS
    if r in ("fail", "failed"):
        return RESULT_FAIL
    return r[:32]


def validate_redis_op(op: str) -> str:
    o = _sanitize_token(op)
    if o not in ALLOWED_REDIS_OPS:
        return REDIS_OP_GET
    return o


def validate_uc_phase(phase: str) -> str:
    p = _sanitize_token(phase, max_len=48)
    if p not in ALLOWED_UC_PHASES:
        return UC_PHASE_TABLE_LINEAGE
    return p


def redis_payload_size_class(byte_len: int) -> str:
    """Bucket payload sizes for histogram labels (low cardinality)."""
    n = int(byte_len)
    if n <= 4096:
        return "small"
    if n <= 65536:
        return "medium"
    if n <= 524288:
        return "large"
    return "xlarge"


def lineage_graph_size_class(edge_count: int) -> str:
    e = int(edge_count)
    if e <= 25:
        return "xs"
    if e <= 100:
        return "sm"
    if e <= 500:
        return "md"
    if e <= 2000:
        return "lg"
    return "xl"


def filter_labels(labels: dict[str, Any] | None, *, allowed: frozenset[str]) -> dict[str, str]:
    """Drop unknown keys and coerce values to short strings."""
    if not labels:
        return {}
    out: dict[str, str] = {}
    for k, v in labels.items():
        if k not in allowed:
            continue
        if v is None:
            continue
        out[str(k)] = str(v)[:128]
    return out
