from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.models import DatasourceType, ExecutionEngine


class RunMode(str, Enum):
    incremental = "incremental"
    full = "full"
    manual = "manual"
    scheduled = "scheduled"


class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class ExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_name: str
    datasource: DatasourceType
    date: Optional[date] = None
    run_mode: RunMode
    rules_subset: Optional[list[str]] = None  # rule_ids
    """Optional row limit for SQL batch (e.g. 100_000). Used for single-rule run to avoid timeout on large tables."""
    max_rows: Optional[int] = None
    """Integration connection ID. When provided, uses this connection's credentials (latest token/URL). Omit for legacy global credentials."""
    connection_id: Optional[str] = None
    """Username or email of the person who triggered the run. Default: 'system'"""
    run_as: Optional[str] = "system"


class RuleResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    status: RuleStatus
    expectation: Optional[str] = None
    severity: Optional[str] = None
    unexpected_count: Optional[int] = Field(default=None, ge=0)
    total_count: Optional[int] = Field(default=None, ge=0)
    details: dict[str, Any] = Field(default_factory=dict)
    explanation: Optional[str] = None
    pass_ratio: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    rule_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    expected_value: Optional[dict[str, Any]] = None
    actual_value: Optional[dict[str, Any]] = None


class ExecutionPerformanceSummary(BaseModel):
    """Per-table-run performance summary for UI and production validation."""

    model_config = ConfigDict(extra="forbid")

    engine_used: str
    execution_route: str
    rule_count: int
    total_execution_ms: float
    spark_session_ms: float = 0.0
    dataframe_load_ms: float = 0.0
    spark_rule_execution_ms: float = 0.0
    sql_rule_execution_ms: float = 0.0
    spark_fallback_count: int = 0
    spark_execution_count: int = 0
    passed: int = 0
    failed: int = 0
    error: int = 0
    skipped: int = 0
    execution_status: str = "COMPLETED"
    prepare_ms: float = 0.0
    config_load_ms: float = 0.0
    rules_ms: float = 0.0
    persist_ms: float = 0.0
    background_persist_ms: float | None = None
    dashboard_refresh_ms: float = 0.0
    warehouse_connections_opened: int = 0
    warehouse_statements_executed: int = 0
    warehouse_connection_reuse_ratio: float = 0.0
    estimated_sql_only_ms: float | None = None
    estimated_speedup: float | None = None
    table_routing_reason: str | None = None


class TableRunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: UUID
    execution_ts: datetime
    datasource: Optional[str] = None
    table_name: str
    connection_id: Optional[str] = None
    dq_score: float = Field(..., ge=0, le=100)
    rule_results: list[RuleResult]
    table_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    metric_scores: Optional[dict[str, float]] = None
    severity_scores: Optional[dict[str, float]] = None
    score_denominators: Optional[dict[str, Any]] = None
    execution_performance: Optional[ExecutionPerformanceSummary] = None
    execution_lifecycle_state: Optional[str] = None
    persist_status: Optional[str] = None
    persist_error: Optional[str] = None
    persist_attempt_count: Optional[int] = None
    # Populated for single-rule manual runs; flushed asynchronously after HTTP response.
    deferred_persistence: Optional[list[dict[str, Any]]] = Field(default=None, exclude=True)
    # Set when bulk persistence completed inside run_table_checks (skips post_run table_runs).
    bulk_persist_completed: bool = Field(default=False, exclude=True)
    # In-memory bundle for fast-manual deferred flush (not serialized).
    deferred_bundle: Optional[Any] = Field(default=None, exclude=True)

