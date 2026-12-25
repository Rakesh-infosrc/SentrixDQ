from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class IncidentStatus(str, Enum):
    NEW = "NEW"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    INVESTIGATING = "INVESTIGATING"
    MITIGATED = "MITIGATED"
    WAITING = "WAITING"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    ASSIGNED = "ASSIGNED"
    FIX_IN_PROGRESS = "FIX_IN_PROGRESS"

class Severity(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"

class Priority(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

class Urgency(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

class Impact(str, Enum):
    BUSINESS = "BUSINESS"
    OPERATIONAL = "OPERATIONAL"
    DASHBOARD = "DASHBOARD"

class SLAStatus(str, Enum):
    HEALTHY = "HEALTHY"
    APPROACHING = "APPROACHING"
    BREACHED = "BREACHED"

class ActivityType(str, Enum):
    CREATED = "CREATED"
    ASSIGNMENT = "ASSIGNMENT"
    ASSIGNED_TEAM = "ASSIGNED_TEAM"
    ASSIGNED_USER = "ASSIGNED_USER"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    INVESTIGATING_STARTED = "INVESTIGATING_STARTED"
    MITIGATED = "MITIGATED"
    REASSIGNED = "REASSIGNED"
    SLA_BREACHED = "SLA_BREACHED"
    STATUS_CHANGED = "STATUS_CHANGED"
    COMMENT_ADDED = "COMMENT_ADDED"
    WORK_NOTE_ADDED = "WORK_NOTE_ADDED"
    SEVERITY_CHANGED = "SEVERITY_CHANGED"
    WATCHER_ADDED = "WATCHER_ADDED"
    WATCHER_REMOVED = "WATCHER_REMOVED"
    DUPLICATE_DETECTED = "DUPLICATE_DETECTED"
    VIEWED = "VIEWED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    ESCALATED = "ESCALATED"
    ASSIGNED = "ASSIGNED"
    STATUS_CHANGE = "STATUS_CHANGE"
    COMMENT = "COMMENT"

class IncidentSource(str, Enum):
    RULE_FAILURE = "RULE_FAILURE"
    MANUAL = "MANUAL"
    AI_COPILOT = "AI_COPILOT"

class TimelineEvent(BaseModel):
    type: ActivityType = Field(alias="event_type")
    user: str
    timestamp: datetime
    detail: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, use_enum_values=True)

    @field_validator("type", mode="before")
    @classmethod
    def _coerce_legacy_activity_type(cls, value: Any) -> Any:
        text = str(value or "").upper()
        return {
            "ASSIGNMENT": ActivityType.ASSIGNMENT,
            "ASSIGNED": ActivityType.ASSIGNED,
            "STATUS_CHANGE": ActivityType.STATUS_CHANGE,
            "COMMENT": ActivityType.COMMENT,
        }.get(text, value)

class IncidentParticipant(BaseModel):
    user_id: Optional[str] = None
    username: str
    name: Optional[str] = None
    email: Optional[str] = None

class IncidentNote(BaseModel):
    note_id: str
    author: str
    message: str
    timestamp: datetime

class Incident(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True, use_enum_values=True)

    incident_id: str  # Format: INC-YYYY-XXXX
    connection_id: str
    title: str
    description: Optional[str] = None

    datasource: str
    table_name: str
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    assigned_application_id: Optional[str] = None
    team_id: str
    team_name: str
    assigned_user_id: Optional[str] = None
    assigned_user: Optional[str] = None
    assigned_user_name: Optional[str] = None
    source: IncidentSource = IncidentSource.MANUAL

    execution_id: Optional[str] = None
    rule_id: Optional[str] = None
    failure_source: Optional[str] = None

    severity: Severity = Severity.P3
    priority: Priority = Priority.MEDIUM
    urgency: Urgency = Urgency.MEDIUM
    status: IncidentStatus = IncidentStatus.NEW
    # Internal operational phase (sub-state) without changing the canonical lifecycle status
    phase: Optional[str] = None

    impact: Impact = Impact.OPERATIONAL
    affected_dashboards: list[str] = Field(default_factory=list)
    watchers: list[IncidentParticipant] = Field(default_factory=list)
    comments: list[IncidentNote] = Field(default_factory=list)
    work_notes: list[IncidentNote] = Field(default_factory=list)
    sla_response_deadline: Optional[datetime] = None
    sla_resolution_deadline: Optional[datetime] = None
    escalation_policy: Optional[str] = None
    escalation_queue: Optional[str] = None
    current_sla_health: SLAStatus = SLAStatus.HEALTHY
    sla_status: SLAStatus = SLAStatus.HEALTHY

    creator: Optional[str] = "SYSTEM"
    created_by: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    last_activity_summary: Optional[str] = None

    created_at: datetime
    updated_at: datetime
    detected_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None
    investigating_at: Optional[datetime] = None
    mitigated_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    reopened_at: Optional[datetime] = None

    # SRE metric snapshots (minutes). These are derived from timeline/timestamps.
    mttd_minutes: Optional[int] = None
    mtta_minutes: Optional[int] = None
    mttr_minutes: Optional[int] = None

    # Incident intelligence / noise reduction fields
    correlation_group_id: Optional[str] = None
    dedupe_key: Optional[str] = None
    cooldown_until: Optional[datetime] = None
    is_flapping: bool = False

    # Risk / AI prioritization (nullable until engines are enabled)
    business_impact_score: Optional[float] = None
    ai_priority_score: Optional[float] = None

    activity_timeline: list[TimelineEvent] = Field(default_factory=list)
    fix_explanation: Optional[str] = None

    @property
    def assignee(self) -> Optional[str]:
        return self.assigned_user

    @property
    def assigned_team(self) -> Optional[str]:
        return self.team_id

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("team_id") and out.get("assigned_team"):
            out["team_id"] = out.get("assigned_team")
        if not out.get("team_id"):
            out["team_id"] = "UNASSIGNED"
        if not out.get("team_name"):
            out["team_name"] = out.get("assigned_team_name") or out.get("team_id") or "Unassigned"
        if not out.get("assigned_user") and out.get("assignee"):
            out["assigned_user"] = out.get("assignee")
        if not out.get("assigned_user_name") and out.get("assigned_user"):
            out["assigned_user_name"] = out.get("assigned_user")
        if not out.get("created_by") and out.get("creator"):
            out["created_by"] = out.get("creator")
        if "timeline" in out and not out.get("activity_timeline"):
            out["activity_timeline"] = out.get("timeline") or []
        if out.get("sla_deadline") and not out.get("sla_resolution_deadline"):
            out["sla_resolution_deadline"] = out.get("sla_deadline")
        if not out.get("current_sla_health") and out.get("sla_status"):
            out["current_sla_health"] = out.get("sla_status")
        if not out.get("detected_at") and out.get("created_at"):
            # Backfill: treat creation as detection if no explicit detected_at is present.
            out["detected_at"] = out.get("created_at")
        out.setdefault("affected_dashboards", [])
        out.setdefault("watchers", [])
        out.setdefault("comments", [])
        out.setdefault("work_notes", [])
        out.setdefault("activity_timeline", [])
        out.setdefault("is_flapping", False)
        return out

    @field_validator("connection_id")
    @classmethod
    def _connection_required(cls, value: str) -> str:
        s = (value or "").strip()
        if not s:
            raise ValueError("connection_id is required for incidents.")
        return s

    @field_validator("priority", mode="before")
    @classmethod
    def _priority_to_enum(cls, value: Any) -> Priority:
        if isinstance(value, Priority):
            return value
        if isinstance(value, int):
            return {1: Priority.CRITICAL, 2: Priority.HIGH, 3: Priority.MEDIUM, 4: Priority.LOW}.get(value, Priority.MEDIUM)
        text = str(value or "").upper()
        return {
            "URGENT": Priority.CRITICAL,
            "CRITICAL": Priority.CRITICAL,
            "HIGH": Priority.HIGH,
            "MEDIUM": Priority.MEDIUM,
            "LOW": Priority.LOW,
            "P1": Priority.CRITICAL,
            "P2": Priority.HIGH,
            "P3": Priority.MEDIUM,
            "P4": Priority.LOW,
        }.get(text, Priority.MEDIUM)

    @field_validator("urgency", mode="before")
    @classmethod
    def _urgency_to_enum(cls, value: Any) -> Urgency:
        if isinstance(value, Urgency):
            return value
        return {"HIGH": Urgency.HIGH, "MEDIUM": Urgency.MEDIUM, "LOW": Urgency.LOW}.get(str(value or "").upper(), Urgency.MEDIUM)

    @field_validator("impact", mode="before")
    @classmethod
    def _impact_to_enum(cls, value: Any) -> Impact:
        if isinstance(value, Impact):
            return value
        text = str(value or "").upper()
        return {
            "HIGH": Impact.BUSINESS,
            "MEDIUM": Impact.OPERATIONAL,
            "LOW": Impact.DASHBOARD,
            "BUSINESS": Impact.BUSINESS,
            "OPERATIONAL": Impact.OPERATIONAL,
            "DASHBOARD": Impact.DASHBOARD,
        }.get(text, Impact.OPERATIONAL)

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_legacy_status(cls, value: Any) -> Any:
        text = str(value or "").upper()
        return {
            "OPEN": IncidentStatus.NEW,
            "IN_PROGRESS": IncidentStatus.INVESTIGATING,
            "SLA_BREACHED": IncidentStatus.INVESTIGATING,
            "FIX_IN_PROGRESS": IncidentStatus.INVESTIGATING,
            "ASSIGNED": IncidentStatus.ACKNOWLEDGED,
            "MITIGATED": IncidentStatus.MITIGATED,
        }.get(text, value)

class IncidentCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, use_enum_values=True)

    title: str
    description: Optional[str] = None
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    table_name: str
    datasource: str
    connection_id: str
    team_id: Optional[str] = None
    team_name: Optional[str] = None
    assigned_user_id: Optional[str] = None
    assigned_user: Optional[str] = None
    assigned_user_name: Optional[str] = None
    source: IncidentSource = IncidentSource.MANUAL
    execution_id: Optional[str] = None
    rule_id: Optional[str] = None
    failure_source: Optional[str] = None
    severity: Severity = Severity.P3
    priority: Priority = Priority.MEDIUM
    urgency: Urgency = Urgency.MEDIUM
    impact: Impact = Impact.OPERATIONAL
    affected_dashboards: list[str] = Field(default_factory=list)
    watchers: list[IncidentParticipant] = Field(default_factory=list)
    allow_duplicate: bool = False
    assignee: Optional[str] = None
    assigned_team: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    comment: Optional[str] = None
    work_note: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("team_id") and out.get("assigned_team"):
            out["team_id"] = out.get("assigned_team")
        if not out.get("assigned_user") and out.get("assignee"):
            out["assigned_user"] = out.get("assignee")
        if not out.get("assigned_user_name") and out.get("assigned_user"):
            out["assigned_user_name"] = out.get("assigned_user")
        return out

    @field_validator("connection_id")
    @classmethod
    def _connection_required(cls, value: str) -> str:
        s = (value or "").strip()
        if not s:
            raise ValueError("connection_id is required for incidents.")
        return s

    @field_validator("priority", mode="before")
    @classmethod
    def _priority_to_enum(cls, value: Any) -> Priority:
        if isinstance(value, Priority):
            return value
        if isinstance(value, int):
            return {1: Priority.CRITICAL, 2: Priority.HIGH, 3: Priority.MEDIUM, 4: Priority.LOW}.get(value, Priority.MEDIUM)
        text = str(value or "").upper()
        return {
            "URGENT": Priority.CRITICAL,
            "CRITICAL": Priority.CRITICAL,
            "HIGH": Priority.HIGH,
            "MEDIUM": Priority.MEDIUM,
            "LOW": Priority.LOW,
            "P1": Priority.CRITICAL,
            "P2": Priority.HIGH,
            "P3": Priority.MEDIUM,
            "P4": Priority.LOW,
        }.get(text, Priority.MEDIUM)

class IncidentUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, use_enum_values=True)

    status: Optional[IncidentStatus] = None
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    assigned_user_id: Optional[str] = None
    assigned_user: Optional[str] = None
    assigned_user_name: Optional[str] = None
    team_id: Optional[str] = None
    team_name: Optional[str] = None
    assignee: Optional[str] = None
    assigned_team: Optional[str] = None
    fix_explanation: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    severity: Optional[Severity] = None
    priority: Optional[Priority] = None
    urgency: Optional[Urgency] = None
    impact: Optional[Impact] = None
    affected_dashboards: Optional[list[str]] = None
    tags: Optional[list[str]] = None
    watchers: Optional[list[IncidentParticipant]] = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("team_id") and out.get("assigned_team"):
            out["team_id"] = out.get("assigned_team")
        if not out.get("assigned_user") and out.get("assignee"):
            out["assigned_user"] = out.get("assignee")
        if not out.get("assigned_user_name") and out.get("assigned_user"):
            out["assigned_user_name"] = out.get("assigned_user")
        return out

    @field_validator("priority", mode="before")
    @classmethod
    def _priority_to_enum(cls, value: Any) -> Priority | None:
        if value is None or isinstance(value, Priority):
            return value
        if isinstance(value, int):
            return {1: Priority.CRITICAL, 2: Priority.HIGH, 3: Priority.MEDIUM, 4: Priority.LOW}.get(value, Priority.MEDIUM)
        text = str(value or "").upper()
        return {
            "URGENT": Priority.CRITICAL,
            "CRITICAL": Priority.CRITICAL,
            "HIGH": Priority.HIGH,
            "MEDIUM": Priority.MEDIUM,
            "LOW": Priority.LOW,
            "P1": Priority.CRITICAL,
            "P2": Priority.HIGH,
            "P3": Priority.MEDIUM,
            "P4": Priority.LOW,
        }.get(text, Priority.MEDIUM)

    @field_validator("urgency", mode="before")
    @classmethod
    def _urgency_to_enum(cls, value: Any) -> Urgency | None:
        if value is None or isinstance(value, Urgency):
            return value
        return {"HIGH": Urgency.HIGH, "MEDIUM": Urgency.MEDIUM, "LOW": Urgency.LOW}.get(str(value or "").upper(), Urgency.MEDIUM)

    @field_validator("impact", mode="before")
    @classmethod
    def _impact_to_enum(cls, value: Any) -> Impact | None:
        if value is None or isinstance(value, Impact):
            return value
        text = str(value or "").upper()
        return {
            "HIGH": Impact.BUSINESS,
            "MEDIUM": Impact.OPERATIONAL,
            "LOW": Impact.DASHBOARD,
            "BUSINESS": Impact.BUSINESS,
            "OPERATIONAL": Impact.OPERATIONAL,
            "DASHBOARD": Impact.DASHBOARD,
        }.get(text, Impact.OPERATIONAL)

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_legacy_status(cls, value: Any) -> Any:
        if value is None:
            return value
        text = str(value or "").upper()
        return {
            "OPEN": IncidentStatus.NEW,
            "IN_PROGRESS": IncidentStatus.INVESTIGATING,
            "SLA_BREACHED": IncidentStatus.INVESTIGATING,
            "FIX_IN_PROGRESS": IncidentStatus.INVESTIGATING,
            "ASSIGNED": IncidentStatus.ACKNOWLEDGED,
        }.get(text, value)

