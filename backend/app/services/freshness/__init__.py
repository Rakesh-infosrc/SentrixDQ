"""Snapshot freshness scoring and API merge helpers (additive, feature-flagged)."""

from app.services.freshness.freshness_scoring import (
    Criticality,
    FreshnessScoreInputs,
    compute_freshness_fields,
    refresh_priority_from_score,
)
from app.services.freshness.freshness_service import merge_freshness_into_meta, snapshot_age_seconds_from_envelope

__all__ = [
    "Criticality",
    "FreshnessScoreInputs",
    "compute_freshness_fields",
    "refresh_priority_from_score",
    "merge_freshness_into_meta",
    "snapshot_age_seconds_from_envelope",
]
