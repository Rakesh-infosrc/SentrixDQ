"""
Warehouse-agnostic lineage orchestration (Phase 0).

Routes/workers call this service; providers perform extraction.
"""

from __future__ import annotations

import logging
from typing import Any

from app.services.lineage.graph_snapshot import graph_to_snapshot_payload
from app.services.lineage.providers.base import LineageExtractionContext
from app.services.lineage.providers.registry import registry

logger = logging.getLogger(__name__)


class UnsupportedLineageError(ValueError):
    pass


class LineageOrchestrationService:
    def resolve_provider(self, datasource: str):
        provider = registry.resolve(datasource)
        if provider is None:
            raise UnsupportedLineageError(f"No lineage provider for datasource={datasource!r}")
        return provider

    def get_capabilities(self, datasource: str) -> dict[str, Any]:
        provider = self.resolve_provider(datasource)
        caps = dict(provider.capabilities())
        caps["provider"] = provider.name
        caps["datasource"] = (datasource or "").strip().lower()
        return caps

    def list_all_capabilities(self) -> list[dict[str, Any]]:
        return registry.all_capabilities()

    def compute_snapshot_payload(
        self,
        *,
        datasource: str,
        connection_id: str,
        table_name: str,
        extras: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        provider = self.resolve_provider(datasource)
        caps = provider.capabilities()
        if not caps.get("table_lineage"):
            raise UnsupportedLineageError(
                f"Table lineage not enabled for datasource={datasource!r} (provider={provider.name})"
            )

        ctx = LineageExtractionContext(
            datasource=(datasource or "").strip().lower(),
            connection_id=connection_id,
            table_name=table_name.strip(),
            env=str((extras or {}).get("env") or "DEV"),
            extras=dict(extras or {}),
        )
        graph = provider.extract_table_lineage(ctx)
        pipeline = None
        ds_norm = ctx.datasource
        if ds_norm in ("bigquery", "bq") and connection_id:
            try:
                from app.services.lineage.extractors.bigquery_pipeline import (
                    bq_lineage_extras_from_connection,
                    discover_upstream_bigquery_pipeline,
                )

                bq_ex = {**bq_lineage_extras_from_connection(connection_id), **(ctx.extras or {})}
                pipeline = discover_upstream_bigquery_pipeline(
                    connection_id=connection_id,
                    table_name=table_name,
                    lookback_days=int(bq_ex.get("jobs_lookback_days") or 7),
                    jobs_region=str(bq_ex.get("jobs_region") or bq_ex.get("dataplex_location") or "us"),
                )
            except Exception as e:
                logger.warning("[lineage_orchestration] BQ pipeline metadata skipped: %s", e)
        elif ds_norm == "databricks" and connection_id:
            try:
                from app.services.lineage_service import LineageService

                pipeline = LineageService(ctx.datasource, connection_id).get_upstream_pipeline(
                    table_name
                )
            except Exception as e:
                logger.warning("[lineage_orchestration] pipeline metadata skipped: %s", e)

        payload = graph_to_snapshot_payload(graph, anchor_table=table_name, pipeline=pipeline)
        rich_dag = (graph.provenance or {}).get("dag")
        if isinstance(rich_dag, dict) and rich_dag.get("nodes"):
            payload["lineage_dag"] = rich_dag
        elif (graph.provenance or {}).get("rich_dag") and ds_norm == "databricks" and connection_id:
            try:
                from app.services.lineage_service import LineageService

                dag = LineageService(ctx.datasource, connection_id).build_lineage_graph(
                    table_name, max_depth=int((extras or {}).get("max_depth") or 3), enrich_dq_stats=False
                )
                if isinstance(dag, dict) and dag.get("nodes"):
                    payload["lineage_dag"] = dag
            except Exception as e:
                logger.warning("[lineage_orchestration] rich DAG skipped: %s", e)
        return payload
