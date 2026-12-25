"""
Per-request (and per-operation) cache for Unity Catalog lineage and DESCRIBE DETAIL.

Dedupes repeated ``system.access.table_lineage`` and ``DESCRIBE DETAIL`` calls for the
same table within one HTTP request or one background refresh operation.
"""

from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_CACHE: ContextVar["RequestLineageCache | None"] = ContextVar("request_lineage_cache", default=None)


def _norm_table(table_name: str) -> str:
    return (table_name or "").strip().lower()


def _norm_conn(connection_id: str) -> str:
    return (connection_id or "").strip().lower() or "default"


class RequestLineageCache:
    """In-memory cache keyed by connection + table + query kind."""

    __slots__ = ("_data", "_stats")

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._stats: dict[str, int] = {"hits": 0, "misses": 0}

    def upstream_key(self, connection_id: str, table_name: str) -> str:
        return f"upstream:{_norm_conn(connection_id)}:{_norm_table(table_name)}"

    def downstream_key(self, connection_id: str, table_name: str) -> str:
        return f"downstream:{_norm_conn(connection_id)}:{_norm_table(table_name)}"

    def describe_detail_key(self, connection_id: str, table_name: str) -> str:
        return f"describe_detail:{_norm_conn(connection_id)}:{_norm_table(table_name)}"

    def table_metadata_key(self, connection_id: str, table_name: str) -> str:
        return f"table_metadata:{_norm_conn(connection_id)}:{_norm_table(table_name)}"

    def get(self, key: str) -> Any:
        if key in self._data:
            self._stats["hits"] += 1
            return self._data[key]
        self._stats["misses"] += 1
        return _MISSING

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def stats(self) -> dict[str, int]:
        return dict(self._stats)

    def query_count(self) -> int:
        """Approximate UC/SQL queries avoided (cache entries populated)."""
        prefixes = ("upstream:", "downstream:", "describe_detail:", "table_metadata:")
        return sum(1 for k in self._data if k.startswith(prefixes))


class _Missing:
    pass


_MISSING = _Missing()


def get_request_lineage_cache() -> RequestLineageCache | None:
    return _CACHE.get()


def activate_request_lineage_cache() -> tuple[RequestLineageCache, Token]:
    cache = RequestLineageCache()
    token = _CACHE.set(cache)
    return cache, token


def deactivate_request_lineage_cache(token: Token) -> None:
    _CACHE.reset(token)


@contextmanager
def request_lineage_cache_scope() -> Iterator[RequestLineageCache]:
    """Use for background jobs that perform multiple LineageService calls."""
    cache, token = activate_request_lineage_cache()
    try:
        yield cache
    finally:
        deactivate_request_lineage_cache(token)


def edge_id(connection_id: str, source: str, target: str, edge_type: str = "table") -> str:
    raw = f"{_norm_conn(connection_id)}|{source.lower()}|{target.lower()}|{edge_type}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def persist_lineage_edges_delta(
    *,
    connection_id: str,
    table_name: str,
    upstream_ids: list[str],
    downstream_ids: list[str],
) -> None:
    """Best-effort MERGE into ``catalog.lineage_edges`` when platform is Databricks."""
    try:
        from app.core.config import get_settings

        if get_settings().platform.value != "databricks":
            return
        from app.providers.databricks.delta_store import DatabricksDeltaStore, utc_now_iso

        store = DatabricksDeltaStore("catalog", "lineage_edges", key_column="edge_id")
        anchor = (table_name or "").strip()
        conn = (connection_id or "").strip()
        observed = utc_now_iso()
        rows: list[dict[str, Any]] = []
        for src in upstream_ids:
            src = str(src).strip()
            if not src:
                continue
            eid = edge_id(conn, src, anchor, "upstream")
            rows.append(
                {
                    "edge_id": eid,
                    "connection_id": conn,
                    "source_table": src,
                    "target_table": anchor,
                    "edge_type": "upstream",
                    "observed_at": observed,
                    "document_json": {"source": src, "target": anchor, "direction": "upstream"},
                }
            )
        for tgt in downstream_ids:
            tgt = str(tgt).strip()
            if not tgt:
                continue
            eid = edge_id(conn, anchor, tgt, "downstream")
            rows.append(
                {
                    "edge_id": eid,
                    "connection_id": conn,
                    "source_table": anchor,
                    "target_table": tgt,
                    "edge_type": "downstream",
                    "observed_at": observed,
                    "document_json": {"source": anchor, "target": tgt, "direction": "downstream"},
                }
            )
        if not rows:
            return
        for row in rows:
            eid = row["edge_id"]
            doc = dict(row["document_json"])
            typed = {
                "connection_id": row["connection_id"],
                "source_table": row["source_table"],
                "target_table": row["target_table"],
                "edge_type": row["edge_type"],
                "observed_at": row["observed_at"],
            }
            store.upsert(eid, doc, typed_values=typed)
    except Exception as e:
        logger.debug("[lineage_cache] catalog.lineage_edges persist skipped: %s", e)


def materialize_lineage_snapshot_from_ids(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    upstream_ids: list[str],
    downstream_ids: list[str],
    reason: str = "request_cache",
    lineage_dag: dict[str, Any] | None = None,
    pipeline: dict[str, Any] | None = None,
) -> None:
    """Write upstream/downstream IDs to ``snapshots.lineage_snapshots`` (best-effort)."""
    try:
        from app.core.config import get_settings
        from app.core.container import get_snapshot_repository

        settings = get_settings()
        snapshots = get_snapshot_repository()
        ttl = int(settings.lineage_snapshot_ttl_seconds or snapshots.default_lineage_ttl_sec)
        payload: dict[str, Any] = {
            "upstream_table_ids": list(dict.fromkeys(upstream_ids)),
            "downstream_table_ids": list(dict.fromkeys(downstream_ids)),
            "lineage_version": 1,
            "refresh_reason": reason,
        }
        if lineage_dag:
            payload["lineage_dag"] = lineage_dag
        if pipeline:
            payload["pipeline"] = pipeline
        snapshots.materialize_lineage_snapshot(
            datasource,
            (connection_id or "").strip(),
            table_name.strip(),
            settings.environment.value,
            payload,
            ttl_seconds=ttl,
            last_refresh_reason=reason,
        )
        persist_lineage_edges_delta(
            connection_id=connection_id,
            table_name=table_name,
            upstream_ids=upstream_ids,
            downstream_ids=downstream_ids,
        )
    except Exception as e:
        logger.debug("[lineage_cache] lineage_snapshots persist skipped: %s", e)
