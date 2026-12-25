"""Fault-tolerant rule execution helpers for Spark/SQL routing."""

from __future__ import annotations

import logging
from typing import Any, Iterable

from app.domain.schemas import ExecutionPerformanceSummary, RuleResult, RuleStatus
from app.services.execution.engine_factory import EngineWiringError

logger = logging.getLogger(__name__)

_SYSTEM_FAILURE_MARKERS = (
    "warehouse unavailable",
    "sql warehouse unavailable",
    "sql warehouse is unavailable",
    "authentication failed",
    "authentication error",
    "permission denied",
    "access denied",
    "table or view not found",
    "source table not found",
    "delta persistence",
    "persist failed",
    "connection refused",
    "could not connect",
    "spark session initialization",
    "spark session init",
)


def _system_failure_types() -> tuple[type[BaseException], ...]:
    types: list[type[BaseException]] = [EngineWiringError]
    try:
        from app.services.databricks.connect_session import DatabricksConnectError

        types.append(DatabricksConnectError)
    except ImportError:
        pass
    return tuple(types)


def is_system_level_failure(exc: BaseException) -> bool:
    """True when the failure should abort the entire table run."""
    if isinstance(exc, _system_failure_types()):
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _SYSTEM_FAILURE_MARKERS)


def count_spark_fallback_routes(results: Iterable[RuleResult]) -> int:
    count = 0
    for result in results:
        details = result.details or {}
        if str(details.get("execution_route") or "") == "spark_fallback_sql":
            count += 1
    return count


def count_spark_execution_routes(results: Iterable[RuleResult]) -> int:
    count = 0
    for result in results:
        details = result.details or {}
        if str(details.get("execution_route") or "") == "spark":
            count += 1
    return count


def summarize_rule_results(
    results: Iterable[RuleResult],
    *,
    spark_fallback_count: int | None = None,
    spark_execution_count: int | None = None,
) -> dict[str, Any]:
    """Aggregate per-rule statuses for the execution summary."""
    results_list = list(results)
    passed = failed = error = skipped = 0
    for result in results_list:
        status_raw = result.status.value if isinstance(result.status, RuleStatus) else str(result.status)
        status = status_raw.upper()
        if status == "PASS":
            passed += 1
        elif status == "FAIL":
            failed += 1
        elif status == "ERROR":
            error += 1
        elif status == "SKIPPED":
            skipped += 1

    spark_count = (
        spark_execution_count
        if spark_execution_count is not None
        else count_spark_execution_routes(results_list)
    )
    fallback_count = (
        spark_fallback_count
        if spark_fallback_count is not None
        else count_spark_fallback_routes(results_list)
    )
    return {
        "rule_count": len(results_list),
        "passed": passed,
        "failed": failed,
        "error": error,
        "skipped": skipped,
        "spark_fallback_count": fallback_count,
        "spark_execution_count": spark_count,
        "execution_status": "COMPLETED",
    }


def enrich_execution_performance_summary(
    summary: ExecutionPerformanceSummary,
    results: Iterable[RuleResult],
    *,
    spark_execution_count: int | None = None,
) -> ExecutionPerformanceSummary:
    """Attach rule outcome counts to the performance summary."""
    status_data = summarize_rule_results(
        results,
        spark_fallback_count=summary.spark_fallback_count,
        spark_execution_count=spark_execution_count,
    )
    return summary.model_copy(update=status_data)


def safe_spark_timings(spark_ctx: Any) -> dict[str, Any]:
    try:
        return dict(spark_ctx.timings.to_dict())
    except Exception as exc:  # noqa: BLE001
        logger.debug("Unable to read Spark timings: %s", exc)
        return {}
