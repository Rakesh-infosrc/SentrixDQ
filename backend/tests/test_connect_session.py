"""Unit tests for DatabricksConnectSessionManager (Phase 2a)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.services.databricks.connect_session import (
    DatabricksConnectError,
    DatabricksConnectSessionManager,
    _has_spark_compute_config,
    _normalize_host,
    reset_connect_session_manager,
)


def test_normalize_host_adds_https_scheme():
    assert _normalize_host("adb-123.4.azuredatabricks.net") == "https://adb-123.4.azuredatabricks.net"
    assert _normalize_host("https://adb-123.4.azuredatabricks.net") == "https://adb-123.4.azuredatabricks.net"


def test_has_spark_compute_config_cluster():
    creds = {
        "server_hostname": "adb.example.net",
        "access_token": "pat",
        "cluster_id": "0624-083408-abc",
    }
    assert _has_spark_compute_config(creds) is True


def test_has_spark_compute_config_serverless():
    creds = {"server_hostname": "adb.example.net", "access_token": "pat"}
    assert _has_spark_compute_config(creds) is True


def test_has_spark_compute_config_missing_token():
    assert _has_spark_compute_config({"server_hostname": "h"}) is False


def test_manager_disabled_raises():
    manager = DatabricksConnectSessionManager()
    settings = Settings.model_construct(dq_spark_execution_enabled=False)
    with pytest.raises(DatabricksConnectError, match="disabled"):
        manager.get_session("conn-1", settings=settings)


@patch("app.services.databricks.connect_session._create_remote_spark")
@patch("app.services.databricks.connect_session._load_connection_credentials")
def test_manager_caches_session(mock_load_creds, mock_create_spark):
    reset_connect_session_manager()
    manager = DatabricksConnectSessionManager(session_ttl_seconds=60)
    settings = Settings.model_construct(dq_spark_execution_enabled=True)

    mock_load_creds.return_value = {
        "server_hostname": "adb.example.net",
        "access_token": "pat",
    }
    spark = MagicMock(name="spark")
    mock_create_spark.return_value = spark

    s1 = manager.get_session("conn-a", settings=settings)
    s2 = manager.get_session("conn-a", settings=settings)

    assert s1 is spark
    assert s2 is spark
    mock_create_spark.assert_called_once()
    reset_connect_session_manager()


@patch("app.services.databricks.connect_session._create_remote_spark")
@patch("app.services.databricks.connect_session._load_connection_credentials")
def test_manager_invalidate_forces_recreate(mock_load_creds, mock_create_spark):
    reset_connect_session_manager()
    manager = DatabricksConnectSessionManager()
    settings = Settings.model_construct(dq_spark_execution_enabled=True)
    mock_load_creds.return_value = {"server_hostname": "h", "access_token": "t"}
    mock_create_spark.side_effect = [MagicMock(name="s1"), MagicMock(name="s2")]

    manager.get_session("conn-a", settings=settings)
    manager.invalidate("conn-a")
    manager.get_session("conn-a", settings=settings)

    assert mock_create_spark.call_count == 2
    reset_connect_session_manager()
