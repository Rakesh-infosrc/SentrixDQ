"""Databricks Unity Catalog table lineage provider."""

from __future__ import annotations

import logging
from typing import Any

from app.services.lineage.extractors.unity_catalog_table import extract_uc_table_lineage_ids_via_service
from app.services.lineage.providers.base import (
    LineageEdge,
    LineageExtractionContext,
    LineageNode,
    LineageProvider,
    NormalizedLineageGraph,
)

logger = logging.getLogger(__name__)


class DatabricksLineageProvider(LineageProvider):
    name = "databricks_unity_catalog"

    def supports(self, datasource: str) -> bool:
        return (datasource or "").strip().lower() in ("databricks", "uc", "lakehouse")

    def capabilities(self) -> dict[str, Any]:
        return {
            "table_lineage": True,
            "column_lineage": True,
            "dashboard_lineage": True,
            "warehouse": "databricks",
        }

    def extract_table_lineage(self, ctx: LineageExtractionContext) -> NormalizedLineageGraph:
        if not ctx.connection_id:
            raise ValueError("connection_id is required for Databricks lineage")

        from app.services.lineage_service import LineageService

        svc = LineageService(ctx.datasource, ctx.connection_id)
        upstream, downstream = extract_uc_table_lineage_ids_via_service(svc, ctx.table_name)
        anchor = ctx.table_name
        edges: list[LineageEdge] = []
        nodes: dict[str, LineageNode] = {anchor: LineageNode(id=anchor, kind="table")}

        for u in upstream:
            nodes[u] = LineageNode(id=u, kind="table")
            edges.append(LineageEdge(source=u, target=anchor, kind="lineage"))
        for d in downstream:
            nodes[d] = LineageNode(id=d, kind="table")
            edges.append(LineageEdge(source=anchor, target=d, kind="lineage"))

        dag: dict[str, Any] = {}
        try:
            max_depth = int(ctx.extras.get("max_depth") or 3)
            dag = svc.build_lineage_graph(ctx.table_name, max_depth=max_depth, enrich_dq_stats=False)
        except Exception as e:
            logger.warning("[databricks_provider] build_lineage_graph fallback: %s", e)

        graph = NormalizedLineageGraph(
            nodes=list(nodes.values()),
            edges=edges,
            provenance={"provider": self.name, "method": "unity_catalog"},
        )
        if dag.get("nodes"):
            graph.provenance["rich_dag"] = True
            graph.provenance["dag"] = dag
        return graph

    def extract_column_lineage(self, ctx: LineageExtractionContext) -> NormalizedLineageGraph:
        _ = ctx
        return NormalizedLineageGraph(
            nodes=[],
            edges=[],
            provenance={"provider": self.name, "column_lineage": "use_lineage_service"},
        )
