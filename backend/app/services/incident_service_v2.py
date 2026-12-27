from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.core.config import get_settings
from app.domain.auth_models import User
from app.domain.incident_models import (
    ActivityType,
    Impact,
    Incident,
    IncidentCreate,
    IncidentNote,
    IncidentParticipant,
    IncidentPreview,
    IncidentPreviewRequest,
    IncidentSource,
    IncidentStatus,
    IncidentUpdate,
    Priority,
    Severity,
    SLAStatus,
    TimelineEvent,
    TeamRoutingOption,
    Urgency,
    UserRoutingOption,
)
from app.services.audit_service import audit_service
from app.services.dashboard_lineage_service import DashboardLineageService
from app.core.container import (
    get_app_repository,
    get_incident_repository,
    get_team_repository,
    get_user_repository,
)
from app.services.platform.application_service import application_service
from app.services.platform.store_factory import get_summary_store
from app.services.risk_engine_v2 import risk_engine_v2
from app.domain.correlation_models import CorrelationGroup

logger = logging.getLogger(__name__)


@dataclass
class OrchestrationContext:
    app_id: str | None
    app_name: str | None
    team_id: str | None
    team_name: str | None
    ownership_status: str
    ownership_message: str
    team_auto_assigned: bool
    allow_manual_team_selection: bool
    risk_score: float
    dq_score: float | None
    fail_count_24h: int
    affected_dashboards: list[str]
    affected_assets: list[str]
    severity: Severity
    impact: Impact
    priority: Priority
    urgency: Urgency
    response_sla_minutes: int
    resolution_sla_minutes: int
    sla_response_deadline: datetime
    sla_resolution_deadline: datetime
    escalation_policy: str
    escalation_queue: str
    current_sla_health: SLAStatus
    sla_status: SLAStatus
    duplicate_incident: Incident | None
    available_teams: list[TeamRoutingOption]
    available_assignees: list[UserRoutingOption]
    title_suggestion: str
    description_template: str
    detected_at: datetime


class _UnassignedTeam:
    team_id = "UNASSIGNED"
    name = "Unassigned"


class DuplicateIncidentError(ValueError):
    def __init__(self, incident: Incident):
        super().__init__(f"Duplicate active incident exists: {incident.incident_id}")
        self.incident = incident


