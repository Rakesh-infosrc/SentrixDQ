"""
Pure freshness / refresh-urgency scoring (no I/O).

``freshness_score`` is **staleness urgency** in 0–100 (higher = more important to refresh soon).
``refresh_priority`` is 1 (urgent) .. 3 (low), derived monotonically from that score.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class Criticality(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _norm_ratio(n: float | None, *, cap: float = 1.0) -> float:
    if n is None or n < 0:
        return 0.0
    return _clamp(float(n), 0.0, cap)


def _criticality_boost(c: Criticality | str | None) -> float:
    if c is None:
        return 5.0
    if isinstance(c, Criticality):
        label = c.value
    else:
        label = str(c).strip().upper() or "MEDIUM"
    if label == Criticality.HIGH.value:
        return 18.0
    if label == Criticality.LOW.value:
        return 0.0
    return 5.0


def _reason_boost(last_refresh_reason: str | None) -> float:
    if not last_refresh_reason:
        return 0.0
    r = str(last_refresh_reason).strip().lower()
    if r in ("error", "failed", "failure"):
        return 15.0
    if r == "stale":
        return 8.0
    if r == "miss":
        return 5.0
    if r in ("delta", "materialized", "ok", "success"):
        return 0.0
    return 3.0


@dataclass(frozen=True)
class FreshnessScoreInputs:
    snapshot_age_seconds: float
    sla_minutes: float
    criticality: Criticality | str | None = Criticality.MEDIUM
    recent_stale_frequency: float | None = None
    """0..1 normalized recent stale rate (caller-supplied telemetry)."""
    recent_refresh_failures: float | None = None
    """0..1 normalized failure rate."""
    last_refresh_reason: str | None = None


def refresh_priority_from_score(freshness_score: int) -> int:
    """Bounded priority: 1 urgent, 2 normal, 3 low."""
    s = int(max(0, min(100, freshness_score)))
    if s >= 72:
        return 1
    if s >= 38:
        return 2
    return 3


def compute_freshness_score(inputs: FreshnessScoreInputs) -> int:
    """
    Monotonic urgency in 0..100.

    SLA age ratio dominates (up to ~68 pts), then criticality, stale/failure hints, reason.
    """
    sla_sec = max(60.0, float(inputs.sla_minutes) * 60.0)
    ratio = _clamp(float(inputs.snapshot_age_seconds) / sla_sec, 0.0, 1.5)
    # Dominant term: full weight by the time we hit the SLA window; extra headroom up to 1.5x.
    sla_component = 68.0 * _clamp(ratio / 1.0, 0.0, 1.0) + 12.0 * _clamp((ratio - 1.0) / 0.5, 0.0, 1.0)

    crit = _criticality_boost(inputs.criticality)
    stale_f = 10.0 * _norm_ratio(inputs.recent_stale_frequency, cap=1.0)
    fail_f = 12.0 * _norm_ratio(inputs.recent_refresh_failures, cap=1.0)
    reason_b = _reason_boost(inputs.last_refresh_reason)

    raw = sla_component + crit * 0.35 + stale_f + fail_f + reason_b
    return int(round(_clamp(raw, 0.0, 100.0)))


def compute_freshness_fields(
    inputs: FreshnessScoreInputs,
    *,
    last_refresh_reason: str | None = None,
    include_last_refresh_reason: bool = True,
) -> dict[str, Any]:
    """
    Build additive snapshot metadata fields (Firestore top-level or API ``freshness`` block).

    ``last_refresh_reason`` parameter overrides ``inputs.last_refresh_reason`` for the emitted field.
    When ``include_last_refresh_reason`` is false, the key is omitted (evaluator metadata-only writes).
    """
    score = compute_freshness_score(inputs)
    prio = refresh_priority_from_score(score)
    reason_out = last_refresh_reason if last_refresh_reason is not None else inputs.last_refresh_reason
    crit_val = (
        inputs.criticality.value
        if isinstance(inputs.criticality, Criticality)
        else (str(inputs.criticality).strip().upper() or "MEDIUM")
    )
    out: dict[str, Any] = {
        "freshness_score": score,
        "refresh_priority": prio,
        "criticality": crit_val,
        "sla_minutes": int(max(1, round(float(inputs.sla_minutes)))),
        "snapshot_age_seconds": int(max(0, round(float(inputs.snapshot_age_seconds)))),
    }
    if include_last_refresh_reason and reason_out is not None:
        out["last_refresh_reason"] = str(reason_out)
    return out


def parse_criticality(raw: Any) -> Criticality:
    if raw is None:
        return Criticality.MEDIUM
    s = str(raw).strip().upper()
    if s in (Criticality.HIGH.value, Criticality.MEDIUM.value, Criticality.LOW.value):
        return Criticality(s)
    return Criticality.MEDIUM
