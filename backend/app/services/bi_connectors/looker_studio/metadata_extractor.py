"""Looker Studio dashboard metadata extraction (LS-1 … LS-6)."""

from __future__ import annotations

import logging
from typing import Any

from app.services.bi_connectors.looker_studio.asset_client import LookerStudioAssetClient
from app.services.bi_connectors.looker_studio.bq_warehouse_link import (
    bigquery_connection_project,
    enrich_datasource_fields_from_bigquery,
    resolve_datasource_bq_fqns,
    resolve_linked_bigquery_connection,
)
from app.services.bi_connectors.looker_studio.models import (
    DashboardDatasourceMapping,
    LogicalKpi,
    LookerStudioDashboardMetadata,
    StudioDataSource,
    StudioReport,
)
from app.services.bi_connectors.looker_studio.parsers import (
    asset_to_datasource,
    asset_to_report,
    normalize_member,
    report_url_for_id,
)

logger = logging.getLogger(__name__)

_METRIC_COLUMN_HINTS = (
    "revenue",
    "sales",
    "amount",
    "total",
    "count",
    "qty",
    "quantity",
    "profit",
    "margin",
    "orders",
    "customers",
    "users",
    "rate",
    "avg",
    "average",
    "kpi",
)


class LookerStudioMetadataExtractor:
    """Enterprise metadata extraction without widget SQL."""

    def __init__(self, client: LookerStudioAssetClient, *, bi_creds: dict[str, Any] | None = None):
        self._client = client
        self._bi_creds = bi_creds or {}

    async def extract_dashboard_metadata(self, report_id: str) -> LookerStudioDashboardMetadata:
        raw_report_id = report_id
        if str(report_id).startswith("studio:"):
            raw_report_id = str(report_id).split(":", 1)[1]

        notes: list[str] = []

        report_assets, r_err = await self._client.search_assets("REPORT")
        if r_err:
            notes.append(f"Report discovery warning: {r_err}")

        report_asset = next(
            (a for a in report_assets if (a.get("name") or "").split("/")[-1] == raw_report_id),
            None,
        )
        if report_asset:
            report = StudioReport(**asset_to_report(report_asset))
        else:
            notes.append("Report not found in assets:search; using minimal report shell.")
            report = StudioReport(
                report_id=raw_report_id,
                report_name="Looker Studio Report",
                report_url=report_url_for_id(raw_report_id),
            )

        ds_assets, ds_err = await self._client.search_assets("DATA_SOURCE")
        if ds_err:
            notes.append(f"Data source discovery warning: {ds_err}")

        datasource_catalog = [StudioDataSource(**asset_to_datasource(a)) for a in ds_assets]

        bq_projects = {d.bq_project for d in datasource_catalog if d.bq_project}
        has_bq_sources = any(
            d.connector_type == "BIGQUERY" or d.bq_tables or "bigquery" in (d.datasource_name or "").lower()
            for d in datasource_catalog
        )
        linked_cid, linked_ds = resolve_linked_bigquery_connection(
            self._bi_creds,
            bq_projects,
            fallback_any_bigquery=has_bq_sources,
        )

        if linked_cid:
            notes.append(f"Linked BigQuery warehouse connection: {linked_cid}")
            bq_project = bigquery_connection_project(linked_cid) or ""
            for ds in datasource_catalog:
                if ds.connector_type != "BIGQUERY" and not ds.bq_tables:
                    if "bigquery" not in (ds.datasource_name or "").lower():
                        continue
                preferred_ds = ds.bq_dataset
                resolved_fqns = resolve_datasource_bq_fqns(
                    bq_tables=list(ds.bq_tables),
                    datasource_name=ds.datasource_name,
                    connection_id=linked_cid,
                    project_id=bq_project,
                    preferred_dataset=preferred_ds,
                )
                if resolved_fqns:
                    ds.bq_tables = resolved_fqns
                    parts = resolved_fqns[0].split(".")
                    if len(parts) == 3:
                        ds.bq_project, ds.bq_dataset, ds.bq_table = parts[0], parts[1], parts[2]
                    notes.append(
                        f"Resolved {ds.datasource_name} -> {', '.join(resolved_fqns[:3])}"
                    )
                extra = enrich_datasource_fields_from_bigquery(
                    ds.to_dict(),
                    connection_id=linked_cid,
                )
                merged = list(dict.fromkeys([*(ds.field_names or []), *extra]))
                ds.field_names = merged
        else:
            if has_bq_sources:
                notes.append(
                    "BigQuery datasource(s) detected but no warehouse connection linked; "
                    "add a BigQuery integration or linked_bigquery_connection_id on this BI secret."
                )

        mappings = self._build_dashboard_datasource_mappings(report, datasource_catalog)
        if not mappings and datasource_catalog:
            notes.append(
                "No owner/title mapping to datasources; associating all discovered "
                "data sources with this report (partial metadata)."
            )
            for ds in datasource_catalog:
                mappings.append(
                    DashboardDatasourceMapping(
                        report_id=report.report_id,
                        report_name=report.report_name,
                        datasource_id=ds.datasource_id,
                        datasource_name=ds.datasource_name,
                        tables=list(ds.bq_tables),
                        mapping_confidence="global_catalog",
                    )
                )

        kpis = self._build_logical_kpis(mappings, datasource_catalog)

        return LookerStudioDashboardMetadata(
            report=report,
            datasources=datasource_catalog,
            mappings=mappings,
            kpis=kpis,
            linked_bigquery_connection_id=linked_cid,
            linked_bigquery_datasource=linked_ds,
            extraction_notes=notes,
        )

    def _build_dashboard_datasource_mappings(
        self,
        report: StudioReport,
        catalog: list[StudioDataSource],
    ) -> list[DashboardDatasourceMapping]:
        if not catalog:
            return []

        report_owner = normalize_member(report.owner)
        report_creator = normalize_member(report.creator)
        report_tokens = set(
            t.lower()
            for t in (report.report_name + " " + (report.description or "")).split()
            if len(t) > 2
        )

        mappings: list[DashboardDatasourceMapping] = []
        for ds in catalog:
            ds_owner = normalize_member(ds.owner)
            ds_creator = normalize_member(ds.creator)
            confidence = None

            if report_owner and ds_owner and report_owner == ds_owner:
                confidence = "owner_match"
            elif report_creator and ds_creator and report_creator == ds_creator:
                confidence = "creator_match"
            else:
                title_tokens = set(ds.datasource_name.lower().split())
                if report_tokens & title_tokens:
                    confidence = "title_overlap"
                else:
                    continue

            mappings.append(
                DashboardDatasourceMapping(
                    report_id=report.report_id,
                    report_name=report.report_name,
                    datasource_id=ds.datasource_id,
                    datasource_name=ds.datasource_name,
                    tables=list(ds.bq_tables),
                    mapping_confidence=confidence or "heuristic",
                )
            )
        return mappings

    def _build_logical_kpis(
        self,
        mappings: list[DashboardDatasourceMapping],
        catalog: list[StudioDataSource],
    ) -> list[LogicalKpi]:
        by_id = {d.datasource_id: d for d in catalog}
        kpis: list[LogicalKpi] = []
        seen: set[str] = set()

        for m in mappings:
            ds = by_id.get(m.datasource_id)
            if not ds:
                continue

            candidates: list[tuple[str, str]] = []

            for field in ds.field_names or []:
                candidates.append((field, "datasource_field"))

            if ds.bq_tables:
                primary = ds.bq_tables[0]
                short = primary.split(".")[-1].replace("_", " ").title()
                candidates.append((short, "table_fqn"))
            elif ds.bq_table:
                candidates.append((ds.bq_table.replace("_", " ").title(), "table_label"))

            for field in ds.field_names or []:
                low = field.lower()
                if any(h in low for h in _METRIC_COLUMN_HINTS):
                    candidates.append((field, "bq_column"))

            if not candidates and ds.datasource_name:
                if ds.bq_tables:
                    pass
                elif ds.datasource_name.count(".") >= 2:
                    candidates.append((ds.datasource_name, "datasource_title"))
                elif ds.bq_table:
                    candidates.append((ds.bq_table.replace("_", " ").title(), "table_label"))

            for name, source in candidates:
                key = f"{m.datasource_id}:{name.lower()}"
                if key in seen:
                    continue
                seen.add(key)
                kpis.append(
                    LogicalKpi(
                        name=name,
                        datasource_id=ds.datasource_id,
                        datasource_name=ds.datasource_name,
                        tables=list(m.tables or ds.bq_tables),
                        fields=[name] if source == "bq_column" else list(ds.field_names or [])[:5],
                        source=source,
                        connector_type=ds.connector_type,
                    )
                )

        return kpis