class IncidentServiceV2:
    DEDUPE_COOLDOWN_MINUTES = 30
    CORRELATION_WINDOW_MINUTES = 60
    RESOLUTION_SLA_WINDOWS = {
        Severity.P1: timedelta(minutes=30),
        Severity.P2: timedelta(hours=2),
        Severity.P3: timedelta(hours=6),
        Severity.P4: timedelta(hours=24),
        "P1": timedelta(minutes=30),
        "P2": timedelta(hours=2),
        "P3": timedelta(hours=6),
        "P4": timedelta(hours=24),
    }

    RESPONSE_SLA_MINUTES = {
        Severity.P1: 15,
        Severity.P2: 30,
        Severity.P3: 60,
        Severity.P4: 240,
        "P1": 15,
        "P2": 30,
        "P3": 60,
        "P4": 240,
    }

    ACTIVE_STATUSES = {
        IncidentStatus.NEW.value,
        IncidentStatus.ACKNOWLEDGED.value,
        IncidentStatus.INVESTIGATING.value,
        IncidentStatus.MITIGATED.value,
        IncidentStatus.WAITING.value,
        IncidentStatus.REOPENED.value,
        IncidentStatus.ASSIGNED.value,
        IncidentStatus.FIX_IN_PROGRESS.value,
    }

    def __init__(self) -> None:
        self.lineage_service = DashboardLineageService()
        self.user_store = get_user_repository()
        self._incidents = get_incident_repository()
        self._apps = get_app_repository()
        self._teams = get_team_repository()

    def preview_incident(self, request: IncidentPreviewRequest, severity_override_allowed: bool = False) -> IncidentPreview:
        context = self._build_orchestration_context(
            connection_id=request.connection_id,
            datasource=request.datasource,
            table_name=request.table_name,
            app_id=request.app_id,
            rule_id=request.rule_id,
            failure_source=request.failure_source,
            dq_score=request.dq_score,
            risk_score=request.risk_score,
            fail_count_24h=request.fail_count_24h,
            manual_team_id=request.team_id,
            severity_override=request.severity_override,
        )
        return IncidentPreview(
            connection_id=request.connection_id,
            datasource=request.datasource,
            table_name=request.table_name,
            app_id=context.app_id,
            app_name=context.app_name,
            team_id=context.team_id,
            team_name=context.team_name,
            ownership_status=context.ownership_status,
            ownership_message=context.ownership_message,
            team_auto_assigned=context.team_auto_assigned,
            allow_manual_team_selection=context.allow_manual_team_selection,
            severity=context.severity,
            impact=context.impact,
            priority=context.priority,
            urgency=context.urgency,
            response_sla_minutes=context.response_sla_minutes,
            resolution_sla_minutes=context.resolution_sla_minutes,
            sla_response_deadline=context.sla_response_deadline,
            sla_resolution_deadline=context.sla_resolution_deadline,
            escalation_policy=context.escalation_policy,
            escalation_queue=context.escalation_queue,
            current_sla_health=context.current_sla_health,
            sla_status=context.sla_status,
            risk_score=context.risk_score,
            dq_score=context.dq_score,
            fail_count_24h=context.fail_count_24h,
            affected_dashboards=context.affected_dashboards,
            affected_assets=context.affected_assets,
            duplicate_incident=context.duplicate_incident,
            available_teams=context.available_teams,
            available_assignees=context.available_assignees,
            detected_at=context.detected_at,
            severity_auto_detected=request.severity_override is None,
            severity_override_allowed=severity_override_allowed,
            title_suggestion=context.title_suggestion,
            description_template=context.description_template,
        )

    def create_incident(self, request: IncidentCreate, creator: str = "SYSTEM") -> Incident:
        if not request.connection_id:
            raise ValueError("connection_id is required.")

        context = self._build_orchestration_context(
            connection_id=request.connection_id,
            datasource=request.datasource,
            table_name=request.table_name,
            app_id=request.app_id,
            rule_id=request.rule_id,
            failure_source=request.failure_source,
            manual_team_id=request.team_id,
            severity_override=request.severity,
        )
        if context.duplicate_incident and not request.allow_duplicate:
            raise DuplicateIncidentError(context.duplicate_incident)

        team = self._resolve_final_team(request.connection_id, request.team_id, context)
        now = datetime.now(timezone.utc)

        # Application-centric assignment: if no assignee is selected, prefer application owners.
        selected_assignee_id = request.assigned_user_id
        selected_assignee_username = request.assigned_user
        selected_assignee_name = request.assigned_user_name or request.assigned_user
        if not selected_assignee_id and context.app_id:
            try:
                app = self._apps.get_app(context.app_id)
                owner_ids = (app.application_owner_ids or []) if app else []
                if owner_ids:
                    selected_assignee_id = owner_ids[0]
                    # Resolve user fields for UI readability
                    for u in self.user_store.list_users(caller_role="SUPER_ADMIN"):
                        if u.user_id == selected_assignee_id:
                            selected_assignee_username = u.username
                            selected_assignee_name = u.name or u.username
                            break
            except Exception:
                pass

        watchers = request.watchers or []
        comments = []
        work_notes = []
        if request.comment:
            comments.append(self._build_note(creator, request.comment, now))
        if request.work_note:
            work_notes.append(self._build_note(creator, request.work_note, now))
        incident = Incident(
            incident_id="",
            connection_id=request.connection_id,
            title=request.title or context.title_suggestion,
            description=request.description or context.description_template,
            datasource=request.datasource.lower(),
            table_name=request.table_name,
            app_id=context.app_id,
            app_name=context.app_name,
            assigned_application_id=context.app_id,
            team_id=team.team_id,
            team_name=team.name,
            assigned_user_id=selected_assignee_id,
            assigned_user=selected_assignee_username,
            assigned_user_name=selected_assignee_name,
            source=request.source,
            execution_id=request.execution_id,
            rule_id=request.rule_id,
            failure_source=request.failure_source,
            severity=request.severity if request.severity else context.severity,
            priority=request.priority if request.priority else context.priority,
            urgency=request.urgency if request.urgency else context.urgency,
            status=IncidentStatus.NEW,
            impact=request.impact if request.impact else context.impact,
            affected_dashboards=request.affected_dashboards or context.affected_dashboards,
            watchers=watchers,
            comments=comments,
            work_notes=work_notes,
            sla_response_deadline=context.sla_response_deadline,
            sla_resolution_deadline=context.sla_resolution_deadline,
            escalation_policy=context.escalation_policy,
            escalation_queue=context.escalation_queue,
            current_sla_health=context.current_sla_health,
            sla_status=context.sla_status,
            creator=creator,
            created_by=creator,
            tags=self._build_tags(request.tags, context.app_id, team.team_id, request.connection_id),
            last_activity_summary="Incident created from Governance Hub" if request.source == IncidentSource.MANUAL else "Incident created",
            created_at=now,
            updated_at=now,
            detected_at=now,
            dedupe_key=self._dedupe_key(
                connection_id=request.connection_id,
                datasource=request.datasource,
                table_name=request.table_name,
                app_id=context.app_id,
                rule_id=request.rule_id,
            ),
            cooldown_until=now + timedelta(minutes=self.DEDUPE_COOLDOWN_MINUTES),
            activity_timeline=self._initial_timeline(
                team_name=team.name,
                assigned_user=selected_assignee_name or selected_assignee_username,
                actor=creator,
                timestamp=now,
                duplicate_incident=context.duplicate_incident,
                watchers=watchers,
                comment=request.comment,
                work_note=request.work_note,
            ),
        )
        incident.correlation_group_id = self._correlation_group_id(incident)
        created = self._incidents.create_incident(incident)
        if created.correlation_group_id:
            try:
                # Ensure group exists and add real incident id as a member.
                self._ensure_group_and_add_member(created.correlation_group_id, created)
            except Exception:
                pass
        if created.app_id:
            try:
                application_service._pending_updates.discard((created.app_id, created.connection_id))
            except Exception:
                pass
        try:
            from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_snapshot

            invalidate_asset_drilldown_snapshot(
                datasource=created.datasource,
                table_name=created.table_name,
                connection_id=created.connection_id,
                reason="incident_v2_create",
            )
        except Exception:
            logger.debug(
                "asset drilldown snapshot invalidation after incident create failed",
                exc_info=True,
            )
        return created

    def create_incident_from_rule_failure(
        self,
        *,
        connection_id: str,
        datasource: str,
        table_name: str,
        rule_id: str | None = None,
        execution_id: str | None = None,
        title: str | None = None,
        description: str | None = None,
        severity: Severity | None = None,
        failure_source: str | None = None,
        creator: str = "SYSTEM",
    ) -> Incident:
        context = self._build_orchestration_context(
            connection_id=connection_id,
            datasource=datasource,
            table_name=table_name,
            app_id=None,
            rule_id=rule_id,
            failure_source=failure_source,
            severity_override=severity,
        )
        if not context.team_id:
            raise ValueError("Team ownership must be configured or selected before rule failures can open incidents.")
        request = IncidentCreate(
            connection_id=connection_id,
            datasource=datasource,
            table_name=table_name,
            rule_id=rule_id,
            execution_id=execution_id,
            failure_source=failure_source,
            title=title or context.title_suggestion,
            description=description or context.description_template,
            severity=severity or context.severity,
            priority=context.priority,
            impact=context.impact,
            source=IncidentSource.RULE_FAILURE,
            team_id=context.team_id,
            team_name=context.team_name,
        )
        return self.create_incident(request, creator=creator)

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        incident = self._incidents.get_incident(incident_id)
        if not incident:
            return None
        return self._refresh_sla_status(incident)

    def list_incidents(self, **filters) -> list[Incident]:
        incidents = self._incidents.list_incidents(**filters)
        return [self._refresh_sla_status(i, persist=False) for i in incidents]

    def update_incident(self, incident_id: str, update_data: IncidentUpdate, user: str = "SYSTEM") -> Optional[Incident]:
        current = self.get_incident(incident_id)
        if not current:
            return None

        updates = update_data.model_dump(exclude_unset=True)
        updates.pop("assignee", None)
        updates.pop("assigned_team", None)

        now = datetime.now(timezone.utc)

        timeline = list(current.activity_timeline or [])
        if "team_id" in updates and updates["team_id"] != current.team_id:
            if not updates["team_id"] or updates["team_id"] == "UNASSIGNED":
                updates["team_id"] = "UNASSIGNED"
                updates["team_name"] = "Unassigned"
            else:
                team = self._require_team(updates["team_id"], current.connection_id)
                updates["team_name"] = team.name
            timeline.append(
                TimelineEvent(
                    event_type=ActivityType.ASSIGNED_TEAM,
                    user=user,
                    timestamp=now,
                    detail=f"Assigned team: {updates['team_name']}",
                )
            )
        if "assigned_user" in updates and updates.get("assigned_user") != current.assigned_user:
            if updates.get("assigned_user_name") is None and updates.get("assigned_user"):
                updates["assigned_user_name"] = updates.get("assigned_user")
            assignee_label = updates.get("assigned_user_name") or updates.get("assigned_user") or "Unassigned"
            timeline.append(
                TimelineEvent(
                    event_type=ActivityType.ASSIGNED_USER,
                    user=user,
                    timestamp=now,
                    detail=f"Owner updated to {assignee_label}",
                )
            )
            updates["last_activity_summary"] = f"Owner assigned to {assignee_label}"

        if "status" in updates and updates["status"] != current.status:
            new_status = updates["status"]
            if not self._is_valid_transition(current.status, new_status):
                raise ValueError(f"Invalid status transition from {current.status} to {new_status}")
            status_str = new_status.value if hasattr(new_status, "value") else str(new_status)
            updates["last_activity_summary"] = f"Status changed to {status_str} by {user}"
            updates.update(self._lifecycle_timestamp_updates(current, new_status, now))
            evt_type = {
                IncidentStatus.ACKNOWLEDGED.value: ActivityType.ACKNOWLEDGED,
                IncidentStatus.INVESTIGATING.value: ActivityType.INVESTIGATING_STARTED,
                IncidentStatus.MITIGATED.value: ActivityType.MITIGATED,
                IncidentStatus.RESOLVED.value: ActivityType.RESOLVED,
                IncidentStatus.CLOSED.value: ActivityType.CLOSED,
                IncidentStatus.REOPENED.value: ActivityType.REOPENED,
            }.get(status_str, ActivityType.STATUS_CHANGED)
            timeline.append(
                TimelineEvent(
                    event_type=evt_type,
                    user=user,
                    timestamp=now,
                    detail=f"Status transitioned to {status_str}",
                )
            )

        if "fix_explanation" in updates and updates.get("fix_explanation"):
            fix_text = str(updates["fix_explanation"]).strip()
            timeline.append(
                TimelineEvent(
                    event_type=ActivityType.MITIGATED,
                    user=user,
                    timestamp=now,
                    detail=f"Remediation recorded: {fix_text}",
                )
            )
            updates["last_activity_summary"] = f"Remediation recorded by {user}"

        if timeline != list(current.activity_timeline or []):
            updates["activity_timeline"] = timeline

        if "severity" in updates and updates["severity"] != current.severity:
            updates["sla_response_deadline"] = self._calculate_response_deadline(updates["severity"])
            updates["sla_resolution_deadline"] = self._calculate_resolution_deadline(updates["severity"])
            updates["priority"] = self._priority_from_severity(updates["severity"])
            updates["urgency"] = self._urgency_from_severity(updates["severity"])
            updates["impact"] = self._impact_from_severity(updates["severity"])
            updates["escalation_policy"] = self._escalation_policy(updates["severity"])
            updates["escalation_queue"] = self._escalation_queue(updates["severity"])

        keys_for_asset_invalidation = set(updates.keys())

        updated_preview = current.model_copy(update=updates)
        updates["current_sla_health"] = self.compute_sla_status(updated_preview)
        updates["sla_status"] = self.compute_sla_status(updated_preview)
        updates.update(self._sre_metric_snapshot_updates(updated_preview))
        result = self._incidents.update_incident(incident_id, updates, user=user)
        if result:
            try:
                from app.services.dashboard.snapshot_invalidation import (
                    incident_v2_firestore_patch_keys_affect_asset_summary,
                    invalidate_asset_drilldown_snapshot,
                )

                if incident_v2_firestore_patch_keys_affect_asset_summary(keys_for_asset_invalidation):
                    invalidate_asset_drilldown_snapshot(
                        datasource=result.datasource,
                        table_name=result.table_name,
                        connection_id=result.connection_id,
                        reason="incident_v2_update",
                    )
            except Exception:
                logger.debug(
                    "asset drilldown snapshot invalidation after incident update failed",
                    exc_info=True,
                )
        return result

    def assign_incident(
        self,
        incident_id: str,
        *,
        team_id: str | None = None,
        assigned_user: str | None = None,
        user: str = "SYSTEM",
    ) -> Optional[Incident]:
        current = self.get_incident(incident_id)
        if not current:
            return None
        updates: dict[str, Any] = {}
        if team_id is not None:
            team = self._require_team(team_id, current.connection_id)
            updates["team_id"] = team_id
            updates["team_name"] = team.name
        if assigned_user is not None and not updates.get("assigned_user_name"):
            updates["assigned_user_name"] = assigned_user
        if assigned_user is not None:
            updates["assigned_user"] = assigned_user
        return self.update_incident(incident_id, IncidentUpdate(**updates), user=user)

    def change_status(self, incident_id: str, status: IncidentStatus, user: str = "SYSTEM") -> Optional[Incident]:
        return self.update_incident(incident_id, IncidentUpdate(status=status), user=user)

    def add_activity(
        self,
        incident_id: str,
        activity_type: ActivityType | str,
        user: str,
        detail: str,
    ) -> Optional[Incident]:
        return self._incidents.append_activity(incident_id, activity_type, user, detail)

    def add_comment(self, incident_id: str, user: str, comment: str) -> Optional[Incident]:
        incident = self._incidents.append_comment(incident_id, self._build_note(user, comment))
        if incident:
            self._incidents.append_activity(
                incident_id,
                ActivityType.COMMENT_ADDED,
                user,
                "Customer comment added.",
            )
        return self.get_incident(incident_id)

    def add_work_note(self, incident_id: str, user: str, note: str) -> Optional[Incident]:
        incident = self._incidents.append_work_note(incident_id, self._build_note(user, note))
        if incident:
            self._incidents.append_activity(
                incident_id,
                ActivityType.WORK_NOTE_ADDED,
                user,
                "Internal work note added.",
            )
        return self.get_incident(incident_id)

    def replace_watchers(
        self,
        incident_id: str,
        watchers: list[IncidentParticipant],
        user: str = "SYSTEM",
    ) -> Optional[Incident]:
        return self.update_incident(
            incident_id,
            IncidentUpdate(watchers=watchers),
            user=user,
        )

    def compute_sla_status(self, incident: Incident) -> SLAStatus:
        if incident.status in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED, "RESOLVED", "CLOSED"):
            return SLAStatus.HEALTHY
        deadline_source = incident.sla_resolution_deadline or incident.sla_response_deadline
        if not deadline_source:
            return SLAStatus.HEALTHY
        now = datetime.now(timezone.utc)
        deadline = deadline_source if deadline_source.tzinfo else deadline_source.replace(tzinfo=timezone.utc)
        if now >= deadline:
            return SLAStatus.BREACHED
        total = (deadline - incident.created_at).total_seconds() if incident.created_at else 0
        remaining = (deadline - now).total_seconds()
        if total > 0 and remaining <= total * 0.25:
            return SLAStatus.APPROACHING
        return SLAStatus.HEALTHY

    def check_sla_breaches(self) -> None:
        for incident in self.list_incidents():
            self._refresh_sla_status(incident)

    def log_audit(self, actor: User, action: str, incident: Incident, details: dict[str, Any]) -> None:
        audit_service.log_activity(
            user=actor,
            action=action,
            resource_type="INCIDENT",
            resource_id=incident.incident_id,
            details=details,
        )

    def _build_orchestration_context(
        self,
        *,
        connection_id: str,
        datasource: str,
        table_name: str,
        app_id: str | None,
        rule_id: str | None,
        failure_source: str | None,
        dq_score: float | None = None,
        risk_score: float | None = None,
        fail_count_24h: int | None = None,
        manual_team_id: str | None = None,
        severity_override: Severity | None = None,
    ) -> OrchestrationContext:
        detected_at = datetime.now(timezone.utc)
        app = self._resolve_application(connection_id, datasource, table_name, app_id=app_id)
        resolved_team = self._resolve_team_for_app(app, connection_id) if app else None
        selected_team = (
            self._require_team(manual_team_id, connection_id)
            if manual_team_id and manual_team_id != "UNASSIGNED"
            else None
        )
        team = resolved_team or selected_team

        summary = get_summary_store().get_summary(
            get_settings().environment.value, datasource, table_name, connection_id=connection_id
        ) or {}
        lineage = self.lineage_service.get_lineage_for_table(table_name) or {}
        dashboards = [
            d for d in lineage.get("dashboards", [])
            if not d.get("connection_id") or d.get("connection_id") == connection_id
        ]
        affected_dashboards = [d.get("title") or d.get("id") or "Unknown Dashboard" for d in dashboards[:20]]
        affected_assets = list(affected_dashboards)
        if app and app.name and app.name not in affected_assets:
            affected_assets.append(app.name)
        if failure_source and failure_source not in affected_assets:
            affected_assets.append(failure_source)

        effective_dq_score = dq_score if dq_score is not None else summary.get("latest_dq_score")
        effective_fail_count = int(fail_count_24h if fail_count_24h is not None else summary.get("fail_count_24h") or 0)
        effective_risk = float(
            risk_score if risk_score is not None else (risk_engine_v2.get_asset_risk(datasource, table_name, connection_id=connection_id) or {}).get("risk_score") or 0
        )

        auto_severity = self._auto_severity(
            dq_score=effective_dq_score,
            risk_score=effective_risk,
            fail_count_24h=effective_fail_count,
            downstream_dashboards=len(affected_dashboards),
            app=app,
        )
        severity = severity_override or auto_severity
        impact = self._impact_from_severity(severity)
        priority = self._priority_from_severity(severity)
        urgency = self._urgency_from_severity(severity)
        response_sla_minutes = self._response_sla_minutes(severity)
        resolution_sla_minutes = self._resolution_sla_minutes(severity)
        sla_response_deadline = self._calculate_response_deadline(severity, detected_at)
        sla_resolution_deadline = self._calculate_resolution_deadline(severity, detected_at)
        escalation_policy = self._escalation_policy(severity)
        escalation_queue = self._escalation_queue(severity)
        duplicate = self._find_duplicate(
            connection_id=connection_id,
            datasource=datasource,
            table_name=table_name,
            app_id=app.app_id if app else None,
            rule_id=rule_id,
            failure_source=failure_source,
        )
        title_suggestion = self._title_suggestion(table_name=table_name, rule_id=rule_id, dq_score=effective_dq_score)
        description = self._description_template(
            datasource=datasource,
            table_name=table_name,
            rule_id=rule_id,
            dq_score=effective_dq_score,
            fail_count_24h=effective_fail_count,
            affected_dashboards=affected_dashboards,
            detected_at=detected_at,
        )
        ownership_status, ownership_message, team_auto_assigned, allow_manual_team_selection = self._ownership_state(
            app=app,
            resolved_team=resolved_team,
            selected_team=selected_team,
        )

        preview_incident = Incident(
            incident_id="preview",
            connection_id=connection_id,
            title=title_suggestion,
            description=description,
            datasource=datasource.lower(),
            table_name=table_name,
            app_id=app.app_id if app else None,
            app_name=app.name if app else None,
            assigned_application_id=app.app_id if app else None,
            team_id=team.team_id if team else "UNASSIGNED",
            team_name=team.name if team else "Manual selection required",
            assigned_user=None,
            source=IncidentSource.MANUAL,
            severity=severity,
            priority=priority,
            urgency=urgency,
            status=IncidentStatus.NEW,
            impact=impact,
            affected_dashboards=affected_dashboards,
            sla_response_deadline=sla_response_deadline,
            sla_resolution_deadline=sla_resolution_deadline,
            escalation_policy=escalation_policy,
            escalation_queue=escalation_queue,
            current_sla_health=SLAStatus.HEALTHY,
            sla_status=SLAStatus.HEALTHY,
            creator="SYSTEM",
            tags=[],
            created_at=detected_at,
            updated_at=detected_at,
            activity_timeline=[],
        )
        sla_status = self.compute_sla_status(preview_incident)
        available_teams = self._available_teams(connection_id)
        available_assignees = self._available_assignees_for_app(app)
        if not available_assignees:
            available_assignees = self._available_assignees_all(connection_id)
        return OrchestrationContext(
            app_id=app.app_id if app else None,
            app_name=app.name if app else None,
            team_id=team.team_id if team else None,
            team_name=team.name if team else None,
            ownership_status=ownership_status,
            ownership_message=ownership_message,
            team_auto_assigned=team_auto_assigned,
            allow_manual_team_selection=allow_manual_team_selection,
            risk_score=effective_risk,
            dq_score=float(effective_dq_score) if effective_dq_score is not None else None,
            fail_count_24h=effective_fail_count,
            affected_dashboards=affected_dashboards,
            affected_assets=affected_assets,
            severity=severity,
            impact=impact,
            priority=priority,
            urgency=urgency,
            response_sla_minutes=response_sla_minutes,
            resolution_sla_minutes=resolution_sla_minutes,
            sla_response_deadline=sla_response_deadline,
            sla_resolution_deadline=sla_resolution_deadline,
            escalation_policy=escalation_policy,
            escalation_queue=escalation_queue,
            current_sla_health=sla_status,
            sla_status=sla_status,
            duplicate_incident=duplicate,
            available_teams=available_teams,
            available_assignees=available_assignees,
            title_suggestion=title_suggestion,
            description_template=description,
            detected_at=detected_at,
        )

    def _resolve_application(self, connection_id: str, datasource: str, table_name: str, app_id: str | None = None):
        if app_id:
            app = self._apps.get_app(app_id)
            if app and app.connection_id == connection_id:
                return app
        return self._apps.find_app_by_table(connection_id, datasource, table_name)

    def _resolve_team_for_app(self, app: Any | None, connection_id: str):
        if not app or not app.team_owner_id:
            return None
        try:
            return self._require_team(app.team_owner_id, connection_id)
        except ValueError:
            logger.warning("Incident routing: app %s has missing/invalid team owner %s", getattr(app, "app_id", None), getattr(app, "team_owner_id", None))
            return None

    def _resolve_final_team(self, connection_id: str, requested_team_id: str | None, context: OrchestrationContext):
        if requested_team_id and requested_team_id != "UNASSIGNED":
            return self._require_team(requested_team_id, connection_id)
        if context.team_id and context.team_id != "UNASSIGNED":
            return self._require_team(context.team_id, connection_id)
        return _UnassignedTeam()

    def _require_team(self, team_id: str | None, connection_id: str):
        if not team_id:
            raise ValueError("Team ownership is required.")
        team = self._teams.get_team(team_id)
        if not team:
            raise ValueError("Selected team does not exist.")
        if team.connection_id != connection_id:
            raise ValueError("Cannot assign team from a different connection.")
        return team

    def _find_duplicate(
        self,
        *,
        connection_id: str,
        datasource: str,
        table_name: str,
        app_id: str | None,
        rule_id: str | None,
        failure_source: str | None,
    ) -> Incident | None:
        # First: active-incident dedupe
        dup = self._incidents.find_duplicate(
            table_name=table_name,
            datasource=datasource,
            rule_id=rule_id,
            connection_id=connection_id,
            app_id=app_id,
            failure_source=failure_source,
        )
        if dup:
            return dup

        # Second: cooldown + flapping suppression based on recent incident frequency
        now = datetime.now(timezone.utc)
        recent = self._incidents.list_recent_for_asset(
            table_name=table_name,
            datasource=datasource,
            connection_id=connection_id,
            limit=20,
        )
        for inc in recent:
            try:
                st = inc.status.value if hasattr(inc.status, "value") else str(inc.status)
                if st in {"RESOLVED", "CLOSED"}:
                    continue
                cooldown_until = getattr(inc, "cooldown_until", None)
                if cooldown_until and cooldown_until.tzinfo is None:
                    cooldown_until = cooldown_until.replace(tzinfo=timezone.utc)
                if cooldown_until and now < cooldown_until:
                    return inc
            except Exception:
                continue

        # Flapping heuristic: multiple incidents created within last 60 minutes.
        window_cutoff = now - timedelta(minutes=self.CORRELATION_WINDOW_MINUTES)
        recent_in_window = [i for i in recent if getattr(i, "created_at", None) and i.created_at >= window_cutoff]
        if len(recent_in_window) >= 4:
            # Treat as suppressed duplicate of newest incident to avoid incident explosion.
            newest = recent_in_window[0]
            try:
                self._incidents.update_incident(
                    newest.incident_id,
                    {"is_flapping": True, "last_activity_summary": "Flapping detected; suppressing duplicate incidents."},
                    user="SYSTEM",
                )
            except Exception:
                pass
            return newest

        return None

    def _dedupe_key(self, *, connection_id: str, datasource: str, table_name: str, app_id: str | None, rule_id: str | None) -> str:
        return ":".join(
            [
                str(connection_id or "").strip(),
                str(datasource or "").lower().strip(),
                str(table_name or "").strip(),
                str(app_id or "").strip(),
                str(rule_id or "").strip(),
            ]
        )

    def _correlation_group_id(self, incident: Incident) -> str | None:
        """MVP correlation: group by connection + app (or datasource) in a rolling time window."""
        now = incident.created_at if incident.created_at else datetime.now(timezone.utc)
        bucket = int(now.timestamp() // (self.CORRELATION_WINDOW_MINUTES * 60))
        key = (incident.app_id or incident.datasource or "unknown").replace(":", "_").replace("/", "_")
        return f"grp_{incident.connection_id}_{key}_{bucket}"

    def _ensure_group_and_add_member(self, group_id: str, incident: Incident) -> None:
        now = datetime.now(timezone.utc)
        title = f"{(incident.app_name or incident.app_id or incident.datasource or 'Pipeline').upper()} INCIDENT"
        group = self._incidents.get_incident_group(group_id)
        if not group:
            group = CorrelationGroup(
                group_id=group_id,
                title=title,
                connection_id=incident.connection_id,
                status="ACTIVE",
                severity=str(getattr(incident, 'severity', 'P3')),
                root_cause_candidate=None,
                member_incident_ids=[],
                created_at=now,
                updated_at=now,
            )
            self._incidents.upsert_incident_group(group)
        self._incidents.add_incident_to_group(group_id, incident.incident_id)

    def _initial_timeline(
        self,
        *,
        team_name: str,
        assigned_user: str | None,
        actor: str,
        timestamp: datetime,
        duplicate_incident: Incident | None = None,
        watchers: list[IncidentParticipant] | None = None,
        comment: str | None = None,
        work_note: str | None = None,
    ) -> list[TimelineEvent]:
        events = [
            TimelineEvent(type=ActivityType.CREATED, user=actor, timestamp=timestamp, detail="Incident created."),
            TimelineEvent(type=ActivityType.ASSIGNED_TEAM, user=actor, timestamp=timestamp, detail=f"Incident routed to team {team_name}."),
        ]
        if assigned_user:
            events.append(TimelineEvent(type=ActivityType.ASSIGNED_USER, user=actor, timestamp=timestamp, detail=f"Incident assigned to user {assigned_user}."))
        if duplicate_incident:
            events.append(TimelineEvent(type=ActivityType.DUPLICATE_DETECTED, user=actor, timestamp=timestamp, detail=f"Potential duplicate detected against {duplicate_incident.incident_id}; continued anyway."))
        if watchers:
            events.append(TimelineEvent(type=ActivityType.WATCHER_ADDED, user=actor, timestamp=timestamp, detail=f"{len(watchers)} watcher(s) added to the incident."))
        if comment:
            events.append(TimelineEvent(type=ActivityType.COMMENT_ADDED, user=actor, timestamp=timestamp, detail="Customer comment added during creation."))
        if work_note:
            events.append(TimelineEvent(type=ActivityType.WORK_NOTE_ADDED, user=actor, timestamp=timestamp, detail="Initial internal work note captured."))
        return events

    def _auto_severity(
        self,
        *,
        dq_score: float | None,
        risk_score: float,
        fail_count_24h: int,
        downstream_dashboards: int,
        app: Any,
    ) -> Severity:
        app_high_impact = bool(app and ((app.risk_score or 0) >= 70 or len(app.table_refs or []) >= 10))
        if (dq_score is not None and dq_score < 40) or (app_high_impact and downstream_dashboards >= 3) or fail_count_24h >= 5:
            return Severity.P1
        if risk_score >= 60 or fail_count_24h >= 2 or downstream_dashboards >= 2:
            return Severity.P2
        if risk_score >= 25 or (dq_score is not None and dq_score < 80):
            return Severity.P3
        return Severity.P4

    def _calculate_resolution_deadline(self, severity: Severity | str, start: datetime | None = None) -> datetime:
        base = start or datetime.now(timezone.utc)
        return base + self.RESOLUTION_SLA_WINDOWS.get(severity, timedelta(hours=6))

    def _calculate_response_deadline(self, severity: Severity | str, start: datetime | None = None) -> datetime:
        base = start or datetime.now(timezone.utc)
        return base + timedelta(minutes=self._response_sla_minutes(severity))

    def _response_sla_minutes(self, severity: Severity | str) -> int:
        return self.RESPONSE_SLA_MINUTES.get(severity, 60)

    def _resolution_sla_minutes(self, severity: Severity | str) -> int:
        return int(self.RESOLUTION_SLA_WINDOWS.get(severity, timedelta(hours=6)).total_seconds() / 60)

    def _refresh_sla_status(self, incident: Incident, persist: bool = True) -> Incident:
        status = self.compute_sla_status(incident)
        if status != incident.sla_status:
            incident.sla_status = status
            incident.current_sla_health = status
            if persist:
                self._incidents.update_incident(
                    incident.incident_id,
                    {
                        "sla_status": status,
                        "current_sla_health": status,
                        "last_activity_summary": f"SLA status changed to {status}",
                    },
                    user="SYSTEM",
                )
        return incident

    def _is_valid_transition(self, current: IncidentStatus | str, target: IncidentStatus | str) -> bool:
        current_value = current.value if hasattr(current, "value") else str(current)
        target_value = target.value if hasattr(target, "value") else str(target)
        allowed = {
            IncidentStatus.NEW.value: [
                IncidentStatus.ACKNOWLEDGED.value,
                IncidentStatus.INVESTIGATING.value,
                IncidentStatus.WAITING.value,
                IncidentStatus.MITIGATED.value,
                IncidentStatus.RESOLVED.value,
            ],
            IncidentStatus.ASSIGNED.value: [IncidentStatus.ACKNOWLEDGED.value, IncidentStatus.INVESTIGATING.value],
            IncidentStatus.ACKNOWLEDGED.value: [
                IncidentStatus.INVESTIGATING.value,
                IncidentStatus.WAITING.value,
                IncidentStatus.MITIGATED.value,
                IncidentStatus.RESOLVED.value,
            ],
            IncidentStatus.INVESTIGATING.value: [
                IncidentStatus.WAITING.value,
                IncidentStatus.MITIGATED.value,
                IncidentStatus.RESOLVED.value,
            ],
            IncidentStatus.MITIGATED.value: [
                IncidentStatus.INVESTIGATING.value,
                IncidentStatus.WAITING.value,
                IncidentStatus.RESOLVED.value,
            ],
            IncidentStatus.WAITING.value: [IncidentStatus.INVESTIGATING.value, IncidentStatus.RESOLVED.value],
            IncidentStatus.REOPENED.value: [IncidentStatus.ACKNOWLEDGED.value, IncidentStatus.INVESTIGATING.value, IncidentStatus.WAITING.value],
            IncidentStatus.FIX_IN_PROGRESS.value: [IncidentStatus.RESOLVED.value],
            IncidentStatus.RESOLVED.value: [IncidentStatus.CLOSED.value, IncidentStatus.REOPENED.value],
            IncidentStatus.CLOSED.value: [],
        }
        return target_value in allowed.get(current_value, [])

    def _lifecycle_timestamp_updates(
        self,
        current: Incident,
        new_status: IncidentStatus | str,
        now: datetime,
    ) -> dict[str, Any]:
        """Set lifecycle timestamps on first transition into each canonical state."""
        status_value = new_status.value if hasattr(new_status, "value") else str(new_status)
        updates: dict[str, Any] = {}
        # Backfill detected_at if missing.
        if not getattr(current, "detected_at", None):
            updates["detected_at"] = getattr(current, "created_at", None) or now

        if status_value == IncidentStatus.ACKNOWLEDGED.value and not getattr(current, "acknowledged_at", None):
            updates["acknowledged_at"] = now
        if status_value == IncidentStatus.INVESTIGATING.value and not getattr(current, "investigating_at", None):
            updates["investigating_at"] = now
        if status_value == IncidentStatus.MITIGATED.value and not getattr(current, "mitigated_at", None):
            updates["mitigated_at"] = now
        if status_value == IncidentStatus.RESOLVED.value and not getattr(current, "resolved_at", None):
            updates["resolved_at"] = now
        if status_value == IncidentStatus.CLOSED.value and not getattr(current, "closed_at", None):
            updates["closed_at"] = now
        if status_value == IncidentStatus.REOPENED.value:
            updates["reopened_at"] = now
            # Reopen clears resolution closure timestamps at store-level; keep here as well.
            updates["resolved_at"] = None
            updates["closed_at"] = None
        return updates

    def _sre_metric_snapshot_updates(self, incident: Incident) -> dict[str, Any]:
        """Persist snapshots used by UI cards. Minutes are rounded down to int."""
        def _mins(a: datetime | None, b: datetime | None) -> Optional[int]:
            if not a or not b:
                return None
            try:
                delta = (b - a).total_seconds() / 60.0
                if delta < 0:
                    return None
                return int(delta)
            except Exception:
                return None

        created_at = getattr(incident, "created_at", None)
        detected_at = getattr(incident, "detected_at", None) or created_at
        acknowledged_at = getattr(incident, "acknowledged_at", None)
        resolved_at = getattr(incident, "resolved_at", None)
        # For now, detection time == created_at by default, so MTTD is 0 unless a separate detected_at is set.
        return {
            "mttd_minutes": _mins(detected_at, created_at) if detected_at and created_at else None,
            "mtta_minutes": _mins(created_at, acknowledged_at),
            "mttr_minutes": _mins(created_at, resolved_at),
        }

    def _build_tags(self, tags: list[str], app_id: str | None, team_id: str, connection_id: str) -> list[str]:
        out = list(tags or [])
        derived = [f"team:{team_id}", f"connection:{connection_id}"]
        if app_id:
            derived.append(f"app:{app_id}")
        for tag in derived:
            if tag not in out:
                out.append(tag)
        return out

    def _priority_from_severity(self, severity: Severity | str) -> Priority:
        return {
            "P1": Priority.CRITICAL,
            "P2": Priority.HIGH,
            "P3": Priority.MEDIUM,
            "P4": Priority.LOW,
        }.get(severity.value if hasattr(severity, "value") else str(severity), Priority.MEDIUM)

    def _impact_from_severity(self, severity: Severity | str) -> Impact:
        return {
            Severity.P1: Impact.BUSINESS,
            Severity.P2: Impact.BUSINESS,
            "P1": Impact.BUSINESS,
            "P2": Impact.BUSINESS,
            Severity.P3: Impact.OPERATIONAL,
            "P3": Impact.OPERATIONAL,
        }.get(severity, Impact.DASHBOARD)

    def _urgency_from_severity(self, severity: Severity | str) -> Urgency:
        return {
            Severity.P1: Urgency.HIGH,
            Severity.P2: Urgency.HIGH,
            "P1": Urgency.HIGH,
            "P2": Urgency.HIGH,
            Severity.P3: Urgency.MEDIUM,
            "P3": Urgency.MEDIUM,
        }.get(severity, Urgency.LOW)

    def _ownership_state(self, *, app: Any | None, resolved_team: Any | None, selected_team: Any | None) -> tuple[str, str, bool, bool]:
        if resolved_team:
            return ("AUTO_ROUTED", f"Automatically routed to {resolved_team.name}. You can still re-route before creation.", True, True)
        if selected_team:
            return ("MANUAL_TEAM_SELECTED", f"Manual team selection will route this incident to {selected_team.name}.", False, True)
        if app:
            return (
                "APPLICATION_SCOPED",
                f"Assign to a member of {getattr(app, 'name', 'this application')}.",
                False,
                False,
            )
        return (
            "UNMAPPED_ASSET",
            "No application mapping for this table. Assign to any eligible user.",
            False,
            False,
        )

    def _title_suggestion(self, *, table_name: str, rule_id: str | None, dq_score: float | None) -> str:
        table_label = table_name.split(".")[-1]
        if rule_id and "not_be_null" in rule_id.lower():
            return f"Null spike detected in {table_label}"
        if dq_score is not None and dq_score < 40:
            return f"Critical data quality degradation in {table_label}"
        return f"Data quality incident detected in {table_label}"

    def _description_template(
        self,
        *,
        datasource: str,
        table_name: str,
        rule_id: str | None,
        dq_score: float | None,
        fail_count_24h: int,
        affected_dashboards: list[str],
        detected_at: datetime,
    ) -> str:
        rule_label = rule_id or "Data quality validation"
        score_text = f"DQ score dropped to {round(float(dq_score), 1)}." if dq_score is not None else "DQ score trend indicates degradation."
        repeat_text = f"{fail_count_24h} failures detected in the last 24 hours." if fail_count_24h else "Failure pattern requires triage."
        dashboard_text = (
            f"Impact: {', '.join(affected_dashboards[:2])} affected."
            if affected_dashboards
            else "Impact: downstream analysis may be affected."
        )
        detected_text = detected_at.astimezone().strftime("%I:%M %p").lstrip("0")
        return f"Rule: {rule_label}\nDetected: {detected_text}\nFailure: {score_text} {repeat_text}\nImpact: {dashboard_text}\nAsset: {datasource}.{table_name}"

    def _escalation_policy(self, severity: Severity | str) -> str:
        key = severity.value if hasattr(severity, "value") else str(severity)
        return {
            "P1": "P1 Immediate Escalation",
            "P2": "Rapid Ops Escalation",
            "P3": "Standard Team Escalation",
            "P4": "Business Hours Queue",
        }.get(key, "Standard Team Escalation")

    def _escalation_queue(self, severity: Severity | str) -> str:
        key = severity.value if hasattr(severity, "value") else str(severity)
        return {
            "P1": "Critical Incidents",
            "P2": "Priority Operations",
            "P3": "Data Reliability Queue",
            "P4": "Observability Backlog",
        }.get(key, "Data Reliability Queue")

    def _available_teams(self, connection_id: str) -> list[TeamRoutingOption]:
        teams = self._teams.list_teams_for_connection(connection_id)
        options = []
        for team in teams:
            metrics = self._team_metrics(team.team_id)
            options.append(
                TeamRoutingOption(
                    team_id=team.team_id,
                    team_name=team.name,
                    member_count=len(team.member_ids or []),
                    open_incidents=metrics["open_incidents"],
                    sla_health=metrics["sla_health"],
                )
            )
        return sorted(options, key=lambda option: option.team_name.lower())

    def _available_assignees_for_app(self, app: Any | None) -> list[UserRoutingOption]:
        if not app:
            return []
        member_ids = set((app.application_member_ids or []) + (app.application_owner_ids or []))
        owners_set = set(app.application_owner_ids or [])
        for user in self.user_store.list_users(caller_role="SUPER_ADMIN"):
            aids = getattr(user, "assigned_application_ids", None) or []
            if app.app_id in aids:
                member_ids.add(user.user_id)
        if not member_ids:
            return []
        users: list[UserRoutingOption] = []
        for user in self.user_store.list_users(caller_role="SUPER_ADMIN"):
            if user.user_id not in member_ids:
                continue
            users.append(
                UserRoutingOption(
                    user_id=user.user_id,
                    username=user.username,
                    name=user.name,
                    email=user.email,
                )
            )
        return sorted(users, key=lambda item: (0 if item.user_id in owners_set else 1, (item.name or item.username).lower()))

    def _available_assignees_all(self, connection_id: str) -> list[UserRoutingOption]:
        """All platform users eligible for manual incident assignment when no application scope."""
        users: list[UserRoutingOption] = []
        for user in self.user_store.list_users(caller_role="SUPER_ADMIN"):
            if getattr(user, "is_active", True) is False:
                continue
            allowed = getattr(user, "allowed_connections", None) or []
            if allowed and "*" not in allowed and connection_id and connection_id not in allowed:
                role = str(getattr(user, "role", "") or "").upper()
                if role not in {"ADMIN", "SUPER_ADMIN"}:
                    continue
            users.append(
                UserRoutingOption(
                    user_id=user.user_id,
                    username=user.username,
                    name=user.name,
                    email=user.email,
                )
            )
        return sorted(users, key=lambda item: (item.name or item.username).lower())

    def list_assignable_users(
        self,
        *,
        connection_id: str,
        app_id: str | None = None,
    ) -> list[UserRoutingOption]:
        if app_id:
            app = self._apps.get_app(app_id)
            if app and app.connection_id == connection_id:
                scoped = self._available_assignees_for_app(app)
                if scoped:
                    return scoped
        return self._available_assignees_all(connection_id)

    def _team_metrics(self, team_id: str) -> dict[str, Any]:
        incidents = self._incidents.list_incidents(team_id=team_id, limit=200)
        active = [incident for incident in incidents if str(incident.status) not in {"RESOLVED", "CLOSED"}]
        breached = [incident for incident in active if str(incident.sla_status) == SLAStatus.BREACHED.value]
        return {
            "open_incidents": len(active),
            "sla_health": SLAStatus.BREACHED if breached else SLAStatus.HEALTHY,
        }

    def _build_note(self, author: str, message: str, timestamp: datetime | None = None) -> IncidentNote:
        ts = timestamp or datetime.now(timezone.utc)
        return IncidentNote(
            note_id=f"note_{int(ts.timestamp() * 1000)}_{abs(hash((author, message))) % 10000}",
            author=author,
            message=message,
            timestamp=ts,
        )


incident_service_v2 = IncidentServiceV2()
