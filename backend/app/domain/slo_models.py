from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class SLOConfig(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slo_id: str
    name: str
    description: Optional[str] = None
    app_id: str

    # Target percentage for "health" (default 99.5)
    target_pct: float = 99.5
    # Minimum DQ health score used as the current signal in MVP (0-100).
    # Later versions can use BigQuery DQ results directly.
    dq_health_signal_field: str = "health_score"

    window: str = "30d"
    created_at: datetime
    updated_at: datetime


class SLOStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    app_id: str
    slo_id: str
    window: str
    generated_at: datetime

    target_pct: float
    current_pct: float

    error_budget_total: float
    error_budget_burned: float
    error_budget_remaining: float

    slo_state: str  # OK|AT_RISK|EXHAUSTED

