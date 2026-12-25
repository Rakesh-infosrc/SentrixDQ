"""
Enterprise-grade DQ scoring: rule-level, metric-level, severity-level, table-level.
Scores auto-adjust based on the current ACTIVE + enabled rule set only.
"""

from __future__ import annotations

from typing import Any

from app.domain.models import METRIC_GROUPS, RuleConfig
from app.domain.schemas import RuleResult, TableRunResult


# Severity weights for weighted scoring (LOW=1, MEDIUM=3, HIGH=5, CRITICAL=8)
SEVERITY_WEIGHTS = {"LOW": 1, "MEDIUM": 3, "HIGH": 5, "CRITICAL": 8}


def _normalize_metric_group(group: str) -> str:
    """Map rule metric_group to allowed list; unknown -> custom_sql."""
    g = (group or "").strip().lower()
    if g in METRIC_GROUPS:
        return g
    return "custom_sql"


def compute_pass_ratio(rule_result: RuleResult, rule_config: RuleConfig) -> float:
    """
    Compute pass ratio (0..1) from rule result and config.
    - If unexpected_count and total_count available and total_count > 0:
      raw_p = max(0, 1 - unexpected_ratio).
    - Else: PASS -> 1.0, FAIL/ERROR -> 0.0.
    - If rule_config.kwargs has "mostly" = m and m > 0:
      if raw_p >= m: p_effective = 1.0; else p_effective = raw_p / m (capped 0..1).
    """
    raw_p: float
    if not rule_result:
        return 0.0

    if (
        rule_result.unexpected_count is not None
        and rule_result.total_count is not None
        and rule_result.total_count > 0
    ):
        unexpected_ratio = rule_result.unexpected_count / rule_result.total_count
        raw_p = max(0.0, 1.0 - unexpected_ratio)
    else:
        # Support both raw string "PASS" and Enum string "RuleStatus.PASS"
        st = str(getattr(rule_result, "status", "ERROR"))
        raw_p = 1.0 if (st == "PASS" or st.endswith(".PASS")) else 0.0

    kwargs = rule_config.kwargs or {}
    mostly = kwargs.get("mostly")
    if mostly is not None:
        try:
            m = float(mostly)
        except (TypeError, ValueError):
            m = 0.0
        if m > 0:
            if raw_p >= m:
                return 1.0
            return max(0.0, min(1.0, raw_p / m))

    return max(0.0, min(1.0, raw_p))


def compute_rule_score(pass_ratio: float) -> float:
    """Convert pass_ratio (0..1) to rule score (0..100)."""
    return round(100.0 * pass_ratio, 2)


def _effective_weight(rule_config: RuleConfig) -> float:
    """W_i = severity_weight * rule weight."""
    sev = getattr(rule_config.severity, "value", rule_config.severity) if hasattr(rule_config, "severity") else str(rule_config.severity)
    sw = SEVERITY_WEIGHTS.get(sev, 1)
    rw = float(getattr(rule_config, "weight", 1.0) or 1.0)
    return sw * rw


def compute_metric_scores(
    active_rule_execs: list[tuple[RuleConfig, RuleResult]],
) -> dict[str, float]:
    """
    MetricScore(G) = 100 * sum(W_i * p_i) / sum(W_i) per metric group G.
    W_i = severity_weights[severity] * rule_weight.
    Exclude metric groups with no active rules.
    """
    by_group: dict[str, list[tuple[float, float]]] = {}  # group -> [(W_i, p_i), ...]
    for rule_config, rule_result in active_rule_execs:
        if not rule_config or not rule_result:
            continue
        group = _normalize_metric_group(getattr(rule_config, "metric_group", None) or "custom_sql")
        w = _effective_weight(rule_config)
        st = str(rule_result.status)
        p = rule_result.pass_ratio if rule_result.pass_ratio is not None else (1.0 if (st == "PASS" or st.endswith(".PASS")) else 0.0)
        by_group.setdefault(group, []).append((w, p))

    out: dict[str, float] = {}
    for group, pairs in by_group.items():
        total_w = sum(x[0] for x in pairs)
        if total_w <= 0:
            continue
        weighted_sum = sum(w * p for w, p in pairs)
        out[group] = round(100.0 * weighted_sum / total_w, 2)
    return out


def compute_severity_scores(
    active_rule_execs: list[tuple[RuleConfig, RuleResult]],
) -> dict[str, float]:
    """
    SeverityScore(S) = 100 * sum(rule_weight * p_i) / sum(rule_weight) for rules of severity S.
    Return only severities present. Use rule weight (not severity weight) per spec for severity slice.
    """
    by_sev: dict[str, list[tuple[float, float]]] = {}  # severity -> [(rule_weight, p_i), ...]
    for rule_config, rule_result in active_rule_execs:
        sev = getattr(rule_config.severity, "value", rule_config.severity) if hasattr(rule_config, "severity") else str(rule_config.severity)
        rw = float(getattr(rule_config, "weight", 1.0) or 1.0)
        st = str(rule_result.status)
        p = rule_result.pass_ratio if rule_result.pass_ratio is not None else (1.0 if (st == "PASS" or st.endswith(".PASS")) else 0.0)
        by_sev.setdefault(sev, []).append((rw, p))

    out: dict[str, float] = {}
    for sev, pairs in by_sev.items():
        total_w = sum(x[0] for x in pairs)
        if total_w <= 0:
            continue
        weighted_sum = sum(w * p for w, p in pairs)
        out[sev] = round(100.0 * weighted_sum / total_w, 2)
    return out


