from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.models import DatasourceType


class AnomalyStatus(str, Enum):
    """Status of an anomaly observation."""

    OK = "OK"
    WARN = "WARN"
    ALERT = "ALERT"
    SUPPRESSED = "SUPPRESSED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class ScheduleFrequency(str, Enum):
    """Frequency for anomaly rule execution."""

    EVERY_5_MIN = "every5min"
    EVERY_15_MIN = "every15min"
    EVERY_30_MIN = "every30min"
    HOURLY = "hourly"
    DAILY = "daily"
    CRON = "cron"
    CUSTOM = "custom"


class ScheduleConfig(BaseModel):
    """Configuration for rule execution schedule."""

    frequency: ScheduleFrequency = ScheduleFrequency.DAILY
    time: str | None = None  # HH:MM format for daily
    cron: str | None = None  # standard cron expression


class ThresholdMode(str, Enum):
    """Threshold calculation mode."""

    AUTO = "AUTO"
    MANUAL = "MANUAL"


class SensitivityLevel(str, Enum):
    """Sensitivity levels for threshold calculation."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TrainingDataPolicy(BaseModel):
    """Policy for selecting training data."""

    exclude_anomalies_by_default: bool = True


class TimeRange(BaseModel):
    """A range of time defined by start and end timestamps."""

    start_ts: datetime
    end_ts: datetime


class AnomalyRuleConfig(BaseModel):
    """Configuration for an anomaly detection rule."""

    model_config = {"extra": "forbid"}

    anomaly_rule_id: str
    created_by: str | None = None  # User ownership
    table_name: str  # Logical scope, e.g. "pipeline.metric" or "schema.table"
    datasource: DatasourceType
    connection_id: str | None = None
    schedule: ScheduleConfig | dict[str, Any]
    sql: str  # MUST return single row, single column numeric value
    metric_name: str  # e.g., "orders_volume"

    # Threshold Mode & Manual Overrides
    threshold_mode: ThresholdMode = ThresholdMode.AUTO
    manual_min: float | None = None
    manual_max: float | None = None

    # Training Controls
    training_window_days: int = Field(default=30, ge=1)
    min_required_points: int = Field(default=7, ge=2)
    sensitivity: SensitivityLevel = SensitivityLevel.MEDIUM
    training_data_policy: TrainingDataPolicy = Field(default_factory=TrainingDataPolicy)
    training_exclusions: list[TimeRange] = Field(default_factory=list)
    training_inclusions: list[TimeRange] = Field(default_factory=list)
    allow_mark_as_normal: bool = True

    # Training Metadata (Computed/Cached)
    last_trained_ts: datetime | None = None
    last_threshold_low: float | None = None
    last_threshold_high: float | None = None
    last_model_version: str | None = None

    # Deprecated fields (keeping for compatibility during migration if needed, but making optional)
    expected_min: float | None = None
    expected_max: float | None = None

    soft_margin_pct: float = Field(default=0.02, ge=0.0, le=1.0)  # 2% soft margin
    min_history_days: int = Field(default=7, ge=1)
    day_of_week_baseline: bool = True
    enable_recommendations: bool = True
    enabled: bool = True
    alert_channels: dict[str, Any] = Field(default_factory=dict)  # Future use
    meta: dict[str, Any] = Field(default_factory=dict)

    def model_post_init(self, __context: object) -> None:  # type: ignore[override]
        """Normalize schedule to ScheduleConfig if it's a dict."""
        if isinstance(self.schedule, dict):
            freq = self.schedule.get("frequency", "daily")
            self.schedule = ScheduleConfig(
                frequency=ScheduleFrequency(freq),
                time=self.schedule.get("time"),
                cron=self.schedule.get("cron"),
            )


class FeedbackType(str, Enum):
    """Types of user feedback on observations."""

    MARKED_NORMAL = "MARKED_NORMAL"
    EXCLUDED = "EXCLUDED"


class AnomalyObservation(BaseModel):
    """An observation result from executing an anomaly rule."""

    model_config = {"extra": "forbid"}

    observation_id: UUID
    anomaly_rule_id: str
    datasource: DatasourceType
    metric_name: str
    observed_value: float
    expected_value: float | None = None

    # Thresholds used for this specific observation
    threshold_low: float | None = None
    threshold_high: float | None = None

    status: AnomalyStatus
    reason_code: str  # e.g., "WITHIN_BOUNDS", "SOFT_MARGIN", "SUPPRESSED_BY_HISTORY", "ALERT"
    recommendation_text: str | None = None

    anomaly_score: float | None = None
    is_in_training_set: bool = True
    user_feedback: FeedbackType | None = None

    # Metadata for UI / debugging
    z_score: float | None = None
    deviation_pct: float | None = None
    execution_ts: datetime
    execution_duration_ms: int
    details_json: dict[str, Any] = Field(default_factory=dict)

    # Legacy fields
    expected_min: float | None = None
    expected_max: float | None = None
