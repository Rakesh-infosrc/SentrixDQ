"""
Build React-flow lineage DAGs from materialized snapshots (Phase 4).

BigQuery (and other snapshot-first warehouses) must not call Unity Catalog for widget graphs.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.services.lineage.graph_snapshot import graph_to_simple_dag
from app.services.lineage.providers.base import LineageEdge, NormalizedLineageGraph

logger = logging.getLogger(__name__)

_MAX_VISIT_TABLES = 24


def _dashboard_lineage_dag_cached(table_name: str) -> dict[str, Any] | None:
    """Read a pre-built DAG from Firestore dashboard_lineage cache (fast path)."""
    try:
        from app.services.dashboard_lineage_service import DashboardLineageService

        data = DashboardLineageService().get_lineage_for_table(table_name)
        dag = data.get("lineage_dag") if isinstance(data, dict) else None
        if isinstance(dag, dict) and (dag.get("nodes") or dag.get("edges")):
            out = dict(dag)
            out.setdefault("target", table_name)
            out.setdefault("lineage_status", "cached")
            return out
    except Exception as e:
        logger.debug("[lineage_graph] dashboard cache miss for %s: %s", table_name, e)
    return None


def read_lineage_snapshot_payload(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
) -> dict[str, Any] | None:
    from app.core.config import get_settings
    from app.cache.lineage_redis_cache import redis_get_lineage_snapshot
    from app.core.container import get_snapshot_repository

    settings = get_settings()
    snapshots = get_snapshot_repository()
    env = settings.environment.value
    conn = (connection_id or "").strip() or None

    try:
        rpayload = redis_get_lineage_snapshot(env, datasource, conn, table_name)
        if isinstance(rpayload, dict):
            return rpayload
    except Exception as e:
        logger.debug("[lineage_graph] redis read failed %s: %s", table_name, e)

    try:
        snap = snapshots.read_lineage_snapshot(datasource, conn or "", table_name)
        if snap:
            return dict(snap.get("payload") or {})
    except Exception as e:
        logger.debug("[lineage_graph] firestore read failed %s: %s", table_name, e)
    return None


def _normalize_anchor(datasource: str, table_name: str) -> str:
    ds = (datasource or "").strip().lower()
    if ds in ("bigquery", "bq"):
        from app.services.lineage.normalization.table_fqn import normalize_bq_fqn_string

        return normalize_bq_fqn_string(table_name)
    return (table_name or "").strip()


def _matches_table(a: str, b: str) -> bool:
    x = (a or "").lower().strip()
    y = (b or "").lower().strip()
    return x == y or x.endswith(f".{y}") or y.endswith(f".{x}")


def _dag_from_payload(payload: dict[str, Any], anchor: str) -> dict[str, Any]:
    dag = payload.get("lineage_dag")
    if isinstance(dag, dict) and (dag.get("edges") or dag.get("nodes")):
        out = dict(dag)
        out.setdefault("target", anchor)
        return out

    edges: list[LineageEdge] = []
    for src in payload.get("upstream_table_ids") or []:
        edges.append(LineageEdge(source=str(src), target=anchor, kind="lineage"))
    for tgt in payload.get("downstream_table_ids") or []:
        edges.append(LineageEdge(source=anchor, target=str(tgt), kind="lineage"))
    graph = NormalizedLineageGraph(nodes=[], edges=edges, provenance={"source": "snapshot_ids"})
    return graph_to_simple_dag(graph, anchor)


def _refresh_table_snapshot_sync(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
) -> None:
    from app.services.dashboard.lineage_refresh_job import (
        build_lineage_refresh_job,
        run_lineage_refresh_job_sync,
    )

    job = build_lineage_refresh_job(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        reason="kpi_graph_miss",
    )
    run_lineage_refresh_job_sync(job, refresh_correlation_id="kpi-graph")


def build_lineage_graph_from_snapshot(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    max_depth: int = 3,
    refresh_if_missing: bool = False,
) -> dict[str, Any]:
    """
    Merge snapshot DAGs for ``table_name`` and neighbors up to ``max_depth`` hops.
    """
    anchor = _normalize_anchor(datasource, table_name)
    depth_cap = max(0, min(int(max_depth), 5))

    payload = read_lineage_snapshot_payload(
        datasource=datasource,
        connection_id=connection_id,
        table_name=anchor,
    )
    if refresh_if_missing and not payload:
        try:
            _refresh_table_snapshot_sync(
                datasource=datasource,
                connection_id=connection_id,
                table_name=anchor,
            )
            payload = read_lineage_snapshot_payload(
                datasource=datasource,
                connection_id=connection_id,
                table_name=anchor,
            )
        except Exception as e:
            logger.warning("[lineage_graph] refresh failed %s: %s", anchor, e)

    if not payload:
        return {"nodes": [], "edges": [], "target": anchor}

    merged_nodes: dict[str, dict[str, Any]] = {}
    merged_edges: dict[str, dict[str, Any]] = {}
    visited: set[str] = set()

    def absorb(table: str, depth: int) -> None:
        if depth > depth_cap or len(visited) >= _MAX_VISIT_TABLES:
            return
        key = table.lower()
        if key in visited:
            return
        visited.add(key)

        pl = payload if _matches_table(table, anchor) else read_lineage_snapshot_payload(
            datasource=datasource,
            connection_id=connection_id,
            table_name=table,
        )
        if not pl:
            return

        dag = _dag_from_payload(pl, table)
        for node in dag.get("nodes") or []:
            nid = node.get("id")
            if nid:
                merged_nodes[str(nid)] = node
        for edge in dag.get("edges") or []:
            eid = edge.get("id") or f"{edge.get('source')}->{edge.get('target')}"
            merged_edges[str(eid)] = edge

        if depth >= depth_cap:
            return
        for edge in dag.get("edges") or []:
            src = edge.get("source")
            tgt = edge.get("target")
            if src and _matches_table(tgt, table):
                absorb(str(src), depth + 1)
            if tgt and _matches_table(src, table):
                absorb(str(tgt), depth + 1)

    absorb(anchor, 0)
    return {
        "nodes": list(merged_nodes.values()),
        "edges": list(merged_edges.values()),
        "target": anchor,
    }


def _resolve_lineage_execution(
    *,
    datasource: str,
    connection_id: str,
    bi_creds: dict[str, Any] | None,
) -> tuple[str, str, Any | None]:
    """
    Returns (lineage_datasource, lineage_connection_id, DatabricksLineageResolution | None).

    For ``bi_databricks_dashboards``, may map to a warehouse connection or return unavailable.
    """
    ds = (datasource or "").strip().lower()
    if ds != "bi_databricks_dashboards":
        return datasource, connection_id, None

    from app.services.bi_connectors.databricks_warehouse_link import (
        DatabricksLineageResolution,
        resolve_databricks_lineage_connection,
    )

    creds = bi_creds
    if not creds:
        from app.services.platform.store_factory import get_secret_store
        from app.services.integrations.bi_tools import normalize_bi_credentials

        raw = get_secret_store().load_secret(datasource, connection_id) or {}
        creds = normalize_bi_credentials(datasource, raw)
    else:
        creds = dict(creds)
    resolution = resolve_databricks_lineage_connection(
        bi_creds=creds,
        bi_connection_id=connection_id,
    )
    if resolution.source == "unavailable":
        return resolution.lineage_datasource, resolution.lineage_connection_id, resolution
    return resolution.lineage_datasource, resolution.lineage_connection_id, resolution


def resolve_lineage_graph(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    max_depth: int = 3,
    refresh_if_missing: bool = False,
    bi_creds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Warehouse-aware lineage graph for KPI widgets and APIs."""
    exec_ds, exec_cid, resolution = _resolve_lineage_execution(
        datasource=datasource,
        connection_id=connection_id,
        bi_creds=bi_creds,
    )
    if resolution is not None and resolution.source == "unavailable":
        from app.services.bi_connectors.databricks_warehouse_link import empty_lineage_graph

        return empty_lineage_graph(table_name, resolution)

    ds = (exec_ds or "").strip().lower()
    if ds in ("bigquery", "bq"):
        return build_lineage_graph_from_snapshot(
            datasource=ds,
            connection_id=exec_cid,
            table_name=table_name,
            max_depth=max_depth,
            refresh_if_missing=refresh_if_missing,
        )

    from app.services.lineage.request_lineage_cache import request_lineage_cache_scope
    from app.services.lineage_service import LineageService

    ds_norm = (exec_ds or "").strip().lower()
    if ds_norm not in ("bigquery", "bq"):
        cached = _dashboard_lineage_dag_cached(table_name)
        if cached:
            if resolution:
                cached = dict(cached)
                cached["lineage_execution"] = resolution.to_dict()
            return cached

    try:
        with request_lineage_cache_scope():
            graph = LineageService(exec_ds, exec_cid).build_lineage_graph(
                table_name,
                max_depth=max_depth,
                enrich_dq_stats=False,
            )
    except ValueError as e:
        from app.services.bi_connectors.databricks_warehouse_link import (
            DatabricksLineageResolution,
            empty_lineage_graph,
        )

        err_res = DatabricksLineageResolution(
            lineage_datasource=exec_ds,
            lineage_connection_id=exec_cid,
            source="unavailable",
            error=str(e),
        )
        return empty_lineage_graph(table_name, err_res)

    if resolution and resolution.warning:
        graph = dict(graph)
        graph["warning"] = resolution.warning
    if resolution:
        graph = dict(graph)
        graph["lineage_execution"] = resolution.to_dict()
    return graph


