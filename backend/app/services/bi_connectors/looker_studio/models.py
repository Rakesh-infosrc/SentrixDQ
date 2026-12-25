"""Normalized Looker Studio metadata models (datasource strategy, not widget SQL)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class StudioReport:
    report_id: str
    report_name: str
    report_url: str
    owner: str | None = None
    creator: str | None = None
    create_time: str | None = None
    update_time: str | None = None
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StudioDataSource:
    datasource_id: str
    datasource_name: str
    connector_type: str = "UNKNOWN"
    owner: str | None = None
    creator: str | None = None
    create_time: str | None = None
    update_time: str | None = None
    description: str | None = None
    bq_project: str | None = None
    bq_dataset: str | None = None
    bq_table: str | None = None
    bq_tables: list[str] = field(default_factory=list)
    custom_query_hint: str | None = None
    field_names: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DashboardDatasourceMapping:
    report_id: str
    report_name: str
    datasource_id: str
    datasource_name: str
    tables: list[str] = field(default_factory=list)
    mapping_confidence: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LogicalKpi:
    name: str
    datasource_id: str
    datasource_name: str
    tables: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    source: str = "inferred"
    connector_type: str = "UNKNOWN"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LookerStudioDashboardMetadata:
    report: StudioReport
    datasources: list[StudioDataSource] = field(default_factory=list)
    mappings: list[DashboardDatasourceMapping] = field(default_factory=list)
    kpis: list[LogicalKpi] = field(default_factory=list)
    linked_bigquery_connection_id: str | None = None
    linked_bigquery_datasource: str | None = None
    extraction_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "report": self.report.to_dict(),
            "datasources": [d.to_dict() for d in self.datasources],
            "mappings": [m.to_dict() for m in self.mappings],
            "kpis": [k.to_dict() for k in self.kpis],
            "linked_bigquery_connection_id": self.linked_bigquery_connection_id,
            "linked_bigquery_datasource": self.linked_bigquery_datasource,
            "extraction_notes": list(self.extraction_notes),
        }
