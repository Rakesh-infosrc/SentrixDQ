from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.config import get_settings
from app.domain.models import TableConfig
from app.services.databricks.connect_session import (
    DatabricksConnectError,
    get_connect_session_manager,
)
from app.services.execution.base import BatchContext, ExecutionEngineAdapter, compute_partition_window


@dataclass(frozen=True)
class SparkBatch(BatchContext):
    """
    Spark batch context backed by a remote Databricks Connect DataFrame.

    ``note`` is set when Spark is disabled or Connect is unavailable (Phase 2a: no SQL fallback here).
    """

    dataframe: Any | None = None
    note: str | None = None
    physical_columns: tuple[str, ...] | None = None
    physical_column_types: dict[str, str] | None = None
    row_count_cached: int | None = None
    connection_id: str | None = None


class SparkExecutionEngine(ExecutionEngineAdapter):
    def __init__(self, *, connection_id: str | None = None) -> None:
        self._connection_id = connection_id
        self._spark: Any | None = None
        self._session_manager = get_connect_session_manager()

    def _spark_enabled(self) -> bool:
        return self._session_manager.is_enabled()

    def _get_spark(self) -> Any | None:
        if not self._spark_enabled():
            return None
        if not self._connection_id:
            return None
        if self._spark is not None:
            return self._spark
        try:
            self._spark = self._session_manager.get_session(self._connection_id)
        except DatabricksConnectError:
            return None
        return self._spark

    def prepare_batch(self, table_config: TableConfig, exec_date: date, run_mode: str) -> SparkBatch:
        pw = None
        if table_config.partition and run_mode == "incremental":
            pw = compute_partition_window(table_config.partition, exec_date)

        if not self._spark_enabled():
            return SparkBatch(
                datasource=table_config.datasource,
                execution_engine=table_config.execution_engine,
                table_name=table_config.table_name,
                partition_window=pw,
                dataframe=None,
                connection_id=self._connection_id,
                note="Spark execution is disabled (DQ_SPARK_EXECUTION_ENABLED=false).",
            )

        if not self._connection_id:
            return SparkBatch(
                datasource=table_config.datasource,
                execution_engine=table_config.execution_engine,
                table_name=table_config.table_name,
                partition_window=pw,
                dataframe=None,
                connection_id=None,
                note="connection_id is required for Databricks Connect Spark execution.",
            )

        spark = self._get_spark()
        if spark is None:
            return SparkBatch(
                datasource=table_config.datasource,
                execution_engine=table_config.execution_engine,
                table_name=table_config.table_name,
                partition_window=pw,
                dataframe=None,
                connection_id=self._connection_id,
                note=(
                    "Databricks Connect session is unavailable. "
                    "Verify DQ_SPARK_EXECUTION_ENABLED, credentials, and compute configuration."
                ),
            )

        df = spark.table(table_config.table_name)
        if pw is not None:
            df = df.where(
                (df[pw.column] >= str(pw.start_date)) & (df[pw.column] <= str(pw.end_date))
            )

        settings = get_settings()
        if getattr(settings, "dq_spark_cache_df", False):
            try:
                df = df.cache()
            except Exception:
                pass

        physical_columns, physical_column_types = self._schema_from_dataframe(df)

        return SparkBatch(
            datasource=table_config.datasource,
            execution_engine=table_config.execution_engine,
            table_name=table_config.table_name,
            partition_window=pw,
            dataframe=df,
            note=None,
            physical_columns=physical_columns,
            physical_column_types=physical_column_types,
            connection_id=self._connection_id,
        )

    @staticmethod
    def _schema_from_dataframe(df: Any) -> tuple[tuple[str, ...], dict[str, str]]:
        columns: list[str] = []
        types: dict[str, str] = {}
        try:
            for field in df.schema.fields:
                columns.append(field.name)
                types[field.name.lower()] = str(field.dataType.simpleString()).upper()
        except Exception:
            return tuple(), {}
        return tuple(columns), types

    def get_columns(self, batch: SparkBatch) -> list[str]:
        if batch.physical_columns:
            return list(batch.physical_columns)
        if batch.dataframe is None:
            return []
        cols, _ = self._schema_from_dataframe(batch.dataframe)
        return list(cols)

    def get_column_metadata(self, batch: SparkBatch) -> tuple[list[str], dict[str, str]]:
        if batch.physical_columns and batch.physical_column_types:
            return list(batch.physical_columns), dict(batch.physical_column_types)
        if batch.dataframe is None:
            return [], {}
        cols, types = self._schema_from_dataframe(batch.dataframe)
        return list(cols), types

    def get_total_count(self, batch: SparkBatch) -> int | None:
        if batch.row_count_cached is not None:
            return batch.row_count_cached
        if batch.dataframe is None:
            return None
        try:
            return int(batch.dataframe.count())
        except Exception:
            return None

    def close(self) -> None:
        self._spark = None
