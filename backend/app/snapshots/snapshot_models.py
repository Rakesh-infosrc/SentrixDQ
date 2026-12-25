"""
Structured provenance for precomputed drilldown / lineage / orchestration snapshots.

Embed as a top-level map in Firestore docs (``provenance``) or Redis sidecar JSON.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FreshnessStatus(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    REFRESHING = "refreshing"
    MISSING = "missing"
    ERROR = "error"


class DrilldownSnapshotProvenance(BaseModel):
    """Versioning + lineage for asset governance drilldown snapshots."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_run_id: str | None = Field(default=None, description="DQ execution id or worker job id")
    freshness_status: FreshnessStatus = Field(default=FreshnessStatus.FRESH)
    lineage_version: int = Field(default=1, ge=1)
    orchestration_version: int = Field(default=1, ge=1)
    snapshot_schema_version: int = Field(default=1, ge=1)

    def to_firestore_map(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_doc(cls, data: dict[str, Any] | None) -> DrilldownSnapshotProvenance | None:
        if not data or not isinstance(data, dict):
            return None
        raw = dict(data)
        if isinstance(raw.get("generated_at"), str):
            raw["generated_at"] = datetime.fromisoformat(raw["generated_at"].replace("Z", "+00:00"))
        try:
            return cls.model_validate(raw)
        except Exception:
            return None
