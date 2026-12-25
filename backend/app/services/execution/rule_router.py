"""Per-rule execution routing: SQL Warehouse vs Spark (Phase 2a–2c).

Default remains SQL. Spark routing requires ``DQ_SPARK_EXECUTION_ENABLED=true``
and a non-empty ``DQ_SPARK_RULE_ALLOWLIST`` containing a migrated expectation.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.core.config import Settings, get_settings
from app.data.spark_migration import SPARK_MIGRATED_EXPECTATIONS
from app.domain.models import DatasourceType, RuleConfig, TableConfig

SQL_ONLY_EXPECTATIONS: frozenset[str] = frozenset(
    {
        "QueryExpectations",
        "expect_column_values_to_match_custom_sql",
        "expect_table_row_count_to_match_custom_sql",
        "UnexpectedRowsExpectation",
        "expect_multi_source_query_results_to_match_comparison",
    }
)

# Backward-compatible re-export for existing imports.
SPARK_PHASE_2B_EXPECTATIONS = SPARK_MIGRATED_EXPECTATIONS


class ExecutionRoute(str, Enum):
    sql = "sql"
    spark = "spark"


@dataclass(frozen=True)
class TableSparkRoutingDecision:
    """Table-level Spark vs SQL policy for automatic engine selection."""

    spark_routing_active: bool
    execution_route: str
    reason: str
    total_rule_count: int
    min_rules_threshold: int
    auto_routing_enabled: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "spark_routing_active": self.spark_routing_active,
            "execution_route": self.execution_route,
            "reason": self.reason,
            "total_rule_count": self.total_rule_count,
            "min_rules_threshold": self.min_rules_threshold,
            "auto_routing_enabled": self.auto_routing_enabled,
        }


def resolve_table_spark_routing(
    *,
    datasource: DatasourceType | str,
    rule_count: int,
    settings: Settings | None = None,
    connection_id: str | None = None,
    spark_compute_available: bool = False,
) -> TableSparkRoutingDecision:
    """
    Decide whether Spark routing is active for a table run.

    Default policy (auto routing enabled):
      Databricks + Spark enabled + compute available + rule_count >= threshold -> Spark
      Otherwise -> SQL for all rules.

    When auto routing is disabled, Spark routing is active whenever Spark is enabled
    and compute is available (per-rule allowlist still applies).
    """
    settings = settings or get_settings()
    ds = datasource.value if isinstance(datasource, DatasourceType) else str(datasource)
    threshold = int(getattr(settings, "dq_spark_auto_routing_min_rules", 5) or 5)
    auto_enabled = bool(getattr(settings, "dq_spark_auto_routing_enabled", True))
    spark_enabled = bool(getattr(settings, "dq_spark_execution_enabled", False))

    if not spark_enabled:
        return TableSparkRoutingDecision(
            spark_routing_active=False,
            execution_route="sql",
            reason="spark_disabled",
            total_rule_count=rule_count,
            min_rules_threshold=threshold,
            auto_routing_enabled=auto_enabled,
        )
    if ds != DatasourceType.databricks.value:
        return TableSparkRoutingDecision(
            spark_routing_active=False,
            execution_route="sql",
            reason="non_databricks_datasource",
            total_rule_count=rule_count,
            min_rules_threshold=threshold,
            auto_routing_enabled=auto_enabled,
        )
    if not connection_id:
        return TableSparkRoutingDecision(
            spark_routing_active=False,
            execution_route="sql",
            reason="missing_connection_id",
            total_rule_count=rule_count,
            min_rules_threshold=threshold,
            auto_routing_enabled=auto_enabled,
        )
    if not spark_compute_available:
        return TableSparkRoutingDecision(
            spark_routing_active=False,
            execution_route="sql",
            reason="spark_compute_unavailable",
            total_rule_count=rule_count,
            min_rules_threshold=threshold,
            auto_routing_enabled=auto_enabled,
        )
    if auto_enabled and rule_count < threshold:
        return TableSparkRoutingDecision(
            spark_routing_active=False,
            execution_route="sql",
            reason="below_rule_threshold",
            total_rule_count=rule_count,
            min_rules_threshold=threshold,
            auto_routing_enabled=auto_enabled,
        )

    return TableSparkRoutingDecision(
        spark_routing_active=True,
        execution_route="spark",
        reason="auto_routing_policy" if auto_enabled else "per_rule_routing",
        total_rule_count=rule_count,
        min_rules_threshold=threshold,
        auto_routing_enabled=auto_enabled,
    )


def parse_spark_allowlist(raw: str | None) -> frozenset[str]:
    if not raw or not str(raw).strip():
        return frozenset()
    parts = {p.strip() for p in str(raw).split(",") if p.strip()}
    return frozenset(parts)


def _rule_meta_route(rule: RuleConfig) -> ExecutionRoute | None:
    meta = rule.meta or {}
    route = meta.get("execution_route")
    if route is None:
        return None
    normalized = str(route).strip().lower()
    if normalized == "spark":
        return ExecutionRoute.spark
    if normalized == "sql":
        return ExecutionRoute.sql
    return None


def resolve_execution_route(
    rule: RuleConfig,
    table_config: TableConfig,
    *,
    settings: Settings | None = None,
    spark_compute_available: bool | None = None,
    table_spark_routing_active: bool | None = None,
) -> ExecutionRoute:
    """
  Determine whether a rule should run on Spark or SQL.

  Precedence (highest first):
    1. ``rule.meta.execution_route``
    2. SQL-only expectations
    3. ``DQ_SPARK_RULE_ALLOWLIST`` (when non-empty, only listed expectations → Spark)
    4. ``table.execution_engine == spark`` (requires global Spark enabled + compute)
    5. default → SQL
    """
    settings = settings or get_settings()

    meta_route = _rule_meta_route(rule)
    if meta_route is not None:
        return meta_route

    if rule.expectation in SQL_ONLY_EXPECTATIONS:
        return ExecutionRoute.sql

    if table_spark_routing_active is False:
        return ExecutionRoute.sql

    if not getattr(settings, "dq_spark_execution_enabled", False):
        return ExecutionRoute.sql

    allowlist = parse_spark_allowlist(getattr(settings, "dq_spark_rule_allowlist", None))

    # Phase 2b: Spark requires a non-empty allowlist (no table-level spark flip yet).
    if not allowlist:
        return ExecutionRoute.sql

    if rule.expectation in allowlist and rule.expectation in SPARK_MIGRATED_EXPECTATIONS:
        return _finalize_spark_route(spark_compute_available)

    return ExecutionRoute.sql


def _finalize_spark_route(spark_compute_available: bool | None) -> ExecutionRoute:
    if spark_compute_available is False:
        return ExecutionRoute.sql
    return ExecutionRoute.spark


def should_fallback_to_sql(
    *,
    settings: Settings | None = None,
    spark_error: BaseException | None = None,
) -> bool:
    """True when a Spark rule failure should be retried on SQL (Phase 2b+)."""
    settings = settings or get_settings()
    if spark_error is None:
        return False
    return bool(getattr(settings, "dq_spark_fallback_sql", True))


def routing_debug_info(
    rule: RuleConfig,
    table_config: TableConfig,
    *,
    settings: Settings | None = None,
    spark_compute_available: bool | None = None,
    table_spark_routing_active: bool | None = None,
    table_routing: TableSparkRoutingDecision | None = None,
) -> dict[str, Any]:
    """Structured routing decision for metrics / logs."""
    settings = settings or get_settings()
    route = resolve_execution_route(
        rule,
        table_config,
        settings=settings,
        spark_compute_available=spark_compute_available,
        table_spark_routing_active=table_spark_routing_active,
    )
    info: dict[str, Any] = {
        "execution_route": route.value,
        "expectation": rule.expectation,
        "table_execution_engine": table_config.execution_engine.value,
        "dq_spark_execution_enabled": bool(getattr(settings, "dq_spark_execution_enabled", False)),
        "dq_spark_rule_allowlist": sorted(parse_spark_allowlist(getattr(settings, "dq_spark_rule_allowlist", None))),
        "sql_only": rule.expectation in SQL_ONLY_EXPECTATIONS,
        "spark_compute_available": spark_compute_available,
    }
    if table_routing is not None:
        info["table_spark_routing"] = table_routing.to_dict()
    return info
