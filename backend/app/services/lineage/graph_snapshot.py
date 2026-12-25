"""Convert normalized lineage graphs to existing snapshot payload shape."""

from __future__ import annotations

from app.services.lineage.providers.base import LineageEdge, LineageNode, NormalizedLineageGraph


def graph_to_simple_dag(graph: NormalizedLineageGraph, anchor_table: str) -> dict:
    """React-flow compatible minimal DAG for existing UI consumers."""
    anchor = anchor_table
    node_ids = {anchor}
    for e in graph.edges:
        node_ids.add(e.source)
        node_ids.add(e.target)

    nodes: list[dict] = []
    edges_out: list[dict] = []
    for i, nid in enumerate(sorted(node_ids)):
        nodes.append(
            {
                "id": nid,
                "type": "medallion",
                "data": {"label": nid.split(".")[-1], "full_name": nid},
                "position": {"x": i * 220, "y": 0 if nid != anchor else 150},
            }
        )
    for e in graph.edges:
        edges_out.append(
            {
                "id": f"{e.source}->{e.target}",
                "source": e.source,
                "target": e.target,
                "animated": True,
            }
        )
    return {"nodes": nodes, "edges": edges_out, "target": anchor}


def graph_to_snapshot_payload(
    graph: NormalizedLineageGraph,
    *,
    anchor_table: str,
    pipeline: dict | None = None,
) -> dict:
    anchor = anchor_table
    anchor_l = anchor.lower()
    upstream: list[str] = []
    downstream: list[str] = []
    for e in graph.edges:
        if e.target.lower() == anchor_l:
            upstream.append(e.source)
        if e.source.lower() == anchor_l:
            downstream.append(e.target)

    return {
        "upstream_table_ids": list(dict.fromkeys(upstream)),
        "downstream_table_ids": list(dict.fromkeys(downstream)),
        "lineage_dag": graph_to_simple_dag(graph, anchor),
        "pipeline": pipeline,
        "lineage_version": 1,
        "provenance": graph.provenance,
    }
