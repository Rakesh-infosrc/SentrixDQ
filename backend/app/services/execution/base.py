from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Protocol

from app.domain.models import DatasourceType, ExecutionEngine, PartitionConfig, TableConfig


@dataclass(frozen=True)
class PartitionWindow:
    column: str
    start_date: date
    end_date: date


def compute_partition_window(partition: PartitionConfig, exec_date: date) -> PartitionWindow:
    """
    Compute an inclusive date window \([start_date, end_date]\).

    TODO: When partition columns are timestamps (not dates), decide on timezone and boundary semantics.
    """

    start = exec_date - timedelta(days=partition.lookback_days)
    return PartitionWindow(column=partition.column, start_date=start, end_date=exec_date)


@dataclass(frozen=True)
class BatchContext:
    """
    Lightweight, environment-agnostic "batch" handle.

    Great Expectations can consume batches in different ways (pandas, Spark DF, SQLAlchemy, etc.).
    This skeleton returns an object that can later be adapted into a GE BatchRequest or runtime batch.
    """

    datasource: DatasourceType
    execution_engine: ExecutionEngine
    table_name: str
    # Optional filter applied for incremental runs.
    partition_window: PartitionWindow | None = None


class ExecutionEngineAdapter(Protocol):
    """
    Execution engine abstraction for building batches for Great Expectations.
    """

    def prepare_batch(self, table_config: TableConfig, exec_date: date, run_mode: str) -> Any:
        ...

    def get_columns(self, batch: Any) -> list[str]:
        ...

    def get_total_count(self, batch: Any) -> int | None:
        ...

    def close(self) -> None:
        ...

