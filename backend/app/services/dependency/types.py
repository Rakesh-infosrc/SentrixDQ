from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DependencyCheckResult:
    exists: bool
    name: str | None = None
    last_run_status: str | None = None
    last_run_time: str | None = None
    last_run_time_ms: int | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "exists": self.exists,
            "name": self.name,
            "last_run_status": self.last_run_status,
            "last_run_time": self.last_run_time,
            "last_run_time_ms": self.last_run_time_ms,
            "message": self.message,
        }


# Table datasource -> dependency provider key
TABLE_DATASOURCE_PROVIDER: dict[str, str] = {
    "databricks": "databricks",
    "bigquery": "gcp",
    "snowflake": "snowflake",
}

# UI catalog: provider -> list of {type, label, placeholder, future}
DEPENDENCY_TYPE_CATALOG: dict[str, list[dict[str, str]]] = {
    "databricks": [
        {"type": "job", "label": "Databricks Job", "placeholder": "e.g. 123456789"},
        {"type": "pipeline", "label": "Databricks Pipeline", "placeholder": "e.g. daily_sales_pipeline"},
    ],
    "gcp": [
        {"type": "composer_dag", "label": "Cloud Composer DAG", "placeholder": "e.g. daily_sales_load"},
        {"type": "dataflow_job", "label": "Dataflow Job", "placeholder": "e.g. 2026-06-04_22_03_24-13512806224042113417 or us-central1/job-id"},
        {"type": "cloud_run_job", "label": "Cloud Run Job", "placeholder": "e.g. us-central1/my-job"},
    ],
    "snowflake": [
        {"type": "snowflake_task", "label": "Snowflake Task", "placeholder": "e.g. MY_LOAD_TASK"},
    ],
    "bigquery": [
        {"type": "bigquery_job", "label": "BigQuery Job (legacy)", "placeholder": "e.g. bquxjb_12345"},
    ],
}

DEFAULT_VALIDATION_WINDOW_HOURS = 24
VALIDATION_WINDOW_OPTIONS = (1, 6, 12, 24, 48, 72)


def dependency_catalog_for_datasource(table_datasource: str) -> list[dict[str, str]]:
    """UI options for a table's warehouse datasource (bigquery tables use GCP catalog)."""
    ds = (table_datasource or "").strip().lower()
    if ds == "bigquery":
        return list(DEPENDENCY_TYPE_CATALOG.get("gcp", []))
    provider = TABLE_DATASOURCE_PROVIDER.get(ds, ds)
    return list(DEPENDENCY_TYPE_CATALOG.get(provider, DEPENDENCY_TYPE_CATALOG.get(ds, [])))
