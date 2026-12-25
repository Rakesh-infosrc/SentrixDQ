"""
Table-level schedule APIs: POST/GET/DELETE schedule, GET scheduler jobs.
Auth: All endpoints require a valid JWT. Table-level endpoints enforce scope.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.domain.models import DatasourceType
from app.services.platform.store_factory import get_schedule_store
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService


def _get_store():
    return get_schedule_store()


def _rbac_connection_for_table(
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> tuple[str | None, str | None]:
    """
    Resolve connection id (and display name) for table_allowed / connection_allowed.

    Schedule routes used to pass (None, None), which fails connection_allowed for users
    whose scopes only list concrete connection IDs. The UI sends ?connection_id=… on GET;
    we also fall back to table config and active connection.
    """
    from app.core.config import get_settings

    env = get_settings().environment.value
    cid = (connection_id or "").strip() or None
    if not cid:
        try:
            from app.services.platform.store_factory import get_config_store

            item = get_config_store().get_table_config(env, datasource, table_name)
            if item and isinstance(item.get("config_json"), dict):
                cid = str(item["config_json"].get("connection_id") or "").strip() or None
        except Exception:
            pass
    if not cid:
        try:
            from app.services.platform.store_factory import get_connections_store

            cid = get_connections_store().get_active_connection_id(datasource, env)
        except Exception:
            pass
    cname = RbacScopeService._connection_name(datasource, cid) if cid else None
    return cid, cname


from app.services.scheduler.table_scheduler import (
    get_scheduler_jobs as get_table_jobs,
    remove_table_job,
    schedule_table_job,
)

from app.services.scheduler.anomaly_scheduler import (
    get_anomaly_scheduler_jobs,
    refresh_jobs as refresh_anomaly_jobs
)

router = APIRouter(tags=["schedule"])
router_tables = APIRouter(prefix="/tables", tags=["schedule"])
router_scheduler = APIRouter(prefix="/scheduler", tags=["schedule"])


@router_tables.post("/{datasource}/{table_name}/schedule")
def post_table_schedule(
    datasource: DatasourceType,
    table_name: str,
    body: dict[str, Any],
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Set schedule for a table.
    Body: enabled, frequency (daily|hourly|weekly|custom), time (HH:MM), timezone,
    day_of_week (0-6), cron_expression (for custom), dependency_config.
    Optional query: connection_id (should match the table's warehouse connection for RBAC).
    """
    cid_hint = (body.get("connection_id") if isinstance(body.get("connection_id"), str) else None) or connection_id
    cid, cname = _rbac_connection_for_table(datasource.value, table_name, cid_hint)
    # Scope check — users can only schedule tables within their allowed scope
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, cname, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to table '{table_name}' is not allowed for your account.",
            )

    config = {
        "enabled": body.get("enabled", True),
        "frequency": str(body.get("frequency", "daily")),
        "time": str(body.get("time", "00:00")),
        "timezone": str(body.get("timezone", "UTC")),
        "day_of_week": str(body.get("day_of_week", "0")),
        "cron_expression": body.get("cron_expression") or None,
        "dependency_config": body.get("dependency_config"),
        "connection_id": cid,
    }
    saved = _get_store().save_schedule(
        datasource.value,
        table_name,
        config,
        connection_id=cid,
    )
    if config.get("enabled", True):
        schedule_table_job(datasource.value, table_name, config)
    else:
        remove_table_job(datasource.value, table_name)
    return {"message": "Schedule saved.", "schedule": saved}




