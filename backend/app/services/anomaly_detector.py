from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import get_settings
from app.services.platform.store_factory import get_anomaly_store, get_results_store


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _stdev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    var = sum((v - m) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(var)


def _z_score(current: float, baseline: list[float]) -> float | None:
    if len(baseline) < 2:
        return None
    sd = _stdev(baseline)
    if sd <= 0:
        return 0.0
    return (current - _mean(baseline)) / sd


def _extract_null_ratio_from_rule_details(details: dict[str, Any]) -> float | None:
    """
    Best-effort extraction of a "null ratio" from GE result details.

    - For `expect_column_values_to_not_be_null`: null_ratio = unexpected_count / element_count
    - For `expect_column_proportion_of_non_null_values_to_be_between`: null_ratio = 1 - observed_value
    """

    exp_cfg = details.get("expectation_config")
    exp_type = exp_cfg.get("expectation_type") if isinstance(exp_cfg, dict) else None
    result = details.get("result")
    if not isinstance(result, dict) or not isinstance(exp_type, str):
        return None

    if exp_type == "expect_column_values_to_not_be_null":
        unexpected = result.get("unexpected_count")
        total = result.get("element_count")
        try:
            if unexpected is None or total in (None, 0):
                return None
            return float(unexpected) / float(total)
        except Exception:
            return None

    if exp_type == "expect_column_proportion_of_non_null_values_to_be_between":
        observed = result.get("observed_value")
        try:
            if observed is None:
                return None
            return max(0.0, min(1.0, 1.0 - float(observed)))
        except Exception:
            return None

    return None


@dataclass(frozen=True)
class RunMetrics:
    execution_id: str
    ts: datetime
    dq_score: float
    rule_fail_count: float
    row_count: float | None
    null_ratio: float | None


def _metrics_for_execution_s3(
    *, env: str, datasource: str, table_name: str, execution_id: str, execution_ts: datetime, dq_score: float
) -> RunMetrics:
    """
    Compute metrics for one execution using S3 rule results (best-effort).
    """

    if execution_ts.tzinfo is None:
        execution_ts = execution_ts.replace(tzinfo=timezone.utc)

    fail_count = 0
    row_count: int | None = None
    null_ratios: list[float] = []

    rules = get_results_store().read_rule_results_for_execution(
        env=env,
        datasource=datasource,
        table_name=table_name,
        execution_ts=execution_ts,
        execution_id=execution_id,
    )
    for rr in rules:
        status = rr.get("status")
        if status in ("FAIL", "ERROR"):
            fail_count += 1

        tc = rr.get("total_count")
        try:
            if tc is not None:
                tc_int = int(tc)
                row_count = tc_int if row_count is None else max(row_count, tc_int)
        except Exception:
            pass

        details_json = rr.get("details_json")
        details = {}
        if isinstance(details_json, str) and details_json:
            try:
                parsed = json.loads(details_json)
                if isinstance(parsed, dict):
                    details = parsed
            except Exception:
                details = {}
        nr = _extract_null_ratio_from_rule_details(details)
        if nr is not None:
            null_ratios.append(nr)

    return RunMetrics(
        execution_id=execution_id,
        ts=execution_ts,
        dq_score=float(dq_score),
        rule_fail_count=float(fail_count),
        row_count=float(row_count) if row_count is not None else None,
        null_ratio=max(null_ratios) if null_ratios else None,
    )


def _severity(metric: str, z: float | None, *, score_drop: float | None = None) -> str:
    # Simple severity mapping.
    if score_drop is not None and score_drop >= 25:
        return "HIGH"
    if z is not None and abs(z) >= 5:
        return "HIGH"
    if score_drop is not None:
        return "MEDIUM"
    return "MEDIUM" if z is not None and abs(z) > 3 else "LOW"


def _is_anomaly(metric: str, current: float, baseline: list[float]) -> tuple[bool, float | None, dict[str, Any]]:
    settings = get_settings()
    z = _z_score(current, baseline)

    details: dict[str, Any] = {
        "baseline_n": len(baseline),
        "baseline_mean": _mean(baseline) if baseline else None,
        "baseline_stdev": _stdev(baseline) if baseline else None,
    }

    # Generic z-score rule
    if z is not None and abs(z) > 3:
        details["rule"] = "z_score"
        return True, z, details

    # Special-case dq_score: detect drop vs baseline mean
    if metric == "dq_score" and baseline:
        drop = _mean(baseline) - current
        details["score_drop"] = drop
        if drop > float(settings.anomaly_score_drop_threshold):
            details["rule"] = "score_drop"
            return True, z, details

    return False, z, details


def recompute_anomalies_for_table(datasource: str, table_name: str, *, days: int = 7) -> int:
    """
    Recompute anomalies for a table for the last `days` of history.
    Persists anomalies through the active platform store (idempotent per metric+timestamp).
    Returns count written.
    """

    env = get_settings().environment.value
    try:
        runs = get_results_store().read_last_n_days(env, datasource, table_name, days=days)
    except Exception as e:
        error_msg = str(e)
        if "Access Denied" in error_msg or "AccessDenied" in error_msg:
            raise RuntimeError(f"Object storage access denied while reading run history: {error_msg}") from e
        raise RuntimeError(f"Failed to read run history: {error_msg}") from e
    
    if not runs:
        return 0

    # Oldest -> newest
    runs = list(reversed(runs))

    metrics_by_run: list[RunMetrics] = []
    for r in runs:
        try:
            execution_id = str(r.get("execution_id"))
            ts_raw = r.get("execution_ts") or r.get("ts")
            ts = datetime.fromisoformat(ts_raw) if isinstance(ts_raw, str) else None
            if ts is None:
                continue
            dq_score = float(r.get("dq_score") or 0.0)
        except Exception:
            continue

        metrics_by_run.append(
            _metrics_for_execution_s3(
                env=env,
                datasource=datasource,
                table_name=table_name,
                execution_id=execution_id,
                execution_ts=ts,
                dq_score=dq_score,
            )
        )

    written = 0
    # Walk forward; for each run compute anomaly vs previous window.
    window: dict[str, list[float]] = {
        "dq_score": [],
        "rule_fail_count": [],
        "row_count": [],
        "null_ratio": [],
    }

    for m in metrics_by_run:
        series_points: dict[str, float] = {
            "dq_score": float(m.dq_score),
            "rule_fail_count": float(m.rule_fail_count),
        }
        if m.row_count is not None:
            series_points["row_count"] = float(m.row_count)
        if m.null_ratio is not None:
            series_points["null_ratio"] = float(m.null_ratio)

        ts_iso = m.ts.astimezone(timezone.utc).isoformat() if m.ts.tzinfo else m.ts.replace(tzinfo=timezone.utc).isoformat()

        for metric, current in series_points.items():
            baseline = window.get(metric, [])
            is_anom, z, details = _is_anomaly(metric, current, baseline[-max(1, days - 1) :])
            if is_anom:
                sev = _severity(
                    metric,
                    z,
                    score_drop=details.get("score_drop") if metric == "dq_score" else None,
                )
                details.update({"execution_id": m.execution_id})
                get_anomaly_store().put_anomaly(
                    env=env,
                    datasource=datasource,
                    table_name=table_name,
                    metric=metric,
                    timestamp_iso=ts_iso,
                    value=current,
                    z_score=z,
                    severity=sev,
                    status="open",
                    details=details,
                )
                written += 1

            window.setdefault(metric, []).append(current)

    return written

