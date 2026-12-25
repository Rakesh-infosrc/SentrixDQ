from __future__ import annotations
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, List, Optional

from app.domain.schemas import ExecutionRequest, TableRunResult
from app.domain.incident_models import IncidentCreate, IncidentStatus, Severity, Priority
from app.services.incident_service_v2 import incident_service_v2
from app.core.container import get_app_repository, get_incident_repository

logger = logging.getLogger(__name__)

class AlertEngine:
    def process_run_results(self, req: ExecutionRequest, result: TableRunResult):
        """Analyze DQ run results and trigger incidents/alerts."""
        from app.domain.schemas import RuleStatus
        failed_rules = [rr for rr in result.rule_results if rr.status in (RuleStatus.FAIL, RuleStatus.ERROR)]
        
        if not failed_rules:
            return

        # 1. Identify Application for this table
        app_info = self._find_app_for_table(req.datasource.value, req.table_name, req.connection_id)
        
        for rr in failed_rules:
            self._handle_rule_failure(req, result, rr, app_info)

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
            # Legacy fallback for existing pre-migration app docs that still parse.
            table_ref = f"{datasource}:{table_name}"
            if table_ref in app.table_refs:
                return {"app_id": app.app_id, "team_id": app.team_owner_id}
        return None

    def _handle_rule_failure(self, req: ExecutionRequest, result: TableRunResult, rule_result: Any, app_info: Optional[dict]):
        """Deduplicate and create/update incident for a specific rule failure."""
        datasource = req.datasource.value
        table_name = req.table_name
        rule_id = rule_result.rule_id
        
        # 1. Deduplication Check (Any OPEN incident for this rule/table)
        existing_inc = get_incident_repository().find_duplicate(table_name, datasource, rule_id, connection_id=req.connection_id)
        
        if existing_inc:
            # Update existing incident with new event and update summary
            get_incident_repository().update_incident(existing_inc.incident_id, {
                "updated_at": datetime.now(timezone.utc),
                "execution_id": str(result.execution_id),
                "last_activity_summary": f"Failure persisted in run {result.execution_id}"
            }, user="SYSTEM")
            logger.info(f"Updated existing incident {existing_inc.incident_id} for {table_name}")
            return

        # 2. Create New Incident
        app_id = app_info["app_id"] if app_info else None
        assigned_team = app_info["team_id"] if app_info and app_info.get("team_id") else "DATA_ENG"
        
        severity = Severity.P3 # Default
        priority = Priority.MEDIUM
        
        if app_info:
            severity = Severity.P2 # App mapped = P2
            priority = Priority.HIGH
            # If application name or ID suggests high criticality (e.g. Sales), move to P1
            if "sales" in (app_info.get("app_id") or "").lower():
                severity = Severity.P1
                priority = Priority.URGENT

        inc_create = IncidentCreate(
            title=f"DQ Failure: {rule_id} on {table_name}",
            description=f"Rule {rule_id} failed with {rule_result.unexpected_count} unexpected values out of {rule_result.total_count}.",
            app_id=app_id,
            table_name=table_name,
            datasource=datasource,
            connection_id=req.connection_id,
            execution_id=str(result.execution_id),
            rule_id=rule_id,
            failure_source=getattr(req, "job_id", "adhoc_run"),
            severity=severity,
            priority=priority,
            assigned_team=assigned_team, # MANDATORY
            tags=[f"app:{app_id}" if app_id else "app:unknown", f"env:{req.env if hasattr(req, 'env') else 'prod'}"]
        )
        
        new_inc = incident_service_v2.create_incident(inc_create, creator="SYSTEM")
        logger.info(f"Created new incident {new_inc.incident_id} for {table_name} (Team: {assigned_team})")

alert_engine = AlertEngine()