@router_tables.get("/{datasource}/{table_name}/schedule")
def get_table_schedule(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return schedule config for the table, or default payload if not set."""
    cid, cname = _rbac_connection_for_table(datasource.value, table_name, connection_id)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, cname, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to table '{table_name}' is not allowed for your account.",
            )

    rec = _get_store().get_schedule(datasource.value, table_name, connection_id=cid)
    if not rec:
        return {
            "table_name": table_name,
            "datasource": datasource.value,
            "configured": False,
            "enabled": True,
            "frequency": "daily",
            "time": "00:00",
            "timezone": "UTC",
        }
    return {**rec, "configured": True}


@router_tables.delete("/{datasource}/{table_name}/schedule")
def delete_table_schedule(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Remove schedule for the table."""
    cid, cname = _rbac_connection_for_table(datasource.value, table_name, connection_id)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, cname, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to table '{table_name}' is not allowed for your account.",
            )

    _get_store().delete_schedule(datasource.value, table_name)
    remove_table_job(datasource.value, table_name)
    return {"message": "Schedule removed."}


@router_tables.get("/{datasource}/{table_name}/dependency/catalog")
def get_dependency_catalog(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return dependency type options and validation windows for the table datasource."""
    cid, cname = _rbac_connection_for_table(datasource.value, table_name, connection_id)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, cname, table_name
        ):
            raise HTTPException(status_code=403, detail="Access denied.")

    from app.services.dependency.types import (
        DEFAULT_VALIDATION_WINDOW_HOURS,
        TABLE_DATASOURCE_PROVIDER,
        VALIDATION_WINDOW_OPTIONS,
        dependency_catalog_for_datasource,
    )

    return {
        "datasource": datasource.value,
        "dependency_provider": TABLE_DATASOURCE_PROVIDER.get(
            datasource.value, datasource.value
        ),
        "dependency_types": dependency_catalog_for_datasource(datasource.value),
        "validation_window_hours_options": list(VALIDATION_WINDOW_OPTIONS),
        "default_validation_window_hours": DEFAULT_VALIDATION_WINDOW_HOURS,
    }


@router_tables.post("/{datasource}/{table_name}/dependency/validate")
def validate_table_dependency(
    datasource: DatasourceType,
    table_name: str,
    body: dict[str, Any],
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Validate a single dependency identifier (no bulk listing).
    Body: dependency_provider, dependency_type, dependency_identifier.
    """
    cid_hint = (
        body.get("connection_id") if isinstance(body.get("connection_id"), str) else None
    ) or connection_id
    cid, cname = _rbac_connection_for_table(datasource.value, table_name, cid_hint)
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, cname, table_name
        ):
            raise HTTPException(status_code=403, detail="Access denied.")

    from app.services.dependency import validate_dependency
    from app.services.dependency.types import TABLE_DATASOURCE_PROVIDER

    provider = str(
        body.get("dependency_provider")
        or TABLE_DATASOURCE_PROVIDER.get(datasource.value, datasource.value)
    ).strip().lower()
    dep_type = str(body.get("dependency_type") or "").strip().lower()
    identifier = str(
        body.get("dependency_identifier") or body.get("job_id") or ""
    ).strip()
    if not identifier:
        raise HTTPException(status_code=400, detail="dependency_identifier is required.")
    if dep_type in ("step_function", "mwaa_dag"):
        raise HTTPException(status_code=400, detail="This dependency type is not yet supported.")

    dependency_extras: dict[str, Any] = {}
    for key in ("composer_airflow_uri", "airflow_uri", "dataflow_region", "cloud_run_location"):
        val = body.get(key)
        if isinstance(val, str) and val.strip():
            dependency_extras[key] = (
                val.strip().rstrip("/") if key in ("composer_airflow_uri", "airflow_uri") else val.strip()
            )

    result = validate_dependency(
        table_datasource=datasource.value,
        dependency_provider=provider,
        dependency_type=dep_type,
        dependency_identifier=identifier,
        connection_id=cid,
        dependency_extras=dependency_extras or None,
    )
    payload = result.to_dict()
    payload["valid"] = result.exists
    return payload


