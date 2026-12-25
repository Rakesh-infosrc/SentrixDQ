"""
API routes for Anomaly Detection (v2).

Endpoints for managing anomaly rules, executing them, and viewing observations.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response, Depends
from pydantic import ValidationError

from app.core.dependencies import get_current_user
from app.domain.auth_models import User, AuditLog
from app.core.container import get_user_repository

from app.services.rbac_scope_service import RbacScopeService
from app.domain.anomaly_models import AnomalyRuleConfig, AnomalyObservation, AnomalyStatus, ScheduleFrequency, TimeRange
from app.domain.anomaly_schemas import (
    AnomalyDashboardSummary,
    AnomalyObservationResponse,
    AnomalyObservationSeries,
    AnomalyRuleCreate,
    AnomalyRuleResponse,
    AnomalyRuleSummary,
    AnomalyRuleUpdate,
    AnomalyTestResponse,
    AnomalyThresholdResponse,
    AnomalyExclusionRequest,
    AnomalyTrainingPreviewResponse,
    TrainingPoint,
)
from app.domain.models import DatasourceType
from app.services.platform.store_factory import (
    get_anomaly_rules_store,
    get_anomaly_observations_store,
    get_connections_store
)
from app.services.anomaly_evaluator import evaluate_anomaly
from app.services.anomaly_sql_executor import AnomalySqlExecutionError, execute_single_value_sql
from app.services.scheduler.anomaly_scheduler import refresh_jobs, run_anomaly_rule_now

logger = logging.getLogger(__name__)


def _require_tested_connection(connection_ids: list[str] | None, datasource: str | None) -> list[str]:
    """
    Check provided connection_ids. Return list of datasources found for tested connections.
    """
    store = get_connections_store()
    allowed_ds = set()
    
    if not connection_ids:
        # If no specific IDs, return all datasources that have at least one 'connected' status
        for ds in ("databricks", "snowflake", "bigquery"):
            conns = store.list_connections(ds)
            if any(c.get("test_status") == "connected" for c in conns):
                if datasource is None or ds == datasource:
                    allowed_ds.add(ds)
        return list(allowed_ds)

    for conn_id in connection_ids:
        for ds in ("databricks", "snowflake", "bigquery"):
            conn = store.get_connection(ds, conn_id)
            if conn and conn.get("test_status") == "connected":
                if datasource is None or ds == datasource:
                    allowed_ds.add(ds)
    return list(allowed_ds)

router = APIRouter(prefix="/anomaly-rules", tags=["Anomaly Detection"])


def _anomaly_rule_table_access(user: User, rule_dict: dict[str, Any]) -> bool:
    """True if user may read or execute this anomaly rule based on table RBAC."""
    if RbacScopeService.is_super_admin(user):
        return True
    config_json = rule_dict.get("config_json") or {}
    t_name = (config_json.get("table_name") or rule_dict.get("table_name") or "").strip()
    cid = config_json.get("connection_id")
    ds = str(rule_dict.get("datasource") or config_json.get("datasource") or "snowflake")
    cname = None
    if cid:
        conn = get_connections_store().get_connection(ds, cid)
        cname = conn.get("connection_name") if conn else None
    return RbacScopeService.table_allowed(user, ds, cid, cname, t_name)


def _rule_dict_to_response(
    rule_dict: dict[str, Any],
    *,
    current_user: User | None = None,
) -> AnomalyRuleResponse:
    """Convert persisted rule dict to response schema."""
    config_json = rule_dict.get("config_json") or {}
    schedule = config_json.get("schedule", {})
    if isinstance(schedule, dict) and "frequency" in schedule:
        schedule_dict = schedule
    else:
        schedule_dict = {"frequency": "daily", "time": None, "cron": None}

    return AnomalyRuleResponse(
        anomaly_rule_id=rule_dict.get("anomaly_rule_id") or "",
        table_name=config_json.get("table_name") or "",
        datasource=DatasourceType(config_json.get("datasource", "snowflake")),
        connection_id=config_json.get("connection_id"),
        schedule=schedule_dict,
        sql=config_json.get("sql") or "",
        metric_name=config_json.get("metric_name") or "",
        
        # New fields
        threshold_mode=config_json.get("threshold_mode", "AUTO"),
        manual_min=config_json.get("manual_min"),
        manual_max=config_json.get("manual_max"),
        training_window_days=config_json.get("training_window_days", 30),
        min_required_points=config_json.get("min_required_points", 14),
        sensitivity=config_json.get("sensitivity", "MEDIUM"),
        exclude_anomalies_by_default=config_json.get("training_data_policy", {}).get("exclude_anomalies_by_default", True),
        allow_mark_as_normal=config_json.get("allow_mark_as_normal", True),
        
        last_trained_ts=config_json.get("last_trained_ts"),
        last_threshold_low=config_json.get("last_threshold_low"),
        last_threshold_high=config_json.get("last_threshold_high"),

        expected_min=config_json.get("expected_min"),
        expected_max=config_json.get("expected_max"),
        soft_margin_pct=config_json.get("soft_margin_pct", 0.02),
        min_history_days=config_json.get("min_history_days", 7),
        day_of_week_baseline=config_json.get("day_of_week_baseline", True),
        enable_recommendations=config_json.get("enable_recommendations", True),
        enabled=rule_dict.get("enabled", True),
        alert_channels=config_json.get("alert_channels") or {},
        meta=config_json.get("meta") or {},
        created_by=config_json.get("created_by"),
        created_at=datetime.fromisoformat(rule_dict["created_at"]) if rule_dict.get("created_at") else None,
        updated_at=datetime.fromisoformat(rule_dict["updated_at"]) if rule_dict.get("updated_at") else None,
        is_editable=(
            RbacScopeService.dq_rule_mutation_allowed(current_user, config_json.get("created_by"))
            if current_user is not None
            else True
        ),
    )


def _observation_dict_to_response(obs_dict: dict[str, Any]) -> AnomalyObservationResponse:
    """Convert persisted observation dict to response schema."""
    from uuid import UUID
    
    obs_id = obs_dict.get("observation_id")
    if isinstance(obs_id, UUID):
        pass  # Already a UUID
    elif isinstance(obs_id, str):
        try:
            obs_id = UUID(obs_id)
        except (ValueError, TypeError):
            obs_id = uuid4()  # Generate new UUID if conversion fails
    else:
        obs_id = uuid4()  # Generate new UUID if None or invalid type
    
    exec_ts = obs_dict.get("execution_ts")
    if isinstance(exec_ts, datetime):
        pass  # Already a datetime
    elif isinstance(exec_ts, str):
        try:
            exec_ts = datetime.fromisoformat(exec_ts.replace("Z", "+00:00"))
        except Exception:
            exec_ts = datetime.now(timezone.utc)
    else:
        exec_ts = datetime.now(timezone.utc)
    
    return AnomalyObservationResponse(
        observation_id=obs_id,
        anomaly_rule_id=obs_dict.get("anomaly_rule_id") or "",
        datasource=DatasourceType(obs_dict.get("datasource", "snowflake")),
        metric_name=obs_dict.get("metric_name") or "",
        observed_value=obs_dict.get("observed_value", 0.0),
        expected_value=obs_dict.get("expected_value"),
        threshold_low=obs_dict.get("threshold_low"),
        threshold_high=obs_dict.get("threshold_high"),
        status=AnomalyStatus(obs_dict.get("status", "OK")),
        reason_code=obs_dict.get("reason_code") or "",
        recommendation_text=obs_dict.get("recommendation_text"),
        anomaly_score=obs_dict.get("anomaly_score"),
        is_in_training_set=obs_dict.get("is_in_training_set", True),
        user_feedback=obs_dict.get("user_feedback"),
        z_score=obs_dict.get("z_score"),
        deviation_pct=obs_dict.get("deviation_pct"),
        execution_ts=exec_ts,
        execution_duration_ms=obs_dict.get("execution_duration_ms", 0),
        details_json=obs_dict.get("details_json") or {},
    )


@router.post("", response_model=AnomalyRuleResponse, status_code=201)
def create_anomaly_rule(
    body: AnomalyRuleCreate,
    current_user: User = Depends(get_current_user)
) -> AnomalyRuleResponse:
    """Create a new anomaly rule."""
    
    # Scope isolation: Check if user is allowed to access this resource
    if not RbacScopeService.is_super_admin(current_user):
        cname = None
        if body.connection_id:
            conn = get_connections_store().get_connection(body.datasource.value, body.connection_id)
            cname = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user,
            body.datasource.value,
            body.connection_id,
            cname,
            body.table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {body.datasource.value}/{body.table_name} is not allowed for your account scope.",
            )

    try:
        rule_id = str(uuid4())
        rule = AnomalyRuleConfig(
            anomaly_rule_id=rule_id,
            created_by=current_user.username,
            table_name=body.table_name,
            datasource=body.datasource,
            schedule=body.schedule,
            sql=body.sql,
            metric_name=body.metric_name,
            threshold_mode=body.threshold_mode,
            manual_min=body.manual_min,
            manual_max=body.manual_max,
            training_window_days=body.training_window_days,
            min_required_points=body.min_required_points,
            sensitivity=body.sensitivity,
            training_data_policy={"exclude_anomalies_by_default": body.exclude_anomalies_by_default},
            allow_mark_as_normal=body.allow_mark_as_normal,
            expected_min=body.expected_min,
            expected_max=body.expected_max,
            soft_margin_pct=body.soft_margin_pct,
            min_history_days=body.min_history_days,
            day_of_week_baseline=body.day_of_week_baseline,
            enable_recommendations=body.enable_recommendations,
            enabled=body.enabled,
            connection_id=body.connection_id,
            alert_channels=body.alert_channels,
            meta=body.meta,
        )
        rule_dict = get_anomaly_rules_store().upsert_anomaly_rule(rule)
        
        # Log activity
        get_user_repository().log_activity(AuditLog(
            username=current_user.username,
            action="CREATED",
            object_type="ANOMALY_RULE",
            object_id=rule_id,
            details=f"User created anomaly rule for {rule.metric_name} on {body.datasource.value}/{body.table_name}"
        ))
        
        refresh_jobs()  # Update scheduler
        return _rule_dict_to_response(rule_dict, current_user=current_user)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Invalid rule configuration: {e}")
    except Exception as e:
        logger.exception("Failed to create anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to create anomaly rule: {str(e)}")


@router.get("", response_model=list[AnomalyRuleResponse])
def list_anomaly_rules_endpoint(
    datasource: DatasourceType | None = Query(None),
    connection_id: list[str] | None = Query(None, description="Integration connection IDs. Required for data; configure and test in Integrations tab."),
    current_user: User = Depends(get_current_user)
) -> list[AnomalyRuleResponse]:
    """List anomaly rules. Returns empty unless valid tested connection_ids are provided."""
    ds_filter = datasource.value if datasource else None
    allowed_datasources = _require_tested_connection(connection_id, ds_filter)
    
    if not allowed_datasources:
        return []
        
    # Scope isolation: Filter allowed_datasources by user's explicit scope from Firestore
    if not RbacScopeService.is_super_admin(current_user):
        # User is allowed to see data from a platform if they have at least one scope matching it
        refined_datasources = []
        for ds in allowed_datasources:
            if any(s == ds or s.startswith(f"{ds}:") for s in current_user.allowed_datasources):
                refined_datasources.append(ds)
        allowed_datasources = refined_datasources
        
    if not allowed_datasources:
        return []
        
    try:
        all_rules = []
        rules_store = get_anomaly_rules_store()
        for ds in allowed_datasources:
            rules = rules_store.list_anomaly_rules(ds)
            all_rules.extend(rules)
            
        # Granular filter by user scope
        if not RbacScopeService.is_super_admin(current_user):
            final_rules = []
            for r in all_rules:
                config_json = r.get("config_json") or {}
                t_name = config_json.get("table_name", "")
                cid = config_json.get("connection_id")
                ds = str(r.get("datasource") or config_json.get("datasource") or "snowflake")
                cname = None
                if cid:
                    conn = get_connections_store().get_connection(ds, cid)
                    cname = conn.get("connection_name") if conn else None
                if RbacScopeService.table_allowed(current_user, ds, cid, cname, t_name):
                    final_rules.append(r)
            all_rules = final_rules

        # Filter by specific connection IDs if they are provided (requested via Query)
        if connection_id:
            filtered_rules = []
            for r in all_rules:
                config_json = r.get("config_json") or {}
                # Rule's connection_id must be in our requested list
                if config_json.get("connection_id") in connection_id:
                    filtered_rules.append(r)
            all_rules = filtered_rules

        return [_rule_dict_to_response(r, current_user=current_user) for r in all_rules]
    except Exception as e:
        logger.exception("Failed to list anomaly rules")
        raise HTTPException(status_code=500, detail=f"Failed to list anomaly rules: {str(e)}")


@router.get("/{anomaly_rule_id}", response_model=AnomalyRuleResponse)
def get_anomaly_rule_endpoint(
    anomaly_rule_id: str, 
    datasource: DatasourceType | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> AnomalyRuleResponse:
    """Get an anomaly rule by ID."""
    try:
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id, datasource.value if datasource else None)
        if not rule_dict:
            raise HTTPException(status_code=404, detail=f"Anomaly rule not found: {anomaly_rule_id}")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not _anomaly_rule_table_access(current_user, rule_dict):
                raise HTTPException(status_code=403, detail="Permission denied to access this rule.")

        return _rule_dict_to_response(rule_dict, current_user=current_user)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to get anomaly rule: {str(e)}")


@router.put("/{anomaly_rule_id}", response_model=AnomalyRuleResponse)
def update_anomaly_rule(
    anomaly_rule_id: str, 
    body: AnomalyRuleUpdate, 
    datasource: DatasourceType | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> AnomalyRuleResponse:
    """Update an anomaly rule."""
    try:
        existing = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id, datasource.value if datasource else None)
        if not existing:
            raise HTTPException(status_code=404, detail=f"Anomaly rule not found: {anomaly_rule_id}")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not RbacScopeService.dq_rule_mutation_allowed(
                current_user,
                (existing.get("config_json") or {}).get("created_by"),
            ):
                raise HTTPException(status_code=403, detail="Permission denied to update this rule.")

        config_json = existing.get("config_json") or {}
        # Merge updates
        if body.table_name is not None:
            config_json["table_name"] = body.table_name
        if body.datasource is not None:
            config_json["datasource"] = body.datasource.value
        if body.schedule is not None:
            config_json["schedule"] = body.schedule
        if body.sql is not None:
            config_json["sql"] = body.sql
        if body.metric_name is not None:
            config_json["metric_name"] = body.metric_name
        if body.expected_min is not None:
            config_json["expected_min"] = body.expected_min
        if body.expected_max is not None:
            config_json["expected_max"] = body.expected_max
        if body.soft_margin_pct is not None:
            config_json["soft_margin_pct"] = body.soft_margin_pct
        if body.min_history_days is not None:
            config_json["min_history_days"] = body.min_history_days
        if body.day_of_week_baseline is not None:
            config_json["day_of_week_baseline"] = body.day_of_week_baseline
        if body.enable_recommendations is not None:
            config_json["enable_recommendations"] = body.enable_recommendations
        if body.enabled is not None:
            config_json["enabled"] = body.enabled
        if body.alert_channels is not None:
            config_json["alert_channels"] = body.alert_channels
        if body.meta is not None:
            config_json["meta"] = body.meta
        if body.connection_id is not None:
            config_json["connection_id"] = body.connection_id
        if body.threshold_mode is not None:
            config_json["threshold_mode"] = body.threshold_mode
        if body.manual_min is not None:
            config_json["manual_min"] = body.manual_min
        if body.manual_max is not None:
            config_json["manual_max"] = body.manual_max
        if body.training_window_days is not None:
            config_json["training_window_days"] = body.training_window_days
        if body.min_required_points is not None:
            config_json["min_required_points"] = body.min_required_points
        if body.sensitivity is not None:
            config_json["sensitivity"] = body.sensitivity
        if body.exclude_anomalies_by_default is not None:
            config_json["training_data_policy"] = {"exclude_anomalies_by_default": body.exclude_anomalies_by_default}
        if body.allow_mark_as_normal is not None:
            config_json["allow_mark_as_normal"] = body.allow_mark_as_normal

        rule = AnomalyRuleConfig(**config_json)
        rule_dict = get_anomaly_rules_store().upsert_anomaly_rule(rule)
        refresh_jobs()  # Update scheduler
        return _rule_dict_to_response(rule_dict, current_user=current_user)
    except HTTPException:
        raise
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Invalid rule configuration: {e}")
    except Exception as e:
        logger.exception("Failed to update anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to update anomaly rule: {str(e)}")


@router.delete("/{anomaly_rule_id}", status_code=204, response_class=Response)
def delete_anomaly_rule_endpoint(
    anomaly_rule_id: str, 
    datasource: DatasourceType,
    current_user: User = Depends(get_current_user)
):
    """Delete an anomaly rule."""
    try:
        existing = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id, datasource.value)
        if not existing:
            raise HTTPException(status_code=404, detail=f"Anomaly rule not found: {anomaly_rule_id}")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not RbacScopeService.dq_rule_mutation_allowed(
                current_user,
                (existing.get("config_json") or {}).get("created_by"),
            ):
                raise HTTPException(status_code=403, detail="Permission denied to delete this rule.")

        get_anomaly_rules_store().delete_anomaly_rule(anomaly_rule_id, datasource.value)
        refresh_jobs()  # Update scheduler
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to delete anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to delete anomaly rule: {str(e)}")


@router.post("/{anomaly_rule_id}/test", response_model=AnomalyTestResponse)
def test_anomaly_rule(
    anomaly_rule_id: str,
    datasource: DatasourceType | None = Query(None),
    connection_id: str | None = Query(None, description="Integration connection ID (required). Configure in Integrations tab."),
    current_user: User = Depends(get_current_user)
) -> AnomalyTestResponse:
    """Test an anomaly rule: execute SQL once and return evaluation (does not schedule)."""
    try:
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id, datasource.value if datasource else None)
        if not rule_dict:
            raise HTTPException(status_code=404, detail=f"Anomaly rule not found: {anomaly_rule_id}")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not _anomaly_rule_table_access(current_user, rule_dict):
                raise HTTPException(status_code=403, detail="Permission denied to test this rule.")

        config_json = rule_dict.get("config_json")
        if not config_json:
            raise HTTPException(status_code=400, detail="Rule has no configuration")

        rule = AnomalyRuleConfig(**config_json)

        # Get connection_id - use provided or get active connection
        if not connection_id:
            env = get_settings().environment.value
            connection_id = get_connections_store().get_active_connection_id(rule.datasource.value, env)
            if not connection_id:
                raise HTTPException(
                    status_code=400,
                    detail="connection_id is required. Configure and set an active connection in the Integrations tab."
                )

        # Execute SQL
        try:
            observed_value = execute_single_value_sql(rule.datasource, rule.sql, connection_id)
        except AnomalySqlExecutionError as e:
            raise HTTPException(status_code=400, detail=f"SQL execution failed: {str(e)}")

        # Prepare training data from history
        from app.services.anomaly import auto_threshold
        history_days = max(rule.training_window_days, 30)
        history_list = get_anomaly_observations_store().list_observations_objs(anomaly_rule_id, days=history_days)
        training_series = auto_threshold.get_training_series(history_list, rule)

        # Evaluate
        eval_result = evaluate_anomaly(rule, observed_value, training_series)

        return AnomalyTestResponse(
            observed_value=observed_value,
            status=eval_result.status,
            reason_code=eval_result.reason_code,
            recommendation_text=eval_result.recommendation_text,
            z_score=eval_result.z_score,
            deviation_pct=eval_result.deviation_pct,
            details_json=eval_result.details_json,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to test anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to test anomaly rule: {str(e)}")


@router.post("/test-unsaved", response_model=AnomalyTestResponse)
def test_unsaved_anomaly_rule(
    body: AnomalyRuleCreate,
    connection_id: str | None = Query(None, description="Integration connection ID (required)."),
) -> AnomalyTestResponse:
    """Test an anomaly rule BEFORE saving: execute SQL once and return evaluation."""
    if not connection_id:
        raise HTTPException(status_code=400, detail="connection_id is required for testing unsaved rules.")

    try:
        # Construct rule config from body (no ID yet)
        rule = AnomalyRuleConfig(
            anomaly_rule_id="unsaved_test",
            table_name=body.table_name,
            datasource=body.datasource,
            schedule=body.schedule,
            sql=body.sql,
            metric_name=body.metric_name,
            expected_min=body.expected_min,
            expected_max=body.expected_max,
            soft_margin_pct=body.soft_margin_pct,
            min_history_days=body.min_history_days or 7,
            day_of_week_baseline=body.day_of_week_baseline,
            enable_recommendations=body.enable_recommendations,
            enabled=body.enabled,
            connection_id=connection_id,
            alert_channels=body.alert_channels or {},
            meta=body.meta or {},
        )

        # Execute SQL
        try:
            observed_value = execute_single_value_sql(rule.datasource, rule.sql, connection_id)
        except AnomalySqlExecutionError as e:
            raise HTTPException(status_code=400, detail=f"SQL execution failed: {str(e)}")

        # No history for unsaved rules
        eval_result = evaluate_anomaly(rule, observed_value, [])

        return AnomalyTestResponse(
            observed_value=observed_value,
            status=eval_result.status,
            reason_code=eval_result.reason_code,
            recommendation_text=eval_result.recommendation_text,
            z_score=eval_result.z_score,
            deviation_pct=eval_result.deviation_pct,
            details_json=eval_result.details_json,
        )
    except Exception as e:
        logger.exception("Failed to test unsaved anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to test unsaved anomaly rule: {str(e)}")


@router.get("/{anomaly_rule_id}/observations", response_model=list[AnomalyObservationSeries])
def list_observations_endpoint(
    anomaly_rule_id: str,
    days: int = Query(default=7, ge=1, le=30),
    current_user: User = Depends(get_current_user)
) -> list[AnomalyObservationSeries]:
    """List observations for an anomaly rule (chart-ready series)."""
    try:
        # Verify ownership of the rule first
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
        if not rule_dict:
             raise HTTPException(status_code=404, detail="Rule not found.")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not _anomaly_rule_table_access(current_user, rule_dict):
                raise HTTPException(status_code=403, detail="Permission denied to access observations for this rule.")

        observations = get_anomaly_observations_store().list_observations(anomaly_rule_id, days=days)
        result = []
        for obs in observations:
            ts = obs.get("execution_ts")
            if isinstance(ts, str):
                try:
                    ts_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except Exception:
                    ts_dt = datetime.now(timezone.utc)
            elif isinstance(ts, datetime):
                ts_dt = ts
            else:
                ts_dt = datetime.now(timezone.utc)
            result.append(
                AnomalyObservationSeries(
                    ts=ts_dt.isoformat(),
                    observed_value=obs.get("observed_value", 0.0),
                    expected_value=obs.get("expected_value"),
                    threshold_low=obs.get("threshold_low"),
                    threshold_high=obs.get("threshold_high"),
                    status=AnomalyStatus(obs.get("status", "OK")),
                    anomaly_score=obs.get("anomaly_score"),
                    is_in_training_set=obs.get("is_in_training_set", True),
                    deviation_pct=obs.get("deviation_pct"),
                    reason_code=obs.get("reason_code", ""),
                )
            )
        return result
    except Exception as e:
        logger.exception("Failed to list observations")
        raise HTTPException(status_code=500, detail=f"Failed to list observations: {str(e)}")


@router.get("/{anomaly_rule_id}/observations/latest", response_model=AnomalyObservationResponse)
def get_latest_observation(
    anomaly_rule_id: str,
    current_user: User = Depends(get_current_user)
) -> AnomalyObservationResponse:
    """Get the latest observation for an anomaly rule."""
    try:
        # Verify ownership
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
        if not rule_dict:
             raise HTTPException(status_code=404, detail="Rule not found.")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not _anomaly_rule_table_access(current_user, rule_dict):
                raise HTTPException(
                    status_code=403,
                    detail="Permission denied to access this rule's latest observation.",
                )

        obs_dict = get_anomaly_observations_store().latest_observation(anomaly_rule_id)
        if not obs_dict:
            raise HTTPException(status_code=404, detail=f"No observations found for rule: {anomaly_rule_id}")

        return _observation_dict_to_response(obs_dict)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get latest observation")
        raise HTTPException(status_code=500, detail=f"Failed to get latest observation: {str(e)}")


@router.post("/{anomaly_rule_id}/run-now", response_model=AnomalyObservationResponse)
def run_anomaly_rule_now_endpoint(
    anomaly_rule_id: str,
    current_user: User = Depends(get_current_user)
) -> AnomalyObservationResponse:
    """Execute an anomaly rule immediately and return the observation."""
    try:
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
        if not rule_dict:
            raise HTTPException(status_code=404, detail=f"Anomaly rule not found: {anomaly_rule_id}")
        
        if not RbacScopeService.is_super_admin(current_user):
            if not _anomaly_rule_table_access(current_user, rule_dict):
                raise HTTPException(status_code=403, detail="Permission denied to run this rule.")

        obs_dict = run_anomaly_rule_now(anomaly_rule_id)

        if not obs_dict:
            raise HTTPException(
                status_code=500,
                detail=f"Execution failed for rule {anomaly_rule_id}; no observation was stored. Check server logs.",
            )
        return _observation_dict_to_response(obs_dict)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to run anomaly rule")
        raise HTTPException(status_code=500, detail=f"Failed to run anomaly rule: {str(e)}")


@router.get("/dashboard/summary", response_model=AnomalyDashboardSummary)
def get_anomaly_dashboard_summary(
    connection_id: list[str] | None = Query(None, description="Integration connection IDs. Required for data; configure and test in Integrations tab."),
    current_user: User = Depends(get_current_user)
) -> AnomalyDashboardSummary:
    """Get summary for anomaly dashboard. Returns empty summary unless valid tested connection_ids are provided."""
    allowed_datasources = _require_tested_connection(connection_id, None)
    if not allowed_datasources:
        return AnomalyDashboardSummary(
            active_alerts_count=0,
            last_24h_alerts=[],
            rules_summary=[],
        )
    
    # Scope isolation: Filter allowed_datasources by user's explicit scope
    if not RbacScopeService.is_super_admin(current_user):
        refined = []
        for ds in allowed_datasources:
            if any(s == ds or s.startswith(f"{ds}:") for s in current_user.allowed_datasources):
                refined.append(ds)
        allowed_datasources = refined

    if not allowed_datasources:
        return AnomalyDashboardSummary(active_alerts_count=0, last_24h_alerts=[], rules_summary=[])

    try:
        all_rules = []
        rules_store = get_anomaly_rules_store()
        for ds in allowed_datasources:
            all_rules.extend(rules_store.list_anomaly_rules(ds))
            
        # Filter by specific connection IDs if they are provided
        if connection_id:
            filtered_rules = []
            for r in all_rules:
                config_json = r.get("config_json") or {}
                if config_json.get("connection_id") in connection_id:
                    filtered_rules.append(r)
            all_rules = filtered_rules

        if not RbacScopeService.is_super_admin(current_user):
            all_rules = [r for r in all_rules if _anomaly_rule_table_access(current_user, r)]

        enabled_rules = [r for r in all_rules if r.get("enabled")]

        # Get latest observations for all rules in one go (per datasource)
        obs_store = get_anomaly_observations_store()
        all_latest_obs = {}
        for ds in allowed_datasources:
            # We already imported allowed_datasources from logic above
            ds_obs = obs_store.fetch_latest_observations_batch(ds, days=30)
            all_latest_obs.update(ds_obs)

        alerts_24h: list[dict[str, Any]] = []
        rules_summary: list[dict[str, Any]] = []
        cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)

        for rule_dict in enabled_rules:
            rule_id = rule_dict.get("anomaly_rule_id")
            if not rule_id:
                continue

            config_json = rule_dict.get("config_json") or {}
            metric_name = config_json.get("metric_name", "")
            table_name = config_json.get("table_name", "") or rule_dict.get("table_name", "")
            datasource = rule_dict.get("datasource", "") or config_json.get("datasource", "")

            # Get latest from the pre-fetched batch
            latest_obs = all_latest_obs.get(rule_id)
            
            status = None
            obs_ts = None
            latest_value = None

            if latest_obs:
                obs_ts = latest_obs.get("execution_ts")
                status = latest_obs.get("status", "OK")
                try:
                    latest_value = float(latest_obs.get("observed_value"))
                except (TypeError, ValueError):
                    latest_value = None

                # Collect alerts from last 24h
                if status == "ALERT" and obs_ts and obs_ts >= cutoff_24h:
                    # Enrich observation with context from rule for the dashboard feed
                    latest_obs["table_name"] = table_name
                    latest_obs["connection_id"] = config_json.get("connection_id")
                    alerts_24h.append(latest_obs)

            rules_summary.append({
                "anomaly_rule_id": rule_id,
                "metric_name": metric_name,
                "table_name": table_name,
                "datasource": datasource,
                "latest_status": status,
                "latest_ts": obs_ts,
                "latest_observed_value": latest_value,
            })

        # Count active alerts (status=ALERT in last 24h)
        active_alerts_count = len(alerts_24h)

        # Convert alert dicts to response objects
        alert_responses = []
        for alert_dict in alerts_24h:
            if isinstance(alert_dict, dict):
                alert_responses.append(_observation_dict_to_response(alert_dict))
            else:
                # Already a response object
                alert_responses.append(alert_dict)
        
        return AnomalyDashboardSummary(
            active_alerts_count=active_alerts_count,
            last_24h_alerts=alert_responses,
            rules_summary=[
                AnomalyRuleSummary(
                    anomaly_rule_id=str(s.get("anomaly_rule_id", "")),
                    metric_name=str(s.get("metric_name", "")),
                    table_name=str(s.get("table_name", "")),
                    datasource=str(s.get("datasource", "")),
                    latest_status=s.get("latest_status"),
                    latest_ts=s.get("latest_ts"),
                    latest_observed_value=s.get("latest_observed_value"),
                )
                for s in rules_summary
            ],
        )
    except Exception as e:
        logger.exception("Failed to get anomaly dashboard summary")
        raise HTTPException(status_code=500, detail=f"Failed to get dashboard summary: {str(e)}")


@router.get("/{anomaly_rule_id}/thresholds", response_model=AnomalyThresholdResponse)
def get_rule_thresholds(anomaly_rule_id: str) -> AnomalyThresholdResponse:
    """Get current threshold info and training meta for a rule."""
    rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
    if not rule_dict:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    config_json = rule_dict.get("config_json") or {}
    return AnomalyThresholdResponse(
        threshold_low=config_json.get("last_threshold_low"),
        threshold_high=config_json.get("last_threshold_high"),
        last_trained_ts=datetime.fromisoformat(config_json["last_trained_ts"]) if config_json.get("last_trained_ts") else None,
        sensitivity=config_json.get("sensitivity", "MEDIUM"),
        model_meta=config_json.get("meta", {})
    )


@router.post("/{anomaly_rule_id}/training/exclusions")
def update_training_exclusions(anomaly_rule_id: str, body: AnomalyExclusionRequest):
    """Add or remove a time range from training exclusions."""
    rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
    if not rule_dict:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    config_json = rule_dict.get("config_json") or {}
    exclusions = config_json.get("training_exclusions", [])
    
    if body.action == "ADD":
        exclusions.append({"start_ts": body.start_ts.isoformat(), "end_ts": body.end_ts.isoformat()})
    elif body.action == "REMOVE":
        exclusions = [ex for ex in exclusions if not (ex["start_ts"] == body.start_ts.isoformat() and ex["end_ts"] == body.end_ts.isoformat())]
    
    config_json["training_exclusions"] = exclusions
    rule = AnomalyRuleConfig(**config_json)
    get_anomaly_rules_store().upsert_anomaly_rule(rule)
    return {"status": "success", "exclusions_count": len(exclusions)}


@router.post("/observations/{observation_id}/mark-normal")
def mark_observation_normal(observation_id: str):
    """User feedback: mark this anomaly as normal to include it in future training."""
    try:
        get_anomaly_observations_store().update_observation_feedback(
            observation_id=observation_id,
            feedback="MARKED_NORMAL",
            is_in_training_set=True
        )
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/observations/{observation_id}/exclude-from-training")
def exclude_observation_from_training(observation_id: str):
    """User feedback: explicitly exclude this point from training."""
    try:
        get_anomaly_observations_store().update_observation_feedback(
            observation_id=observation_id,
            feedback="EXCLUDED",
            is_in_training_set=False
        )
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{anomaly_rule_id}/training/preview", response_model=AnomalyTrainingPreviewResponse)
def preview_training_set(anomaly_rule_id: str, days: int = 30) -> AnomalyTrainingPreviewResponse:
    """Preview which points will be included/excluded from training and why."""
    rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
    if not rule_dict:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    config_json = rule_dict.get("config_json") or {}
    rule = AnomalyRuleConfig(**config_json)
    
    history = get_anomaly_observations_store().list_observations_objs(anomaly_rule_id, days=days)
    
    # We want to show ALL points in the last N days and mark them as included/excluded
    from app.services.anomaly import auto_threshold
    
    # Get the "real" training series for comparison
    training_series_set = set()
    training_series = auto_threshold.get_training_series(history, rule)
    for ts, _ in training_series:
        training_series_set.add(ts)
        
    preview_points = []
    for obs in history:
        is_included = obs.execution_ts in training_series_set
        reason = None
        if not is_included:
            # Determine reason
            delta = (datetime.now(timezone.utc).replace(tzinfo=None) - obs.execution_ts).days
            if delta > rule.training_window_days:
                reason = "OUTSIDE_WINDOW"
            else:
                # Check exclusions
                excluded_by_range = False
                for ex in rule.training_exclusions:
                    if ex.start_ts <= obs.execution_ts <= ex.end_ts:
                        excluded_by_range = True
                        break
                if excluded_by_range:
                    reason = "EXCLUDED_BY_RANGE"
                elif obs.status in ["WARN", "ALERT"] and rule.training_data_policy.exclude_anomalies_by_default:
                    if obs.user_feedback != "MARKED_NORMAL":
                        reason = "ANOMALY_EXCLUDED"
                    else:
                        # Should have been included if marked normal...
                        pass
                elif obs.user_feedback == "EXCLUDED":
                    reason = "USER_EXCLUDED"
        
        preview_points.append(TrainingPoint(
            ts=obs.execution_ts,
            value=obs.observed_value,
            is_included=is_included,
            reason=reason
        ))
        
    return AnomalyTrainingPreviewResponse(
        points=preview_points,
        training_window_days=rule.training_window_days,
        min_required_points=rule.min_required_points
    )
