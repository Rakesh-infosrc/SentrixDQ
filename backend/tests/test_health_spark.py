"""Health endpoint tests for Spark production readiness."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_spark_endpoint():
    client = TestClient(create_app())
    response = client.get("/api/health/spark")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "dq_spark_execution_enabled" in body
    assert "cached_session_count" in body
    assert "dq_spark_auto_routing_min_rules" in body
