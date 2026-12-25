from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class CorrelationGroup(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    group_id: str
    title: str
    connection_id: str
    status: str = "ACTIVE"  # ACTIVE|RESOLVED|CLOSED
    severity: str = "P3"
    root_cause_candidate: Optional[str] = None

    member_incident_ids: list[str] = Field(default_factory=list)

    created_at: datetime
    updated_at: datetime

