"""Unit tests for SparkExecutionEngine foundation (Phase 2a)."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

from app.domain.models import DatasourceType, ExecutionEngine, TableConfig
from app.services.execution.spark_engine import SparkExecutionEngine


def _table_config() -> TableConfig:
    return TableConfig(
        table_name="workspace.synthetic_data.sample",
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.spark,
        rules=[],
    )


@patch("app.services.execution.spark_engine.get_settings")
def test_prepare_batch_disabled_returns_note(mock_settings):
    settings = MagicMock()
    settings.dq_spark_cache_df = False
    mock_settings.return_value = settings

    engine = SparkExecutionEngine(connection_id="conn-1")
    with patch.object(engine._session_manager, "is_enabled", return_value=False):
        batch = engine.prepare_batch(_table_config(), date.today(), "full")

    assert batch.dataframe is None
    assert batch.note is not None
    assert "disabled" in batch.note.lower()


@patch("app.services.execution.spark_engine.get_settings")
def test_prepare_batch_loads_dataframe_when_enabled(mock_settings):
    settings = MagicMock()
    settings.dq_spark_cache_df = False
    mock_settings.return_value = settings

    spark = MagicMock()
    df = MagicMock()
    field = MagicMock()
    field.name = "USER_ID"
    field.dataType.simpleString.return_value = "string"
    df.schema.fields = [field]
    spark.table.return_value = df

    engine = SparkExecutionEngine(connection_id="conn-1")
    with patch.object(engine._session_manager, "is_enabled", return_value=True):
        with patch.object(engine, "_get_spark", return_value=spark):
            batch = engine.prepare_batch(_table_config(), date.today(), "full")

    spark.table.assert_called_once_with("workspace.synthetic_data.sample")
    assert batch.dataframe is df
    assert batch.physical_columns == ("USER_ID",)
    assert batch.physical_column_types == {"user_id": "STRING"}


@patch("app.services.execution.spark_engine.get_settings")
def test_get_column_metadata_from_batch(mock_settings):
    settings = MagicMock()
    settings.dq_spark_cache_df = False
    mock_settings.return_value = settings

    engine = SparkExecutionEngine(connection_id="conn-1")
    batch = engine.prepare_batch(_table_config(), date.today(), "full")
    batch = batch.__class__(
        datasource=batch.datasource,
        execution_engine=batch.execution_engine,
        table_name=batch.table_name,
        partition_window=None,
        dataframe=None,
        note="disabled",
        physical_columns=("TENANT",),
        physical_column_types={"tenant": "STRING"},
        connection_id="conn-1",
    )
    cols, types = engine.get_column_metadata(batch)
    assert cols == ["TENANT"]
    assert types["tenant"] == "STRING"
