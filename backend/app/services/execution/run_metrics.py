"""Structured execution metrics for DQ table runs (Phase 1 + production Spark observability)."""

from __future__ import annotations

import json
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.domain.schemas import ExecutionPerformanceSummary
from app.services.execution.rule_router import TableSparkRoutingDecision

# Phase 2e benchmark on user_video_stream_split_hb (450k rows): ~6.5s SQL vs ~2s Spark per rule at 10 rules.
_BENCHMARK_SQL_MS_PER_RULE = 6500.0
_BENCHMARK_SPARK_OVERHEAD_MS = 700.0
_BENCHMARK_SPARK_MS_PER_RULE = 2000.0


@dataclass
class ExecutionRunMetrics:
    execution_id: UUID
    table_name: str
    connection_id: str | None
    rule_count: int
    run_mode: str
    is_fast_manual: bool
    prepare_ms: float = 0.0
    config_load_ms: float = 0.0
    rules_ms: float = 0.0
    persist_ms: float = 0.0
    dashboard_refresh_ms: float = 0.0
    total_ms: float = 0.0
    describe_calls: int = 0
    warehouse_sql_executes: int = 0
    warehouse_connections_opened: int = 0
    warehouse_statements_executed: int = 0
    warehouse_connection_reuse_ratio: float = 0.0
    history_writes: int = 0
    result_writes: int = 0
    # Production Spark observability
    execution_route: str = "sql"
    spark_session_ms: float = 0.0
    dataframe_load_ms: float = 0.0
    spark_rule_execution_ms: float = 0.0
    sql_rule_execution_ms: float = 0.0
    spark_fallback_count: int = 0
    spark_execution_count: int = 0
    total_rule_count: int = 0
    table_routing_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": str(self.execution_id),
            "table_name": self.table_name,
            "connection_id": self.connection_id,
            "rule_count": self.rule_count,
            "run_mode": self.run_mode,
            "is_fast_manual": self.is_fast_manual,
            "prepare_ms": round(self.prepare_ms, 2),
            "config_load_ms": round(self.config_load_ms, 2),
            "rules_ms": round(self.rules_ms, 2),
            "persist_ms": round(self.persist_ms, 2),
            "dashboard_refresh_ms": round(self.dashboard_refresh_ms, 2),
            "total_ms": round(self.total_ms, 2),
            "describe_calls": self.describe_calls,
            "warehouse_sql_executes": self.warehouse_sql_executes,
            "warehouse_connections_opened": self.warehouse_connections_opened,
            "warehouse_statements_executed": self.warehouse_statements_executed,
            "warehouse_connection_reuse_ratio": self.warehouse_connection_reuse_ratio,
            "history_writes": self.history_writes,
            "result_writes": self.result_writes,
            "execution_route": self.execution_route,
            "spark_session_ms": round(self.spark_session_ms, 2),
            "dataframe_load_ms": round(self.dataframe_load_ms, 2),
            "spark_rule_execution_ms": round(self.spark_rule_execution_ms, 2),
            "sql_rule_execution_ms": round(self.sql_rule_execution_ms, 2),
            "spark_fallback_count": self.spark_fallback_count,
            "spark_execution_count": self.spark_execution_count,
            "total_rule_count": self.total_rule_count,
            "table_routing_reason": self.table_routing_reason,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))