@router_scheduler.get("/jobs")
def get_jobs(
    connection_id: list[str] | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return configured table + anomaly schedules (filtered by RBAC for non–super-admins)."""
    import logging

    from app.core.config import get_settings

    logger = logging.getLogger(__name__)
    settings = get_settings()
    conn_filter = connection_id if connection_id else None

    table_jobs = get_table_jobs(connection_ids=conn_filter)
    try:
        anomaly_jobs = get_anomaly_scheduler_jobs(connection_ids=conn_filter)
    except Exception as exc:
        logger.warning("[scheduler] anomaly jobs unavailable: %s", exc)
        anomaly_jobs = []

    if not RbacScopeService.is_super_admin(current_user):

        def _table_job_visible(j: dict[str, Any]) -> bool:
            ds = str(j.get("datasource") or "")
            tn = str(j.get("table_name") or "")
            if not ds or not tn:
                return False
            cid_hint = j.get("connection_id")
            cid, cname = _rbac_connection_for_table(ds, tn, cid_hint if isinstance(cid_hint, str) else None)
            return RbacScopeService.table_allowed(current_user, ds, cid, cname, tn)

        def _anomaly_job_visible(j: dict[str, Any]) -> bool:
            ds = str(j.get("datasource") or "")
            tn = str(j.get("real_table_name") or "").strip()
            if not ds or not tn:
                return False
            cid_hint = j.get("connection_id")
            cid, cname = _rbac_connection_for_table(ds, tn, cid_hint if isinstance(cid_hint, str) else None)
            return RbacScopeService.table_allowed(current_user, ds, cid, cname, tn)

        table_jobs = [j for j in table_jobs if _table_job_visible(j)]
        anomaly_jobs = [j for j in anomaly_jobs if _anomaly_job_visible(j)]

    all_jobs = table_jobs + anomaly_jobs
    return {
        "jobs": all_jobs,
        "count": len(all_jobs),
        "scheduler_enabled": settings.enable_background_scheduler,
    }


@router_scheduler.put("/jobs/{job_id}/toggle")
def toggle_any_job(
    job_id: str,
    body: dict[str, Any],
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Enable or disable a job (table or anomaly). Requires access to the underlying table."""
    enabled = body.get("enabled", True)
    
    # 1. Anomaly job
    if job_id.startswith("anomaly_rule_"):
        rule_id = job_id.replace("anomaly_rule_", "")
        from app.services.platform.store_factory import get_anomaly_rules_store
        from app.domain.anomaly_models import AnomalyRuleConfig
        store = get_anomaly_rules_store()
        
        found_rule = None
        for ds in ["databricks", "snowflake", "bigquery"]:
            rule = store.get_anomaly_rule(rule_id, ds)
            if rule:
                found_rule = rule
                break
        
        if not found_rule:
            raise HTTPException(status_code=404, detail="Anomaly rule not found.")
            
        config_json = found_rule.get("config_json")
        if not config_json:
            raise HTTPException(status_code=500, detail="Rule configuration missing.")

        if not RbacScopeService.is_super_admin(current_user):
            ds0 = str(config_json.get("datasource") or found_rule.get("datasource") or "databricks")
            tn0 = str(config_json.get("table_name") or "").strip()
            if not tn0:
                raise HTTPException(status_code=403, detail="Cannot verify access to this anomaly rule.")
            cid0, cname0 = _rbac_connection_for_table(ds0, tn0, config_json.get("connection_id"))
            if not RbacScopeService.table_allowed(current_user, ds0, cid0, cname0, tn0):
                raise HTTPException(
                    status_code=403,
                    detail="Not allowed to change this schedule for your account.",
                )
            
        config_json["enabled"] = enabled
        rule_obj = AnomalyRuleConfig(**config_json)
        store.upsert_anomaly_rule(rule_obj)
        refresh_anomaly_jobs()
        return {"message": "Anomaly rule status updated.", "enabled": enabled}

    # 2. Table job
    if job_id.startswith("dq_table_"):
        # We need to find the ds/tn even if it's not in memory
        target_ds, target_tn = None, None
        
        # Try finding in the store instead of memory maps
        schedules = _get_store().list_schedules(enabled_only=False)
        from app.services.scheduler.table_scheduler import _job_id
        for s in schedules:
            ds = s.get("datasource")
            tn = s.get("table_name")
            if _job_id(ds, tn) == job_id:
                target_ds, target_tn = ds, tn
                break
        
        if not target_ds or not target_tn:
            raise HTTPException(status_code=404, detail="Table schedule config not found.")

        if not RbacScopeService.is_super_admin(current_user):
            cid0, cname0 = _rbac_connection_for_table(target_ds, target_tn, None)
            if not RbacScopeService.table_allowed(current_user, target_ds, cid0, cname0, target_tn):
                raise HTTPException(
                    status_code=403,
                    detail="Not allowed to change this schedule for your account.",
                )
            
        config = _get_store().get_schedule(target_ds, target_tn)
        config["enabled"] = enabled
        _get_store().save_schedule(target_ds, target_tn, config)
        
        if enabled:
            schedule_table_job(target_ds, target_tn, config)
        else:
            remove_table_job(target_ds, target_tn)
            
        return {"message": "Table schedule status updated.", "enabled": enabled}

    raise HTTPException(status_code=400, detail="Unknown job ID format.")


@router_scheduler.delete("/jobs/{job_id}")
def delete_any_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Remove a scheduled job by its internal ID.
    If it's an anomaly job, it disables the rule (preserving history).
    If it's a table job, it deletes the schedule entry entirely.
    """
    # 1. Handle Anomaly Job
    if job_id.startswith("anomaly_rule_"):
        rule_id = job_id.replace("anomaly_rule_", "")
        from app.services.platform.store_factory import get_anomaly_rules_store
        from app.domain.anomaly_models import AnomalyRuleConfig
        
        store = get_anomaly_rules_store()
        found_rule = None
        for ds in ["databricks", "snowflake", "bigquery"]:
            rule = store.get_anomaly_rule(rule_id, ds)
            if rule:
                found_rule = rule
                break
        
        if not found_rule:
            raise HTTPException(status_code=404, detail="Anomaly rule not found for this job.")
            
        config_json = found_rule.get("config_json")
        if not config_json:
             raise HTTPException(status_code=500, detail="Rule configuration missing.")

        if not RbacScopeService.is_super_admin(current_user):
            ds0 = str(config_json.get("datasource") or found_rule.get("datasource") or "databricks")
            tn0 = str(config_json.get("table_name") or "").strip()
            if not tn0:
                raise HTTPException(status_code=403, detail="Cannot verify access to this anomaly rule.")
            cid0, cname0 = _rbac_connection_for_table(ds0, tn0, config_json.get("connection_id"))
            if not RbacScopeService.table_allowed(current_user, ds0, cid0, cname0, tn0):
                raise HTTPException(
                    status_code=403,
                    detail="Not allowed to remove this schedule for your account.",
                )
             
        config_json["enabled"] = False
        rule_obj = AnomalyRuleConfig(**config_json)
        store.upsert_anomaly_rule(rule_obj)
        refresh_anomaly_jobs()
        return {"message": f"Anomaly job {job_id} paused (rule disabled)."}

    # 2. Handle Table Job
    if job_id.startswith("dq_table_"):
        target_ds, target_tn = None, None
        
        schedules = _get_store().list_schedules(enabled_only=False)
        from app.services.scheduler.table_scheduler import _job_id
        for s in schedules:
            ds = s.get("datasource")
            tn = s.get("table_name")
            if _job_id(ds, tn) == job_id:
                target_ds, target_tn = ds, tn
                break
        
        if not target_ds or not target_tn:
            raise HTTPException(status_code=404, detail="Table job not found or already removed.")

        if not RbacScopeService.is_super_admin(current_user):
            cid0, cname0 = _rbac_connection_for_table(target_ds, target_tn, None)
            if not RbacScopeService.table_allowed(current_user, target_ds, cid0, cname0, target_tn):
                raise HTTPException(
                    status_code=403,
                    detail="Not allowed to remove this schedule for your account.",
                )
            
        _get_store().delete_schedule(target_ds, target_tn)
        remove_table_job(target_ds, target_tn)
        return {"message": f"Table job {job_id} removed permanently."}

    raise HTTPException(status_code=400, detail="Unknown job ID format.")
