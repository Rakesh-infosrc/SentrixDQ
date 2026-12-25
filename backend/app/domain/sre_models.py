from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class SREMetricsRollup(BaseModel):
    """Windowed rollups for incident response KPIs."""

    model_config = ConfigDict(from_attributes=True)

    scope: str  # global|connection|team|app
    scope_id: Optional[str] = None
    window: str  # 24h|7d|30d
    generated_at: datetime

    incident_count: int = 0
    avg_mttd_minutes: float = 0.0
    avg_mtta_minutes: float = 0.0
    avg_mttr_minutes: float = 0.0

    sla_compliance_pct: float = 100.0
    breached_count: int = 0