def compute_table_score(
    active_rule_execs: list[tuple[RuleConfig, RuleResult]],
    mode: str = "rule_weighted",
) -> float:
    """
    - mode="rule_weighted" (default): TableScore = 100 * sum(W_i * p_i) / sum(W_i).
    - mode="metric_balanced": average of metric scores (equal weight per group); exclude empty groups.
    """
    if not active_rule_execs:
        return 100.0

    if mode == "metric_balanced":
        metric_scores = compute_metric_scores(active_rule_execs)
        if not metric_scores:
            return 100.0
        return round(sum(metric_scores.values()) / len(metric_scores), 2)

    # rule_weighted
    total_w = 0.0
    weighted_sum = 0.0
    for rule_config, rule_result in active_rule_execs:
        w = _effective_weight(rule_config)
        st = str(rule_result.status)
        p = rule_result.pass_ratio if rule_result.pass_ratio is not None else (1.0 if (st == "PASS" or st.endswith(".PASS")) else 0.0)
        total_w += w
        weighted_sum += w * p
    if total_w <= 0:
        return 100.0
    return round(100.0 * weighted_sum / total_w, 2)


def compute_denominators(
    active_rule_execs: list[tuple[RuleConfig, RuleResult]],
) -> dict[str, Any]:
    """Return total_weight, total_active_rules, weights_by_severity, rules_by_metric_group."""
    total_weight = sum(_effective_weight(rc) for rc, _ in active_rule_execs)
    weights_by_severity: dict[str, float] = {}
    rules_by_metric_group: dict[str, int] = {}
    for rule_config, _ in active_rule_execs:
        sev = getattr(rule_config.severity, "value", rule_config.severity) if hasattr(rule_config, "severity") else str(rule_config.severity)
        w = _effective_weight(rule_config)
        weights_by_severity[sev] = weights_by_severity.get(sev, 0.0) + w
        group = _normalize_metric_group(getattr(rule_config, "metric_group", None) or "custom_sql")
        rules_by_metric_group[group] = rules_by_metric_group.get(group, 0) + 1

    return {
        "total_weight": round(total_weight, 4),
        "total_active_rules": len(active_rule_execs),
        "weights_by_severity": {k: round(v, 4) for k, v in weights_by_severity.items()},
        "rules_by_metric_group": rules_by_metric_group,
    }


class DQScorer:
    """Convenience wrapper; all logic is in module-level functions."""

    severity_weights = SEVERITY_WEIGHTS
    metric_groups = METRIC_GROUPS

    @staticmethod
    def compute_pass_ratio(rule_result: RuleResult, rule_config: RuleConfig) -> float:
        return compute_pass_ratio(rule_result, rule_config)

    @staticmethod
    def compute_rule_score(pass_ratio: float) -> float:
        return compute_rule_score(pass_ratio)

    @staticmethod
    def compute_metric_scores(active_rule_execs: list[tuple[RuleConfig, RuleResult]]) -> dict[str, float]:
        return compute_metric_scores(active_rule_execs)

    @staticmethod
    def compute_severity_scores(active_rule_execs: list[tuple[RuleConfig, RuleResult]]) -> dict[str, float]:
        return compute_severity_scores(active_rule_execs)

    @staticmethod
    def compute_table_score(
        active_rule_execs: list[tuple[RuleConfig, RuleResult]],
        mode: str = "rule_weighted",
    ) -> float:
        return compute_table_score(active_rule_execs, mode=mode)

    @staticmethod
    def compute_denominators(active_rule_execs: list[tuple[RuleConfig, RuleResult]]) -> dict[str, Any]:
        return compute_denominators(active_rule_execs)


def _is_active_for_scoring(rule_config: RuleConfig) -> bool:
    """Only ACTIVE + enabled rules are included in scoring."""
    status = getattr(rule_config, "lifecycle_status", "ACTIVE")
    enabled = getattr(rule_config, "enabled", True)
    return status == "ACTIVE" and enabled


def score_table_run(
    table_config: Any,
    rule_results: list[RuleResult],
    *,
    mode: str = "rule_weighted",
) -> dict[str, Any]:
    """
    Pure function: given table config and full list of rule results (for all executed rules),
    return the fields to attach to TableRunResult:
    - table_score
    - metric_scores
    - severity_scores
    - score_denominators

    Only rules with lifecycle_status=ACTIVE and enabled=True are included.
    rule_results are matched to table_config.rules by rule_id.
    """
    rules_by_id = {r.rule_id: r for r in table_config.rules}
    active_execs: list[tuple[RuleConfig, RuleResult]] = []
    for rr in rule_results:
        rule_config = rules_by_id.get(rr.rule_id)
        if rule_config is None:
            continue
        if not _is_active_for_scoring(rule_config):
            continue
        active_execs.append((rule_config, rr))

    if not active_execs:
        return {
            "table_score": 100.0,
            "metric_scores": {},
            "severity_scores": {},
            "score_denominators": {
                "total_weight": 0.0,
                "total_active_rules": 0,
                "weights_by_severity": {},
                "rules_by_metric_group": {},
            },
        }

    return {
        "table_score": compute_table_score(active_execs, mode=mode),
        "metric_scores": compute_metric_scores(active_execs),
        "severity_scores": compute_severity_scores(active_execs),
        "score_denominators": compute_denominators(active_execs),
    }
