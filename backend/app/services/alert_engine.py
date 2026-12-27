from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from app.domain.schemas import ExecutionRequest, TableRunResult
from app.domain.incident_models import ActivityType, IncidentCreate, Priority, Severity
from app.services.incident_service_v2 import DuplicateIncidentError, incident_service_v2
from app.core.container import get_app_repository, get_incident_repository

logger = logging.getLogger(__name__)


def _resolve_incident_connection_id(connection_id: str | None) -> str:
    if connection_id and str(connection_id).strip():
        return str(connection_id).strip()
    try:
        from app.services.databricks.workspace_identity import (
            WORKSPACE_CONNECTION_ID,
            is_workspace_identity_active,
        )

        if is_workspace_identity_active():
            return WORKSPACE_CONNECTION_ID
    except Exception:
        pass
    return "default"


class AlertEngine:
    def process_run_results(self, req: ExecutionRequest, result: TableRunResult):
        """Analyze DQ run results and trigger incidents/alerts."""
        from app.domain.schemas import RuleStatus

        failed_rules = [rr for rr in result.rule_results if rr.status in (RuleStatus.FAIL, RuleStatus.ERROR)]

        if not failed_rules:
            return

        conn_id = _resolve_incident_connection_id(req.connection_id)
        app_info = self._find_app_for_table(req.datasource.value, req.table_name, conn_id)

        for rr in failed_rules:
            self._handle_rule_failure(req, result, rr, app_info, conn_id)

    def _find_app_for_table(self, datasource: str, table_name: str, connection_id: str | None) -> Optional[dict]:
        """Lookup which application owns this table and return app info."""
        apps = get_app_repository().list_apps(connection_id=connection_id)
        for app in apps:
            for ref in app.table_refs or []:
                if (
                    ref.connection_id == connection_id
                    and ref.datasource == datasource
                    and ref.table_name == table_name
                ):
                    return {"app_id": app.app_id, "team_id": app.team_owner_id}
            table_ref = f"{datasource}:{table_name}"
            if table_ref in app.table_refs:
                return {"app_id": app.app_id, "team_id": app.team_owner_id}
        return None

    def _handle_rule_failure(
        self,
        req: ExecutionRequest,
        result: TableRunResult,
        rule_result: Any,
        app_info: Optional[dict],
        conn_id: str,
    ):
        """Deduplicate and create/update incident for a specific rule failure."""
        datasource = req.datasource.value
        table_name = req.table_name
        rule_id = rule_result.rule_id

        existing_inc = get_incident_repository().find_duplicate(
            table_name,
            datasource,
            rule_id,
            connection_id=conn_id,
        )

        if existing_inc:
            try:
                incident_service_v2.add_activity(
                    existing_inc.incident_id,
                    ActivityType.DUPLICATE_DETECTED,
                    getattr(req, "run_as", None) or "SYSTEM",
                    f"Failure persisted in execution {result.execution_id} (unexpected={rule_result.unexpected_count}/{rule_result.total_count})",
                )
            except Exception as exc:
                logger.warning("Failed to append duplicate activity to %s: %s", existing_inc.incident_id, exc)
            return

        app_id = app_info["app_id"] if app_info else None
        assigned_team = app_info["team_id"] if app_info and app_info.get("team_id") else None

        severity = Severity.P3
        priority = Priority.MEDIUM

        if app_info:
            severity = Severity.P2
            priority = Priority.HIGH
            if "sales" in (app_info.get("app_id") or "").lower():
                severity = Severity.P1
                priority = Priority.CRITICAL

        inc_create = IncidentCreate(
            title=f"DQ Failure: {rule_id} on {table_name}",
            description=f"Rule {rule_id} failed with {rule_result.unexpected_count} unexpected values out of {rule_result.total_count}.",
            app_id=app_id,
            table_name=table_name,
            datasource=datasource,
            connection_id=conn_id,
            execution_id=str(result.execution_id),
            rule_id=rule_id,
            failure_source=getattr(req, "job_id", "adhoc_run"),
            severity=severity,
            priority=priority,
            team_id=assigned_team,
            tags=[f"app:{app_id}" if app_id else "app:unknown", f"env:{req.env if hasattr(req, 'env') else 'prod'}"],
        )

        try:
            new_inc = incident_service_v2.create_incident(
                inc_create,
                creator=getattr(req, "run_as", None) or "SYSTEM",
            )
            logger.info("Created new incident %s for %s (Team: %s)", new_inc.incident_id, table_name, new_inc.team_id)
        except DuplicateIncidentError as dup:
            incident_service_v2.add_activity(
                dup.incident.incident_id,
                ActivityType.DUPLICATE_DETECTED,
                getattr(req, "run_as", None) or "SYSTEM",
                f"Duplicate failure observed in execution {result.execution_id}",
            )


alert_engine = AlertEngine()