def attach_lineage_dags_to_widgets(
    widgets: list[dict[str, Any]],
    *,
    datasource: str,
    connection_id: str,
    max_depth: int = 3,
    bi_creds: dict[str, Any] | None = None,
    defer_live_uc_build: bool = False,
) -> dict[str, Any] | None:
    """
    Mutates widget lineage entries to include ``lineage_dag`` from snapshots or UC.

    Returns ``lineage_execution`` metadata for the analysis payload (BI Databricks only).
    """
    ds_in = (datasource or "").strip().lower()
    effective_bi_creds = bi_creds
    if ds_in == "bi_databricks_dashboards":
        from app.services.platform.store_factory import get_secret_store

        effective_bi_creds = get_secret_store().load_secret(datasource, connection_id) or bi_creds or {}

    exec_ds, exec_cid, resolution = _resolve_lineage_execution(
        datasource=datasource,
        connection_id=connection_id,
        bi_creds=effective_bi_creds,
    )
    lineage_execution: dict[str, Any] | None = None
    if resolution is not None:
        lineage_execution = resolution.to_dict()

    ds = (exec_ds or "").strip().lower()
    refresh_missing = ds in ("bigquery", "bq")

    if resolution is not None and resolution.source == "unavailable":
        from app.services.bi_connectors.databricks_warehouse_link import empty_lineage_graph

        for widget in widgets:
            for item in widget.get("lineage") or []:
                tname = item.get("table_name")
                if tname:
                    item["lineage_dag"] = empty_lineage_graph(str(tname), resolution)
        return lineage_execution

    tables: set[str] = set()
    for widget in widgets:
        for item in widget.get("lineage") or []:
            name = item.get("table_name")
            if name:
                tables.add(str(name))

    if not tables:
        return lineage_execution

    table_to_graph: dict[str, dict[str, Any]] = {}

    def _load(table: str) -> tuple[str, dict[str, Any]]:
        try:
            cached = _dashboard_lineage_dag_cached(table)
            if cached:
                if lineage_execution:
                    cached = dict(cached)
                    cached["lineage_execution"] = lineage_execution
                return table, cached
            if defer_live_uc_build and ds not in ("bigquery", "bq"):
                pending: dict[str, Any] = {
                    "nodes": [],
                    "edges": [],
                    "target": table,
                    "lineage_status": "pending",
                }
                if lineage_execution:
                    pending["lineage_execution"] = lineage_execution
                return table, pending
            graph = resolve_lineage_graph(
                datasource=exec_ds,
                connection_id=exec_cid,
                table_name=table,
                max_depth=max_depth,
                refresh_if_missing=refresh_missing,
                bi_creds=None,
            )
            return table, graph
        except Exception as e:
            logger.warning("[lineage_graph] graph failed table=%s: %s", table, e)
            out: dict[str, Any] = {"nodes": [], "edges": [], "target": table, "lineage_status": "error", "error": str(e)}
            if lineage_execution:
                out["lineage_execution"] = lineage_execution
            return table, out

    workers = min(5, max(1, len(tables)))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_load, t) for t in tables]
        for future in as_completed(futures):
            t, graph = future.result()
            table_to_graph[t] = graph

    for widget in widgets:
        for item in widget.get("lineage") or []:
            tname = item.get("table_name")
            if not tname:
                continue
            graph = table_to_graph.get(tname)
            if graph is None:
                for key, g in table_to_graph.items():
                    if _matches_table(key, str(tname)):
                        graph = g
                        break
            item["lineage_dag"] = graph or {"nodes": [], "edges": [], "target": tname}
    return lineage_execution
