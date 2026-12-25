"""
Deterministic bounded warmup scoring (no I/O).

Inputs are normalized scalars supplied by callers (telemetry aggregates, freshness hints).
Output drives Pub/Sub priority and bounded ``warmup_reason`` labels for metrics only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

WarmupReason = Literal[
    "critical_hot_asset",
    "high_stale_pressure",
    "incident_driven",
    "view_hotspot",
    "lineage_hot",
    "dashboard_critical",
    "cache_miss_spike",
    "default",
]


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass(frozen=True)
class WarmupScoreInputs:
    freshness_score: float | None = None
    """0–100 urgency from snapshot intelligence (optional)."""
    refresh_priority: int | None = None
    """1 urgent .. 3 low."""
    stale_frequency: float | None = None
    """0..1 normalized recent stale rate."""
    incident_severity: float | None = None
    """0..1 normalized severity rank."""
    view_score: float | None = None
    """0..1 normalized view frequency."""
    lineage_hot_score: float | None = None
    """0..1 hot lineage graph signal."""
    dashboard_critical: float | None = None
    """0..1 dashboard widget criticality."""
    cache_miss_rate: float | None = None
    """0..1 recent cache miss rate."""


def _nz(v: float | None) -> float:
    if v is None or v < 0:
        return 0.0
    return float(v)


def compute_warmup_score(inputs: WarmupScoreInputs) -> int:
    """
    Bounded 0–100 warmup priority score (higher = more valuable to warm).
    Deterministic and monotonic in non-decreasing inputs.
    """
    fs = _nz(inputs.freshness_score)
    rp = int(inputs.refresh_priority or 3)
    rp_term = (4 - _clamp(rp, 1, 3)) * 12.0
    stale = 18.0 * _clamp(_nz(inputs.stale_frequency), 0.0, 1.0)
    inc = 16.0 * _clamp(_nz(inputs.incident_severity), 0.0, 1.0)
    view = 12.0 * _clamp(_nz(inputs.view_score), 0.0, 1.0)
    lin = 10.0 * _clamp(_nz(inputs.lineage_hot_score), 0.0, 1.0)
    dash = 14.0 * _clamp(_nz(inputs.dashboard_critical), 0.0, 1.0)
    miss = 10.0 * _clamp(_nz(inputs.cache_miss_rate), 0.0, 1.0)
    raw = 0.35 * fs + rp_term + stale + inc + view + lin + dash + miss
    return int(round(_clamp(raw, 0.0, 100.0)))


def warmup_priority_from_score(score: int) -> int:
    s = int(max(0, min(100, score)))
    if s >= 78:
        return 1
    if s >= 45:
        return 2
    return 3


def classify_warmup_reason(inputs: WarmupScoreInputs, score: int) -> WarmupReason:
    if _nz(inputs.incident_severity) >= 0.55:
        return "incident_driven"
    if _nz(inputs.dashboard_critical) >= 0.6:
        return "dashboard_critical"
    if _nz(inputs.lineage_hot_score) >= 0.55:
        return "lineage_hot"
    if _nz(inputs.view_score) >= 0.6:
        return "view_hotspot"
    if _nz(inputs.cache_miss_rate) >= 0.45:
        return "cache_miss_spike"
    if _nz(inputs.stale_frequency) >= 0.45 or _nz(inputs.freshness_score) >= 70:
        return "high_stale_pressure"
    if score >= 72:
        return "critical_hot_asset"
    return "default"


def build_warmup_decision(inputs: WarmupScoreInputs) -> dict[str, Any]:
    score = compute_warmup_score(inputs)
    prio = warmup_priority_from_score(score)
    reason = classify_warmup_reason(inputs, score)
    return {"warmup_score": score, "priority": prio, "reason": reason}


def top_k_by_score(items: list[tuple[Any, WarmupScoreInputs]], k: int) -> list[tuple[Any, dict[str, Any]]]:
    """Return up to *k* items with highest warmup_score (stable sort by input order on ties)."""
    kk = max(0, min(int(k), 500))
    enriched: list[tuple[float, int, int, Any, dict[str, Any]]] = []
    for idx, (token, inp) in enumerate(items):
        d = build_warmup_decision(inp)
        enriched.append((-float(d["warmup_score"]), idx, -int(d["priority"]), token, d))
    enriched.sort()
    return [(t, d) for _, _, _, t, d in enriched[:kk]]