class ExecutionMetricsCollector:
    """Collects per-run counters and phase timings; thread-local via contextvar."""

    def __init__(
        self,
        *,
        execution_id: UUID,
        table_name: str,
        connection_id: str | None,
        rule_count: int,
        run_mode: str = "full",
        is_fast_manual: bool = False,
    ) -> None:
        self.execution_id = execution_id
        self.table_name = table_name
        self.connection_id = connection_id
        self.rule_count = rule_count
        self.run_mode = run_mode
        self.is_fast_manual = is_fast_manual
        self._started_at = time.perf_counter()
        self._prepare_start: float | None = None
        self._rules_start: float | None = None
        self._persist_start: float | None = None
        self.prepare_ms = 0.0
        self.config_load_ms = 0.0
        self.rules_ms = 0.0
        self.persist_ms = 0.0
        self.dashboard_refresh_ms = 0.0
        self.describe_calls = 0
        self.warehouse_sql_executes = 0
        self.warehouse_connections_opened = 0
        self.warehouse_statements_executed = 0
        self.warehouse_connection_reuse_ratio = 0.0
        self.history_writes = 0
        self.result_writes = 0
        self._planned_execution_route = "sql"
        self._table_routing_reason: str | None = None
        self.spark_session_ms = 0.0
        self.dataframe_load_ms = 0.0
        self.spark_rule_execution_ms = 0.0
        self.sql_rule_execution_ms = 0.0
        self.spark_fallback_count = 0
        self._route_counts: dict[str, int] = {"sql": 0, "spark": 0, "spark_fallback_sql": 0}

    def set_table_routing(
        self,
        *,
        execution_route: str,
        reason: str | None = None,
        total_rule_count: int | None = None,
    ) -> None:
        self._planned_execution_route = execution_route
        self._table_routing_reason = reason
        if total_rule_count is not None:
            self.rule_count = total_rule_count

    def set_spark_timings(self, *, session_ms: float, dataframe_load_ms: float) -> None:
        self.spark_session_ms = session_ms
        self.dataframe_load_ms = dataframe_load_ms

    def record_rule_execution(self, route: str, duration_ms: float) -> None:
        normalized = route if route in self._route_counts else "sql"
        self._route_counts[normalized] = self._route_counts.get(normalized, 0) + 1
        if normalized == "spark":
            self.spark_rule_execution_ms += duration_ms
        elif normalized in ("sql", "spark_fallback_sql"):
            self.sql_rule_execution_ms += duration_ms
        if normalized == "spark_fallback_sql":
            self.spark_fallback_count += 1

    def set_config_load_ms(self, ms: float) -> None:
        self.config_load_ms = ms

    def set_dashboard_refresh_ms(self, ms: float) -> None:
        self.dashboard_refresh_ms = ms

    def start_prepare(self) -> None:
        self._prepare_start = time.perf_counter()

    def end_prepare(self) -> None:
        if self._prepare_start is not None:
            self.prepare_ms = (time.perf_counter() - self._prepare_start) * 1000
            self._prepare_start = None

    def start_rules(self) -> None:
        self._rules_start = time.perf_counter()

    def end_rules(self) -> None:
        if self._rules_start is not None:
            self.rules_ms = (time.perf_counter() - self._rules_start) * 1000
            self._rules_start = None

    def start_persist(self) -> None:
        self._persist_start = time.perf_counter()

    def end_persist(self) -> None:
        if self._persist_start is not None:
            self.persist_ms = (time.perf_counter() - self._persist_start) * 1000
            self._persist_start = None

    def increment_describe(self, n: int = 1) -> None:
        self.describe_calls += n

    def increment_sql_execute(self, n: int = 1) -> None:
        self.warehouse_sql_executes += n

    def increment_history_write(self, n: int = 1) -> None:
        self.history_writes += n

    def increment_result_write(self, n: int = 1) -> None:
        self.result_writes += n

    def _resolve_execution_route(self) -> str:
        spark_n = self._route_counts.get("spark", 0)
        sql_n = self._route_counts.get("sql", 0)
        fallback_n = self._route_counts.get("spark_fallback_sql", 0)
        executed = spark_n + sql_n + fallback_n
        if executed == 0:
            return self._planned_execution_route
        if spark_n > 0 and sql_n == 0 and fallback_n == 0:
            return "spark"
        if spark_n == 0 and fallback_n == 0:
            return "sql"
        return "mixed"

    def finish(self) -> ExecutionRunMetrics:
        from app.providers.databricks.warehouse_telemetry import WarehouseTelemetry

        ctx_wh = WarehouseTelemetry.snapshot()
        global_wh = WarehouseTelemetry.global_snapshot()
        wh_connections = max(ctx_wh.connections_opened, global_wh.connections_opened)
        wh_statements = max(ctx_wh.statements_executed, global_wh.statements_executed)
        wh_writes = ctx_wh.writes_executed
        reuse_ratio = 0.0
        if wh_connections > 0 and wh_statements > wh_connections:
            reuse_ratio = round(max(0.0, 1.0 - (wh_connections / max(wh_statements, 1))), 4)
        total_ms = (time.perf_counter() - self._started_at) * 1000
        return ExecutionRunMetrics(
            execution_id=self.execution_id,
            table_name=self.table_name,
            connection_id=self.connection_id,
            rule_count=self.rule_count,
            run_mode=self.run_mode,
            is_fast_manual=self.is_fast_manual,
            prepare_ms=self.prepare_ms,
            config_load_ms=self.config_load_ms,
            rules_ms=self.rules_ms,
            persist_ms=self.persist_ms,
            dashboard_refresh_ms=self.dashboard_refresh_ms,
            total_ms=total_ms,
            describe_calls=self.describe_calls,
            warehouse_sql_executes=self.warehouse_sql_executes,
            warehouse_connections_opened=wh_connections,
            warehouse_statements_executed=wh_statements,
            warehouse_connection_reuse_ratio=reuse_ratio,
            history_writes=self.history_writes,
            result_writes=self.result_writes,
            execution_route=self._resolve_execution_route(),
            spark_session_ms=self.spark_session_ms,
            dataframe_load_ms=self.dataframe_load_ms,
            spark_rule_execution_ms=self.spark_rule_execution_ms,
            sql_rule_execution_ms=self.sql_rule_execution_ms,
            spark_fallback_count=self.spark_fallback_count,
            spark_execution_count=self._route_counts.get("spark", 0),
            total_rule_count=self.rule_count,
            table_routing_reason=self._table_routing_reason,
        )


