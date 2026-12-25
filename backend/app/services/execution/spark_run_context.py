"""Lazy Spark batch preparation for per-rule routing (Phase 2b)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.core.config import Settings, get_settings
from app.domain.models import TableConfig
from app.services.databricks.connect_session import (
    DatabricksConnectError,
    get_connect_session_manager,
)
from app.services.execution.spark_engine import SparkBatch, SparkExecutionEngine

logger = logging.getLogger(__name__)


@dataclass
class SparkTimingMetrics:
    session_ms: float = 0.0
    dataframe_load_ms: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "spark_session_ms": round(self.session_ms, 2),
            "spark_dataframe_load_ms": round(self.dataframe_load_ms, 2),
        }


@dataclass
class SparkRunContext:
    """Prepares a Spark batch once per table run when Spark routing is enabled."""

    table_config: TableConfig
    connection_id: str | None
    exec_date: date
    run_mode: str
    settings: Settings = field(default_factory=get_settings)
    _engine: SparkExecutionEngine | None = field(default=None, init=False, repr=False)
    _batch: SparkBatch | None = field(default=None, init=False, repr=False)
    _timings: SparkTimingMetrics = field(default_factory=SparkTimingMetrics, init=False)

    def is_enabled(self) -> bool:
        return bool(getattr(self.settings, "dq_spark_execution_enabled", False))

    def is_compute_available(self) -> bool:
        if not self.connection_id:
            return False
        if not self.is_enabled():
            return False
        return get_connect_session_manager().has_compute_config(self.connection_id)

    @property
    def timings(self) -> SparkTimingMetrics:
        return self._timings

    def get_batch(self) -> SparkBatch:
        if self._batch is not None:
            return self._batch

        if not self.connection_id:
            raise RuntimeError("connection_id is required for Spark execution.")

        started = time.perf_counter()
        try:
            self._engine = SparkExecutionEngine(connection_id=self.connection_id)
            spark = self._engine._get_spark()
        except DatabricksConnectError:
            if self.connection_id:
                get_connect_session_manager().invalidate(self.connection_id)
            raise
        if spark is None:
            self._timings.session_ms = (time.perf_counter() - started) * 1000
            raise RuntimeError("Databricks Connect Spark session is unavailable.")

        self._timings.session_ms = (time.perf_counter() - started) * 1000

        load_started = time.perf_counter()
        self._batch = self._engine.prepare_batch(
            self.table_config,
            exec_date=self.exec_date,
            run_mode=self.run_mode,
        )
        self._timings.dataframe_load_ms = (time.perf_counter() - load_started) * 1000

        if self._batch.dataframe is None:
            note = self._batch.note or "Spark batch has no dataframe."
            raise RuntimeError(note)

        logger.info(
            "[DQ_SPARK] batch ready table=%s session_ms=%.1f load_ms=%.1f",
            self.table_config.table_name,
            self._timings.session_ms,
            self._timings.dataframe_load_ms,
        )
        return self._batch

    def close(self) -> None:
        if self._engine is not None:
            try:
                self._engine.close()
            except Exception:
                logger.debug("SparkRunContext engine close failed", exc_info=True)
        self._engine = None
        self._batch = None
