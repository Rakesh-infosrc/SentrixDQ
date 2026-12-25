from __future__ import annotations

from typing import Any

from app.services.dependency.types import (
    DEFAULT_VALIDATION_WINDOW_HOURS,
    TABLE_DATASOURCE_PROVIDER,
    VALIDATION_WINDOW_OPTIONS,
)


def _legacy_dependency_type(table_datasource: str) -> str:
    if table_datasource == "databricks":
        return "job"
    if table_datasource == "snowflake":
        return "snowflake_task"
    if table_datasource == "bigquery":
        return "bigquery_job"
    return "job"


def normalize_dependency_config(
    dependency_config: dict[str, Any] | None,
    *,
    table_datasource: str,
) -> dict[str, Any] | None:
    """
    Merge legacy job_id/job_enabled with cloud-agnostic fields.
    Returns None when job gating is off.
    """
    if not dependency_config:
        return None

    dep = dict(dependency_config)
    ds = (table_datasource or "").strip().lower()
    provider = str(dep.get("dependency_provider") or TABLE_DATASOURCE_PROVIDER.get(ds, ds) or "").strip().lower()

    identifier = str(dep.get("dependency_identifier") or dep.get("job_id") or "").strip()
    job_enabled = dep.get("job_enabled")
    if job_enabled is False:
        return None
    if not identifier:
        return None

    dep_type = str(dep.get("dependency_type") or _legacy_dependency_type(ds)).strip().lower()
    try:
        window = int(dep.get("validation_window_hours") or DEFAULT_VALIDATION_WINDOW_HOURS)
    except (TypeError, ValueError):
        window = DEFAULT_VALIDATION_WINDOW_HOURS
    if window not in VALIDATION_WINDOW_OPTIONS:
        window = DEFAULT_VALIDATION_WINDOW_HOURS

    out: dict[str, Any] = {
        "dependency_provider": provider or TABLE_DATASOURCE_PROVIDER.get(ds, ds),
        "dependency_type": dep_type,
        "dependency_identifier": identifier,
        "validation_window_hours": window,
        "job_enabled": True,
        # Legacy mirror for older UI/API consumers
        "job_id": identifier,
        "enabled": dep.get("enabled", True),
    }
    # Composer DAG: Airflow base URL is configured per schedule (not only on the warehouse connection).
    airflow_uri = str(dep.get("composer_airflow_uri") or dep.get("airflow_uri") or "").strip().rstrip("/")
    if airflow_uri:
        out["composer_airflow_uri"] = airflow_uri
    for key in ("dataflow_region", "cloud_run_location"):
        val = str(dep.get(key) or "").strip()
        if val:
            out[key] = val
    return out


def should_verify_external_dependency(dependency_config: dict[str, Any] | None, table_datasource: str) -> bool:
    return normalize_dependency_config(dependency_config, table_datasource=table_datasource) is not None
