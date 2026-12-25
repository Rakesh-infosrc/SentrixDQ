"""Concurrency and session reuse tests for DatabricksConnectSessionManager."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

from app.core.config import Settings
from app.services.databricks.connect_session import (
    DatabricksConnectSessionManager,
    reset_connect_session_manager,
)


@patch("app.services.databricks.connect_session._create_remote_spark")
@patch("app.services.databricks.connect_session._load_connection_credentials")
def test_concurrent_get_session_reuses_single_spark(mock_load_creds, mock_create_spark):
    reset_connect_session_manager()
    manager = DatabricksConnectSessionManager()
    settings = Settings.model_construct(dq_spark_execution_enabled=True, dq_spark_session_retries=2)
    mock_load_creds.return_value = {"server_hostname": "h", "access_token": "t"}
    spark = MagicMock(name="spark")
    mock_create_spark.return_value = spark

    errors: list[Exception] = []
    sessions: list[object] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        try:
            barrier.wait(timeout=5)
            sessions.append(manager.get_session("conn-a", settings=settings))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    assert len(sessions) == 8
    assert all(s is spark for s in sessions)
    assert mock_create_spark.call_count == 1
    assert manager.session_count() == 1
    reset_connect_session_manager()


@patch("app.services.databricks.connect_session._create_remote_spark")
@patch("app.services.databricks.connect_session._load_connection_credentials")
def test_session_count_drops_after_close_all(mock_load_creds, mock_create_spark):
    reset_connect_session_manager()
    manager = DatabricksConnectSessionManager()
    settings = Settings.model_construct(dq_spark_execution_enabled=True)
    mock_load_creds.return_value = {"server_hostname": "h", "access_token": "t"}
    mock_create_spark.return_value = MagicMock(name="spark")

    manager.get_session("conn-a", settings=settings)
    manager.get_session("conn-b", settings=settings)
    assert manager.session_count() == 2

    manager.close_all()
    assert manager.session_count() == 0
    reset_connect_session_manager()


@patch("app.services.databricks.connect_session._create_remote_spark")
@patch("app.services.databricks.connect_session._load_connection_credentials")
def test_create_retries_on_transient_failure(mock_load_creds, mock_create_spark):
    reset_connect_session_manager()
    manager = DatabricksConnectSessionManager()
    settings = Settings.model_construct(dq_spark_execution_enabled=True, dq_spark_session_retries=3)
    mock_load_creds.return_value = {"server_hostname": "h", "access_token": "t"}
    spark = MagicMock(name="spark")
    from app.services.databricks.connect_session import DatabricksConnectError

    mock_create_spark.side_effect = [
        DatabricksConnectError("transient"),
        spark,
    ]

    result = manager.get_session("conn-a", settings=settings)
    assert result is spark
    assert mock_create_spark.call_count == 2
    reset_connect_session_manager()
