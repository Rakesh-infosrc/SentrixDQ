from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.anomaly_models import AnomalyRuleConfig, AnomalyStatus
from app.domain.models import DatasourceType


class AnomalyRuleCreate(BaseModel):
    """Request schema for creating an anomaly rule."""

    table_name: str
    datasource: DatasourceType
    connection_id: str | None = None
    schedule: dict[str, str | None]  # frequency, time, cron
    sql: str
    metric_name: str

    # Threshold Mode & Manual Overrides
    threshold_mode: str = "AUTO"  # "AUTO" | "MANUAL"
    manual_min: float | None = None
    manual_max: float | None = None

    # Training Controls
    training_window_days: int = 30
    min_required_points: int = 14
    sensitivity: str = "MEDIUM"  # "LOW" | "MEDIUM" | "HIGH"
    exclude_anomalies_by_default: bool = True
    allow_mark_as_normal: bool = True

    # Legacy fields (optional)
    expected_min: float | None = None
    expected_max: float | None = None

    soft_margin_pct: float = Field(default=0.02, ge=0.0, le=1.0)
    min_history_days: int = Field(default=7, ge=1)
    day_of_week_baseline: bool = True
    enable_recommendations: bool = True
    enabled: bool = True
    alert_channels: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


class AnomalyRuleUpdate(BaseModel):
    """Request schema for updating an anomaly rule."""

    table_name: str | None = None
    datasource: DatasourceType | None = None
    connection_id: str | None = None
    schedule: dict[str, str | None] | None = None
    sql: str | None = None
    metric_name: str | None = None

    # Threshold Mode
    threshold_mode: str | None = None
    manual_min: float | None = None
    manual_max: float | None = None

    # Training Controls
    training_window_days: int | None = None
    min_required_points: int | None = None
    sensitivity: str | None = None
    exclude_anomalies_by_default: bool | None = None
    allow_mark_as_normal: bool | None = None

    expected_min: float | None = None
    expected_max: float | None = None
    soft_margin_pct: float | None = None
    min_history_days: int | None = None
    day_of_week_baseline: bool | None = None
    enable_recommendations: bool | None = None
    enabled: bool | None = None
    alert_channels: dict[str, Any] | None = None
    meta: dict[str, Any] | None = None


class AnomalyRuleResponse(BaseModel):
    """Response schema for an anomaly rule."""

    anomaly_rule_id: str
    table_name: str
    datasource: DatasourceType
    connection_id: str | None = None
    schedule: dict[str, str | None]
    sql: str
    metric_name: str

    threshold_mode: str
    manual_min: float | None = None
    manual_max: float | None = None

    training_window_days: int
    min_required_points: int
    sensitivity: str
    exclude_anomalies_by_default: bool
    allow_mark_as_normal: bool

    last_trained_ts: datetime | None = None
    last_threshold_low: float | None = None
    last_threshold_high: float | None = None

    expected_min: float | None = None
    expected_max: float | None = None
    soft_margin_pct: float
    min_history_days: int
    day_of_week_baseline: bool
    enable_recommendations: bool
    enabled: bool
    alert_channels: dict[str, Any]
    meta: dict[str, Any]
    created_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    is_editable: bool = True


class AnomalyObservationResponse(BaseModel):
    """Response schema for an anomaly observation."""

    observation_id: UUID
    anomaly_rule_id: str
    datasource: DatasourceType
    metric_name: str
    observed_value: float
    expected_value: float | None = None

    threshold_low: float | None
    threshold_high: float | None

    status: AnomalyStatus
    reason_code: str
    recommendation_text: str | None

    anomaly_score: float | None
    is_in_training_set: bool
    user_feedback: str | None

    z_score: float | None
    deviation_pct: float | None
    execution_ts: datetime
    execution_duration_ms: int
    details_json: dict[str, Any] = Field(default_factory=dict)


class AnomalyThresholdResponse(BaseModel):
    """Response schema for current thresholds and training metadata."""

    threshold_low: float | None
    threshold_high: float | None
    last_trained_ts: datetime | None
    sensitivity: str
    model_meta: dict[str, Any]


class AnomalyExclusionRequest(BaseModel):
    """Request schema for adding/removing training exclusions."""

    start_ts: datetime
    end_ts: datetime
    action: str  # "ADD" | "REMOVE"


class TrainingPoint(BaseModel):
    """A point in the training preview."""

    ts: datetime
    value: float
    is_included: bool
    reason: str | None = None


class AnomalyTrainingPreviewResponse(BaseModel):
    """Response schema for training preview."""

    points: list[TrainingPoint]
    training_window_days: int
    min_required_points: int


class AnomalyObservationSeries(BaseModel):
    """Chart-ready series data for observations."""

    ts: str  # ISO format string for easier JSON serialization
    observed_value: float
    expected_value: float | None = None
    threshold_low: float | None = None
    threshold_high: float | None = None
    status: AnomalyStatus
    anomaly_score: float | None = None
    is_in_training_set: bool = True
    deviation_pct: float | None
    reason_code: str | None = None


class AnomalyTestResponse(BaseModel):
    """Response schema for testing an anomaly rule."""

    observed_value: float
    status: AnomalyStatus
    reason_code: str
    recommendation_text: str | None
    z_score: float | None
    deviation_pct: float | None
    details_json: dict[str, Any] = Field(default_factory=dict)


class AnomalyRuleSummary(BaseModel):
    """Summary for a single anomaly rule (for Observations tab and dashboard)."""

    anomaly_rule_id: str
    metric_name: str
    table_name: str
    datasource: str
    latest_status: str | None = None
    latest_ts: datetime | None = None
    latest_observed_value: float | None = None


class AnomalyDashboardSummary(BaseModel):
    """Summary for anomaly dashboard."""

    active_alerts_count: int
    last_24h_alerts: list[AnomalyObservationResponse]
    rules_summary: list[AnomalyRuleSummary]
