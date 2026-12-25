"""Minimal OTEL metrics (counters / histogram). Fail-open; no-op when disabled."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_meter: Any = None
_api_request_counter: Any = None
_worker_job_counter: Any = None
_refresh_published_counter: Any = None
_worker_duration_hist: Any = None
_refresh_total_counter: Any = None
_deferred_response_counter: Any = None
_stale_response_counter: Any = None
_drilldown_read_mode_counter: Any = None
_queue_publish_counter: Any = None
_redis_op_counter: Any = None
_redis_op_duration_hist: Any = None
_redis_payload_bytes_hist: Any = None
_lineage_uc_duration_hist: Any = None
_lineage_complexity_hist: Any = None
_freshness_eval_batch_counter: Any = None
_freshness_sla_breached_counter: Any = None
_warmup_job_counter: Any = None
_warmup_duration_hist: Any = None
_warmup_hotset_entries_hist: Any = None
_lineage_delta_job_counter: Any = None
_lineage_partition_edges_hist: Any = None
_lineage_delta_duration_hist: Any = None
_redis_compression_bytes_saved_counter: Any = None
_metadata_cache_hits_counter: Any = None
_metadata_cache_misses_counter: Any = None
_metadata_cache_stale_counter: Any = None
_metadata_cache_refreshes_counter: Any = None
_metadata_cache_refresh_duration_hist: Any = None
_metadata_cache_warehouse_avoided_counter: Any = None


def _noop_add(*_a: Any, **_k: Any) -> None:
    return None


def init_metrics() -> None:
    """Register meters and instruments. Safe to call once after MeterProvider is set."""
    global _meter, _api_request_counter, _worker_job_counter, _refresh_published_counter, _worker_duration_hist
    global _refresh_total_counter, _deferred_response_counter, _stale_response_counter
    global _drilldown_read_mode_counter
    global _queue_publish_counter, _redis_op_counter, _redis_op_duration_hist, _redis_payload_bytes_hist
    global _lineage_uc_duration_hist, _lineage_complexity_hist
    global _freshness_eval_batch_counter, _freshness_sla_breached_counter
    global _warmup_job_counter, _warmup_duration_hist, _warmup_hotset_entries_hist
    global _lineage_delta_job_counter, _lineage_partition_edges_hist, _lineage_delta_duration_hist
    global _redis_compression_bytes_saved_counter
    global _metadata_cache_hits_counter, _metadata_cache_misses_counter, _metadata_cache_stale_counter
    global _metadata_cache_refreshes_counter, _metadata_cache_refresh_duration_hist
    global _metadata_cache_warehouse_avoided_counter
    if _meter is not None:
        return
    try:
        from app.telemetry.otel_setup import is_otel_enabled

        if not is_otel_enabled():
            _meter = object()
            _api_request_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _worker_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _refresh_published_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _worker_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _refresh_total_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _deferred_response_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _stale_response_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _drilldown_read_mode_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _queue_publish_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _redis_op_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _redis_op_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _redis_payload_bytes_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _lineage_uc_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _lineage_complexity_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _freshness_eval_batch_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _freshness_sla_breached_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _warmup_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _warmup_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _warmup_hotset_entries_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _lineage_delta_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _lineage_partition_edges_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _lineage_delta_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _redis_compression_bytes_saved_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _metadata_cache_hits_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _metadata_cache_misses_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _metadata_cache_stale_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _metadata_cache_refreshes_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            _metadata_cache_refresh_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
            _metadata_cache_warehouse_avoided_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
            return
    except Exception:
        pass
    try:
        from opentelemetry import metrics

        _meter = metrics.get_meter(__name__)
        _api_request_counter = _meter.create_counter(
            "ds_api_request_total",
            description="HTTP API requests (low-cardinality labels only).",
        )
        _worker_job_counter = _meter.create_counter(
            "ds_worker_job_total",
            description="Worker jobs completed.",
        )
        _refresh_published_counter = _meter.create_counter(
            "ds_refresh_published_total",
            description="Pub/Sub refresh publishes.",
        )
        _worker_duration_hist = _meter.create_histogram(
            "ds_worker_duration_ms",
            description="Worker job wall duration in milliseconds.",
            unit="ms",
        )
        _refresh_total_counter = _meter.create_counter(
            "ds_refresh_total",
            description="Snapshot/lineage refresh jobs completed (worker).",
        )
        _deferred_response_counter = _meter.create_counter(
            "ds_deferred_response_total",
            description="API responses served in deferred mode (low-cardinality surface label).",
        )
        _stale_response_counter = _meter.create_counter(
            "ds_stale_response_total",
            description="API responses served from stale snapshot (low-cardinality surface label).",
        )
        _drilldown_read_mode_counter = _meter.create_counter(
            "ds_drilldown_read_mode_total",
            description="Drilldown/lineage resolve outcomes (read_mode label, no table names).",
        )
        _queue_publish_counter = _meter.create_counter(
            "ds_queue_publish_total",
            description="Pub/Sub refresh publish attempts (queue = refresh channel).",
        )
        _redis_op_counter = _meter.create_counter(
            "ds_redis_op_total",
            description="Redis operations (low-cardinality surface + op + result).",
        )
        _redis_op_duration_hist = _meter.create_histogram(
            "ds_redis_op_duration_ms",
            description="Redis client operation duration in milliseconds.",
            unit="ms",
        )
        _redis_payload_bytes_hist = _meter.create_histogram(
            "ds_redis_payload_bytes",
            description="Approximate serialized payload size written to Redis.",
            unit="By",
        )
        _lineage_uc_duration_hist = _meter.create_histogram(
            "ds_lineage_uc_duration_ms",
            description="Unity Catalog extraction phase duration in milliseconds.",
            unit="ms",
        )
        _lineage_complexity_hist = _meter.create_histogram(
            "ds_lineage_refresh_units",
            description="Lineage refresh complexity (edge count or column batch size, no table labels).",
            unit="1",
        )
        _freshness_eval_batch_counter = _meter.create_counter(
            "ds_freshness_eval_batch_total",
            description="Freshness evaluator batch runs (result = ok|skip|error).",
        )
        _freshness_sla_breached_counter = _meter.create_counter(
            "ds_freshness_sla_breached_total",
            description="Snapshots near or past SLA ratio threshold (tier = near|breach).",
        )
        _warmup_job_counter = _meter.create_counter(
            "ds_warmup_job_total",
            description="Cache warmup worker jobs (result = ok|skip|deduped|error).",
        )
        _warmup_duration_hist = _meter.create_histogram(
            "ds_warmup_duration_ms",
            description="Cache warmup job wall duration in milliseconds.",
            unit="ms",
        )
        _warmup_hotset_entries_hist = _meter.create_histogram(
            "ds_warmup_hotset_entries",
            description="Observed warmup hot-set cardinality (no asset labels).",
            unit="1",
        )
        _lineage_delta_job_counter = _meter.create_counter(
            "ds_lineage_delta_job_total",
            description="Incremental lineage delta jobs (result = ok|fallback_full|skip|error).",
        )
        _lineage_partition_edges_hist = _meter.create_histogram(
            "ds_lineage_partition_edges",
            description="Edge units processed in lineage delta path (bucketed counts, no table labels).",
            unit="1",
        )
        _lineage_delta_duration_hist = _meter.create_histogram(
            "ds_lineage_delta_duration_ms",
            description="Incremental lineage delta job duration in milliseconds.",
            unit="ms",
        )
        _redis_compression_bytes_saved_counter = _meter.create_counter(
            "ds_redis_compression_bytes_saved_total",
            description="Bytes saved by Redis payload compression (algorithm label).",
            unit="By",
        )
        _metadata_cache_hits_counter = _meter.create_counter(
            "ds_metadata_cache_hits_total",
            description="Metadata cache hits (namespace + fresh|stale).",
        )
        _metadata_cache_misses_counter = _meter.create_counter(
            "ds_metadata_cache_misses_total",
            description="Metadata cache misses.",
        )
        _metadata_cache_stale_counter = _meter.create_counter(
            "ds_metadata_cache_stale_served_total",
            description="Metadata cache stale responses served.",
        )
        _metadata_cache_refreshes_counter = _meter.create_counter(
            "ds_metadata_cache_refreshes_total",
            description="Metadata cache background refreshes.",
        )
        _metadata_cache_refresh_duration_hist = _meter.create_histogram(
            "ds_metadata_cache_refresh_duration_ms",
            description="Metadata cache refresh duration in milliseconds.",
            unit="ms",
        )
        _metadata_cache_warehouse_avoided_counter = _meter.create_counter(
            "ds_metadata_cache_warehouse_queries_avoided_total",
            description="Warehouse reads avoided by metadata cache.",
        )
    except Exception as e:
        logger.warning("[otel] metrics init failed (continuing without metrics): %s", e)
        _meter = object()
        _api_request_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _worker_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _refresh_published_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _worker_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _refresh_total_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _deferred_response_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _stale_response_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _queue_publish_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _redis_op_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _redis_op_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _redis_payload_bytes_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _lineage_uc_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _lineage_complexity_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _freshness_eval_batch_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _freshness_sla_breached_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _warmup_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _warmup_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _warmup_hotset_entries_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _lineage_delta_job_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _lineage_partition_edges_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _lineage_delta_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _redis_compression_bytes_saved_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _metadata_cache_hits_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _metadata_cache_misses_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _metadata_cache_stale_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _metadata_cache_refreshes_counter = type("_C", (), {"add": staticmethod(_noop_add)})()
        _metadata_cache_refresh_duration_hist = type("_H", (), {"record": staticmethod(_noop_add)})()
        _metadata_cache_warehouse_avoided_counter = type("_C", (), {"add": staticmethod(_noop_add)})()


def record_api_request(*, method: str, status_code: int) -> None:
    try:
        init_metrics()
        if _api_request_counter is not None and hasattr(_api_request_counter, "add"):
            _api_request_counter.add(1, {"http.method": method, "http.status_code": str(status_code)})
    except Exception:
        pass


def record_worker_job(*, worker: str, result: str) -> None:
    try:
        init_metrics()
        if _worker_job_counter is not None and hasattr(_worker_job_counter, "add"):
            _worker_job_counter.add(1, {"worker": worker, "result": result})
    except Exception:
        pass


def record_refresh_published(*, kind: str, result: str) -> None:
    try:
        init_metrics()
        if _refresh_published_counter is not None and hasattr(_refresh_published_counter, "add"):
            _refresh_published_counter.add(1, {"kind": kind, "result": result})
    except Exception:
        pass


def record_worker_duration_ms(*, worker: str, duration_ms: float) -> None:
    try:
        init_metrics()
        if _worker_duration_hist is not None and hasattr(_worker_duration_hist, "record"):
            _worker_duration_hist.record(duration_ms, {"worker": worker})
    except Exception:
        pass


def record_refresh_total(*, worker: str, result: str) -> None:
    try:
        init_metrics()
        if _refresh_total_counter is not None and hasattr(_refresh_total_counter, "add"):
            _refresh_total_counter.add(1, {"worker": worker, "result": result})
    except Exception:
        pass


def record_deferred_response(*, surface: str) -> None:
    try:
        init_metrics()
        if _deferred_response_counter is not None and hasattr(_deferred_response_counter, "add"):
            _deferred_response_counter.add(1, {"surface": surface})
    except Exception:
        pass


def record_stale_response(*, surface: str) -> None:
    try:
        init_metrics()
        if _stale_response_counter is not None and hasattr(_stale_response_counter, "add"):
            _stale_response_counter.add(1, {"surface": surface})
    except Exception:
        pass


def record_drilldown_read_mode(*, endpoint: str, read_mode: str) -> None:
    """Low-cardinality counter for snapshot-first serving mix (alert on read_mode=live)."""
    try:
        init_metrics()
        if _drilldown_read_mode_counter is not None and hasattr(_drilldown_read_mode_counter, "add"):
            mode = (read_mode or "unknown").strip().lower()[:32]
            ep = (endpoint or "unknown").strip().lower()[:48]
            _drilldown_read_mode_counter.add(1, {"endpoint": ep, "read_mode": mode})
    except Exception:
        pass


def record_queue_publish_total(*, queue: str, result: str) -> None:
    try:
        init_metrics()
        if _queue_publish_counter is not None and hasattr(_queue_publish_counter, "add"):
            _queue_publish_counter.add(1, {"queue": queue, "result": result})
    except Exception:
        pass


def record_redis_op_total(*, surface: str, op: str, result: str) -> None:
    try:
        init_metrics()
        if _redis_op_counter is not None and hasattr(_redis_op_counter, "add"):
            _redis_op_counter.add(1, {"surface": surface, "op": op, "result": result})
    except Exception:
        pass


def record_redis_op_duration_ms(*, surface: str, op: str, duration_ms: float) -> None:
    try:
        init_metrics()
        if _redis_op_duration_hist is not None and hasattr(_redis_op_duration_hist, "record"):
            _redis_op_duration_hist.record(duration_ms, {"surface": surface, "op": op})
    except Exception:
        pass


def record_redis_payload_bytes(*, surface: str, byte_len: int) -> None:
    try:
        init_metrics()
        if _redis_payload_bytes_hist is not None and hasattr(_redis_payload_bytes_hist, "record"):
            _redis_payload_bytes_hist.record(float(max(0, int(byte_len))), {"surface": surface})
    except Exception:
        pass


def record_lineage_uc_duration_ms(*, phase: str, duration_ms: float) -> None:
    try:
        init_metrics()
        if _lineage_uc_duration_hist is not None and hasattr(_lineage_uc_duration_hist, "record"):
            _lineage_uc_duration_hist.record(duration_ms, {"phase": phase})
    except Exception:
        pass


def record_lineage_refresh_units(*, worker: str, units: float) -> None:
    try:
        init_metrics()
        if _lineage_complexity_hist is not None and hasattr(_lineage_complexity_hist, "record"):
            _lineage_complexity_hist.record(float(max(0.0, units)), {"worker": worker})
    except Exception:
        pass


def record_freshness_eval_batch(*, result: str) -> None:
    try:
        init_metrics()
        if _freshness_eval_batch_counter is not None and hasattr(_freshness_eval_batch_counter, "add"):
            _freshness_eval_batch_counter.add(1, {"result": result})
    except Exception:
        pass


def record_freshness_sla_breached(*, tier: str) -> None:
    try:
        init_metrics()
        if _freshness_sla_breached_counter is not None and hasattr(_freshness_sla_breached_counter, "add"):
            _freshness_sla_breached_counter.add(1, {"tier": tier})
    except Exception:
        pass


def record_warmup_job(*, result: str) -> None:
    try:
        init_metrics()
        if _warmup_job_counter is not None and hasattr(_warmup_job_counter, "add"):
            _warmup_job_counter.add(1, {"result": result})
    except Exception:
        pass


def record_warmup_duration_ms(*, duration_ms: float) -> None:
    try:
        init_metrics()
        if _warmup_duration_hist is not None and hasattr(_warmup_duration_hist, "record"):
            _warmup_duration_hist.record(duration_ms, {"component": "warmup"})
    except Exception:
        pass


def record_warmup_hotset_entries(*, entries: float) -> None:
    try:
        init_metrics()
        if _warmup_hotset_entries_hist is not None and hasattr(_warmup_hotset_entries_hist, "record"):
            _warmup_hotset_entries_hist.record(float(max(0.0, entries)), {"component": "warmup"})
    except Exception:
        pass


def record_lineage_delta_job(*, result: str) -> None:
    try:
        init_metrics()
        if _lineage_delta_job_counter is not None and hasattr(_lineage_delta_job_counter, "add"):
            _lineage_delta_job_counter.add(1, {"result": result})
    except Exception:
        pass


def record_lineage_partition_edges(*, edges: float) -> None:
    try:
        init_metrics()
        if _lineage_partition_edges_hist is not None and hasattr(_lineage_partition_edges_hist, "record"):
            _lineage_partition_edges_hist.record(float(max(0.0, edges)), {"component": "lineage_delta"})
    except Exception:
        pass


def record_lineage_delta_duration_ms(*, duration_ms: float) -> None:
    try:
        init_metrics()
        if _lineage_delta_duration_hist is not None and hasattr(_lineage_delta_duration_hist, "record"):
            _lineage_delta_duration_hist.record(duration_ms, {"component": "lineage_delta"})
    except Exception:
        pass


def record_redis_compression_bytes_saved(*, algorithm: str, saved_bytes: int) -> None:
    try:
        init_metrics()
        if _redis_compression_bytes_saved_counter is not None and hasattr(_redis_compression_bytes_saved_counter, "add"):
            _redis_compression_bytes_saved_counter.add(max(0, int(saved_bytes)), {"algorithm": algorithm})
    except Exception:
        pass


def _norm_namespace(namespace: str) -> str:
    return (namespace or "unknown").strip().lower()[:32]


def record_metadata_cache_hit(*, namespace: str, stale: bool) -> None:
    try:
        init_metrics()
        ns = _norm_namespace(namespace)
        state = "stale" if stale else "fresh"
        if _metadata_cache_hits_counter is not None and hasattr(_metadata_cache_hits_counter, "add"):
            _metadata_cache_hits_counter.add(1, {"namespace": ns, "state": state})
        if stale and _metadata_cache_stale_counter is not None and hasattr(_metadata_cache_stale_counter, "add"):
            _metadata_cache_stale_counter.add(1, {"namespace": ns})
        if _metadata_cache_warehouse_avoided_counter is not None and hasattr(_metadata_cache_warehouse_avoided_counter, "add"):
            _metadata_cache_warehouse_avoided_counter.add(1, {"namespace": ns})
    except Exception:
        pass


def record_metadata_cache_miss(*, namespace: str) -> None:
    try:
        init_metrics()
        ns = _norm_namespace(namespace)
        if _metadata_cache_misses_counter is not None and hasattr(_metadata_cache_misses_counter, "add"):
            _metadata_cache_misses_counter.add(1, {"namespace": ns})
    except Exception:
        pass


def record_metadata_cache_refresh(*, namespace: str, outcome: str, duration_ms: float) -> None:
    try:
        init_metrics()
        ns = _norm_namespace(namespace)
        oc = (outcome or "unknown").strip().lower()[:16]
        if _metadata_cache_refreshes_counter is not None and hasattr(_metadata_cache_refreshes_counter, "add"):
            _metadata_cache_refreshes_counter.add(1, {"namespace": ns, "outcome": oc})
        if outcome == "success" and _metadata_cache_refresh_duration_hist is not None and hasattr(
            _metadata_cache_refresh_duration_hist, "record"
        ):
            _metadata_cache_refresh_duration_hist.record(float(max(0.0, duration_ms)), {"namespace": ns})
    except Exception:
        pass
