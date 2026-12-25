"""In-memory collection of artifacts produced during a table DQ run."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from app.domain.history_models import RuleRunHistoryEntry
from app.domain.models import TableConfig
from app.domain.schemas import ExecutionRequest, RuleResult, TableRunResult
from app.services.results.rule_results_store import RuleExecutionResult


@dataclass
class ExecutionInfo:
    execution_id: UUID
    execution_ts: datetime
    datasource: str
    table_name: str
    connection_id: str | None
    run_mode: str
    run_as: str
    skip_running_history: bool = False


@dataclass
class FailedSampleBatch:
    execution_id: str
    rule_id: str
    table_name: str
    rows: list[dict[str, Any]]
    artifact_uri: str | None = None


@dataclass
class ExecutionBundle:
    """
    Collects everything produced during ``run_table_checks`` for a single bulk
    persistence stage. No Delta writes should occur while this object is populated.
    """

    execution_info: ExecutionInfo
    table_config: TableConfig
    execution_request: ExecutionRequest | None = None

    history_entries: list[RuleRunHistoryEntry] = field(default_factory=list)
    rule_execution_results: list[RuleExecutionResult] = field(default_factory=list)
    failed_samples: list[FailedSampleBatch] = field(default_factory=list)
    rule_results: list[RuleResult] = field(default_factory=list)

    table_run: TableRunResult | None = None
    run_metadata: dict[str, Any] = field(default_factory=dict)
    lifecycle_metadata: dict[str, Any] = field(default_factory=dict)

    # Counters for observability (mirrors ExecutionMetricsCollector increments).
    history_write_count: int = 0
    result_write_count: int = 0

    def record_running_event(self, entry: RuleRunHistoryEntry) -> None:
        if self.execution_info.skip_running_history:
            return
        self.history_entries.append(entry.model_copy(deep=True))
        self.history_write_count += 1

    def record_final_event(self, entry: RuleRunHistoryEntry) -> None:
        self.history_entries.append(entry)
        self.history_write_count += 1

    def record_rule_result(
        self,
        rule_result: RuleResult,
        rule_exec_result: RuleExecutionResult,
    ) -> None:
        self.rule_results.append(rule_result)
        self.rule_execution_results.append(rule_exec_result)
        self.result_write_count += 1

    def record_failed_samples(self, batch: FailedSampleBatch) -> None:
        if batch.rows:
            self.failed_samples.append(batch)

    def attach_table_run(self, result: TableRunResult) -> None:
        self.table_run = result
