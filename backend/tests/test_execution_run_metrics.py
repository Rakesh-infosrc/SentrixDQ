"""Unit tests for DQ execution metrics collector."""

from __future__ import annotations

from uuid import uuid4

from app.services.execution.run_metrics import (
    ExecutionMetricsCollector,
    bind_metrics_collector,
    get_metrics_collector,
    reset_metrics_collector,
)


def test_metrics_collector_increments_and_finish():
    collector = ExecutionMetricsCollector(
        execution_id=uuid4(),
        table_name="cat.sch.tbl",
        connection_id="conn-1",
        rule_count=5,
        run_mode="full",
    )
    collector.set_table_routing(execution_route="spark", reason="auto_routing_policy", total_rule_count=5)
    collector.set_spark_timings(session_ms=1200.5, dataframe_load_ms=340.2)
    collector.start_prepare()
    collector.end_prepare()
    collector.increment_describe(2)
    collector.increment_sql_execute(3)
    collector.increment_history_write(10)
    collector.increment_result_write(5)
    collector.start_rules()
    collector.record_rule_execution("spark", 50.0)
    collector.record_rule_execution("spark", 30.0)
    collector.record_rule_execution("sql", 100.0)
    collector.record_rule_execution("spark_fallback_sql", 80.0)
    collector.end_rules()

    metrics = collector.finish()
    assert metrics.rule_count == 5
    assert metrics.total_rule_count == 5
    assert metrics.describe_calls == 2
    assert metrics.warehouse_sql_executes == 3
    assert metrics.history_writes == 10
    assert metrics.result_writes == 5
    assert metrics.total_ms >= 0
    assert metrics.execution_route == "mixed"
    assert metrics.spark_session_ms == 1200.5
    assert metrics.dataframe_load_ms == 340.2
    assert metrics.spark_rule_execution_ms == 80.0
    assert metrics.sql_rule_execution_ms == 180.0
    assert metrics.spark_fallback_count == 1
    assert metrics.table_routing_reason == "auto_routing_policy"


def test_build_execution_performance_summary():
    from uuid import uuid4

    from app.services.execution.run_metrics import (
        ExecutionMetricsCollector,
        ExecutionRunMetrics,
        build_execution_performance_summary,
    )

    metrics = ExecutionRunMetrics(
        execution_id=uuid4(),
        table_name="t",
        connection_id="c1",
        rule_count=10,
        run_mode="manual",
        is_fast_manual=False,
        total_ms=21000.0,
        execution_route="spark",
        spark_session_ms=500.0,
        dataframe_load_ms=700.0,
        spark_rule_execution_ms=18000.0,
        sql_rule_execution_ms=0.0,
        spark_fallback_count=0,
        total_rule_count=10,
        table_routing_reason="auto_routing_policy",
    )
    summary = build_execution_performance_summary(metrics)
    assert summary.engine_used == "Spark"
    assert summary.rule_count == 10
    assert summary.estimated_sql_only_ms == 65000.0
    assert summary.estimated_speedup == 3.1
    assert summary.spark_fallback_count == 0


def test_metrics_context_binding():
    collector = ExecutionMetricsCollector(
        execution_id=uuid4(),
        table_name="t",
        connection_id=None,
        rule_count=1,
    )
    token = bind_metrics_collector(collector)
    try:
        assert get_metrics_collector() is collector
        get_metrics_collector().increment_describe()
    finally:
        reset_metrics_collector(token)
    assert get_metrics_collector() is None