_metrics_collector: ContextVar[ExecutionMetricsCollector | None] = ContextVar(
    "dq_execution_metrics_collector",
    default=None,
)


def get_metrics_collector() -> ExecutionMetricsCollector | None:
    return _metrics_collector.get()


def bind_metrics_collector(collector: ExecutionMetricsCollector) -> Token:
    return _metrics_collector.set(collector)


def reset_metrics_collector(token: Token) -> None:
    _metrics_collector.reset(token)


def build_execution_performance_summary(
    metrics: ExecutionRunMetrics,
    *,
    table_routing: TableSparkRoutingDecision | None = None,
) -> ExecutionPerformanceSummary:
    """Build UI-friendly performance summary from collected run metrics."""
    rule_count = metrics.total_rule_count or metrics.rule_count
    route = metrics.execution_route
    engine = "Spark" if route == "spark" else "SQL" if route == "sql" else "Mixed (Spark + SQL)"

    estimated_sql_only_ms: float | None = None
    estimated_speedup: float | None = None
    if rule_count > 0 and metrics.total_ms > 0:
        estimated_sql_only_ms = round(rule_count * _BENCHMARK_SQL_MS_PER_RULE, 2)
        if route in ("spark", "mixed"):
            estimated_speedup = round(estimated_sql_only_ms / metrics.total_ms, 2)
        elif route == "sql" and table_routing and table_routing.reason == "below_rule_threshold":
            est_spark = _BENCHMARK_SPARK_OVERHEAD_MS + rule_count * _BENCHMARK_SPARK_MS_PER_RULE
            if est_spark < estimated_sql_only_ms:
                estimated_speedup = round(estimated_sql_only_ms / max(metrics.total_ms, 1.0), 2)

    return ExecutionPerformanceSummary(
        engine_used=engine,
        execution_route=route,
        rule_count=rule_count,
        total_execution_ms=round(metrics.total_ms, 2),
        spark_session_ms=round(metrics.spark_session_ms, 2),
        dataframe_load_ms=round(metrics.dataframe_load_ms, 2),
        spark_rule_execution_ms=round(metrics.spark_rule_execution_ms, 2),
        sql_rule_execution_ms=round(metrics.sql_rule_execution_ms, 2),
        spark_fallback_count=metrics.spark_fallback_count,
        spark_execution_count=metrics.spark_execution_count,
        prepare_ms=round(metrics.prepare_ms, 2),
        config_load_ms=round(metrics.config_load_ms, 2),
        rules_ms=round(metrics.rules_ms, 2),
        persist_ms=round(metrics.persist_ms, 2),
        dashboard_refresh_ms=round(metrics.dashboard_refresh_ms, 2),
        warehouse_connections_opened=metrics.warehouse_connections_opened,
        warehouse_statements_executed=metrics.warehouse_statements_executed,
        warehouse_connection_reuse_ratio=round(metrics.warehouse_connection_reuse_ratio, 4),
        estimated_sql_only_ms=estimated_sql_only_ms,
        estimated_speedup=estimated_speedup,
        table_routing_reason=metrics.table_routing_reason
        or (table_routing.reason if table_routing else None),
    )
