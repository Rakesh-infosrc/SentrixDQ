"""Tests for Databricks custom S3 storage validation."""

from __future__ import annotations

import pytest

from app.services.databricks.storage_validation_service import (
    classify_storage_error,
    normalize_s3_root,
    resolve_s3_root_for_connection,
    _find_external_location,
    _location_covers_path,
)


def test_normalize_s3_root_adds_trailing_slash():
    assert normalize_s3_root("s3://bucket/prefix") == "s3://bucket/prefix/"


def test_normalize_s3_root_rejects_non_s3():
    with pytest.raises(ValueError, match="s3://"):
        normalize_s3_root("https://bucket/prefix")


def test_location_covers_path_prefix():
    assert _location_covers_path("s3://dq-demo-dq-results/dq-demo/", "s3://dq-demo-dq-results/dq-demo/dryrun/")


def test_find_external_location_match():
    rows = [{"name": "dq-demo-external-location", "url": "s3://dq-demo-dq-results/dq-demo/"}]
    found = _find_external_location(rows, "s3://dq-demo-dq-results/dq-demo/dryrun/")
    assert found is not None
    assert found["name"] == "dq-demo-external-location"


def test_classify_external_location_error():
    rem = classify_storage_error("EXTERNAL_LOCATION_DOES_NOT_EXIST")
    assert rem["failed_stage"] == "external_location"
    assert len(rem["steps"]) >= 2


def test_resolve_s3_root_only_from_connection_not_env(monkeypatch):
    monkeypatch.setenv("DATABRICKS_DQ_S3_ROOT", "s3://env-bucket/prefix/")
    from app.core.databricks_config import get_databricks_settings

    get_databricks_settings.cache_clear()
    try:
        assert resolve_s3_root_for_connection({}) is None
        assert resolve_s3_root_for_connection({"s3_root": ""}) is None
        assert resolve_s3_root_for_connection({"s3_root": None}) is None
        assert (
            resolve_s3_root_for_connection({"s3_root": "s3://user-bucket/dq/"})
            == "s3://user-bucket/dq/"
        )
    finally:
        get_databricks_settings.cache_clear()


def test_create_catalog_without_managed_location_uses_default_storage():
    from app.providers.databricks.ddl import create_catalog_statement

    stmt = create_catalog_statement("dq_client")
    assert "MANAGED LOCATION" not in stmt
    assert "CREATE CATALOG IF NOT EXISTS" in stmt


def test_describe_extended_map_parses_storage_root():
    from app.services.databricks.storage_validation_service import _describe_extended_map

    rows = [
        {"info_name": "Catalog Name", "info_value": "dq_data_test"},
        {"info_name": "Storage Root", "info_value": "s3://bucket/dq-demo/abc/"},
    ]
    parsed = _describe_extended_map(rows)
    assert parsed["storage root"] == "s3://bucket/dq-demo/abc/"


def test_confirm_provisioned_catalog_storage_passes_when_paths_match(monkeypatch):
    from app.services.databricks.storage_validation_service import confirm_provisioned_catalog_storage

    class FakeClient:
        def fetch_all(self, statement: str, parameters=None):
            if "DESCRIBE CATALOG EXTENDED" in statement:
                return [
                    {"info_name": "Storage Root", "info_value": "s3://bucket/dq-demo/catid/"}
                ]
            if "DESCRIBE TABLE EXTENDED" in statement:
                return [
                    {
                        "info_name": "Location",
                        "info_value": "s3://bucket/dq-demo/catid/control/connections",
                    }
                ]
            return []

    monkeypatch.setattr(
        "app.services.databricks.storage_validation_service.DatabricksSqlClient",
        lambda **kwargs: FakeClient(),
    )
    out = confirm_provisioned_catalog_storage(
        {"server_hostname": "h", "http_path": "/p", "access_token": "t"},
        catalog_name="dq_data_test",
        expected_s3_root="s3://bucket/dq-demo/",
    )
    assert out["ok"] is True
    assert out["catalog_storage_root"].startswith("s3://bucket/dq-demo/")
    assert any(s["id"] == "storage_confirm" and s["status"] == "passed" for s in out["stages"])
