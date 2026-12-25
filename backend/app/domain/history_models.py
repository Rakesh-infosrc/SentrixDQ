from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class HistoryStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    RUNNING = "running"
    SKIPPED = "skipped"


class LaunchType(str, Enum):
    SCHEDULER = "scheduler"
    MANUAL = "manual"


class RuleRunHistoryEntry(BaseModel):
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    rule_id: str
    table_name: str
    connection_id: str | None = None
    run_as: str | None = "system"
    launch_type: LaunchType = LaunchType.MANUAL
    status: HistoryStatus = HistoryStatus.RUNNING
    start_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    end_time: datetime | None = None
    duration_seconds: float | None = None
    rows_checked: int | None = None
    rows_failed: int | None = None
    expectation_type: str | None = None
    threshold_value: str | None = None
    warehouse_type: str | None = None
    error_message: str | None = None
    explanation: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Config:
        use_enum_values = True