class IncidentAssignRequest(BaseModel):
    team_id: Optional[str] = None
    assigned_user_id: Optional[str] = None
    assigned_user: Optional[str] = None

class IncidentStatusRequest(BaseModel):
    status: IncidentStatus

class IncidentCommentRequest(BaseModel):
    comment: str = Field(..., min_length=1)

class IncidentWorkNoteRequest(BaseModel):
    note: str = Field(..., min_length=1)

class IncidentPreviewRequest(BaseModel):
    connection_id: str
    datasource: str
    table_name: str
    app_id: Optional[str] = None
    execution_id: Optional[str] = None
    rule_id: Optional[str] = None
    failure_source: Optional[str] = None
    dq_score: Optional[float] = None
    risk_score: Optional[float] = None
    fail_count_24h: Optional[int] = None
    team_id: Optional[str] = None
    severity_override: Optional[Severity] = None
    watchers: list[str] = Field(default_factory=list)

class TeamRoutingOption(BaseModel):
    team_id: str
    team_name: str
    member_count: int = 0
    open_incidents: int = 0
    sla_health: SLAStatus = SLAStatus.HEALTHY

class UserRoutingOption(BaseModel):
    user_id: str
    username: str
    name: Optional[str] = None
    email: Optional[str] = None

class IncidentPreview(BaseModel):
    connection_id: str
    datasource: str
    table_name: str
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    team_id: Optional[str] = None
    team_name: Optional[str] = None
    ownership_status: str = "MANUAL_TEAM_REQUIRED"
    ownership_message: str
    team_auto_assigned: bool = False
    allow_manual_team_selection: bool = True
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
    risk_score: float
    dq_score: Optional[float] = None
    fail_count_24h: int = 0
    affected_dashboards: list[str] = []
    affected_assets: list[str] = []
    duplicate_incident: Optional[Incident] = None
    available_teams: list[TeamRoutingOption] = []
    available_assignees: list[UserRoutingOption] = []
    detected_at: datetime
    severity_auto_detected: bool = True
    severity_override_allowed: bool = False
    title_suggestion: str
    description_template: str
