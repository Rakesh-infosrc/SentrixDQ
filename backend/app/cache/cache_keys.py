"""
Redis / CDN-style cache key conventions.

Pattern: asset:{datasource}:{connection}:{table}:{slice}

Use lowercase datasource and stable connection scope (empty → ``none``).
"""

from __future__ import annotations


def _norm_ds(datasource: str) -> str:
    return (datasource or "").strip().lower() or "unknown"


def _norm_conn(connection_id: str | None) -> str:
    v = (connection_id or "").strip()
    return v if v else "none"


def _norm_table(table_name: str) -> str:
    return (table_name or "").strip()


def asset_drilldown_redis_key(datasource: str, connection_id: str | None, table_name: str) -> str:
    """Full governance drilldown blob (same shape as Firestore payload + optional _meta)."""
    return f"asset:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}:drilldown_full"


def asset_lineage_redis_key(datasource: str, connection_id: str | None, table_name: str) -> str:
    """Precomputed lineage summary / graph (Phase 2 extension)."""
    return f"asset:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}:lineage"


def lineage_snapshot_redis_key(env: str, datasource: str, connection_id: str | None, table_name: str) -> str:
    """Modular lineage snapshot blob (Phase 3); includes env for isolation across deploys."""
    e = (env or "").strip().upper() or "DEV"
    return f"lineage:{e}:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}"


def upstream_health_redis_key(env: str, datasource: str, connection_id: str | None, table_name: str) -> str:
    """Upstream table DQ health blob (tables schedule panel); isolated by env."""
    e = (env or "").strip().upper() or "DEV"
    return f"upstream-health:{e}:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}"


def column_lineage_snapshot_redis_key(
    env: str, datasource: str, connection_id: str | None, table_name: str, columns_key: str
) -> str:
    """Column-set lineage snapshot (sorted columns fingerprint)."""
    e = (env or "").strip().upper() or "DEV"
    ck = (columns_key or "").strip().lower()
    return f"column-lineage:{e}:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}:{ck}"


def asset_business_impact_redis_key(datasource: str, connection_id: str | None, table_name: str) -> str:
    return f"asset:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}:business_impact"


def asset_orchestration_redis_key(datasource: str, connection_id: str | None, table_name: str) -> str:
    return f"asset:{_norm_ds(datasource)}:{_norm_conn(connection_id)}:{_norm_table(table_name)}:orchestration"


def cache_warmup_queue_key() -> str:
    """Redis list / stream key for worker-driven warmup (Phase 2)."""
    return "queue:cache_warmup:v1"
