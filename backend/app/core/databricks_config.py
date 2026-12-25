"""
Databricks platform configuration.

These settings are used only when ``PLATFORM=databricks``. Workspace host,
warehouse path, and token are not expected in ``.env`` for the normal user
connection flow; those values come from the Databricks connection credentials
saved through the UI. The settings here are non-secret defaults for object
naming and request behavior.
"""

from __future__ import annotations

from functools import lru_cache

from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabricksSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Injected by Databricks Apps runtime (workspace identity).
    host: str | None = Field(default=None, validation_alias="DATABRICKS_HOST")
    http_path: str | None = Field(default=None, validation_alias="DATABRICKS_HTTP_PATH")
    access_token: str | None = Field(default=None, validation_alias="DATABRICKS_TOKEN")
    client_id: str | None = Field(default=None, validation_alias="DATABRICKS_CLIENT_ID")
    client_secret: str | None = Field(default=None, validation_alias="DATABRICKS_CLIENT_SECRET")

    catalog_prefix: str = Field(default="dq", validation_alias="DATABRICKS_DQ_CATALOG_PREFIX")
    catalog_stem: str = Field(
        default="dq_data",
        validation_alias="DATABRICKS_DQ_CATALOG_STEM",
        description="Unity Catalog name stem per connection (suffix is connection id, not display name).",
    )
    default_catalog: str | None = Field(default="dq_bootstrap", validation_alias="DATABRICKS_DQ_CATALOG")
    default_s3_root: str | None = Field(default=None, validation_alias="DATABRICKS_DQ_S3_ROOT")
    secret_scope_prefix: str = Field(
        default="dq",
        validation_alias="DATABRICKS_SECRET_SCOPE_PREFIX",
    )
    workflow_name: str = Field(
        default="data-sentinel-dq-orchestrator",
        validation_alias="DATABRICKS_DQ_WORKFLOW_NAME",
    )
    workflow_job_id: int | None = Field(default=None, validation_alias="DATABRICKS_DQ_WORKFLOW_JOB_ID")

    request_timeout_seconds: int = Field(
        default=30,
        validation_alias="DATABRICKS_REQUEST_TIMEOUT_SECONDS",
    )

    @field_validator("host")
    @classmethod
    def _normalize_host(cls, value: str | None) -> str | None:
        if not value:
            return None
        host = value.strip()
        if not host:
            return None
        if host.startswith("https://"):
            host = host.removeprefix("https://")
        if host.startswith("http://"):
            host = host.removeprefix("http://")
        return host.strip("/")

    @field_validator("default_catalog", "http_path", "access_token", "default_s3_root", "client_id", "client_secret")
    @classmethod
    def _empty_string_as_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = str(value).strip()
        return stripped or None

    @field_validator("workflow_job_id", mode="before")
    @classmethod
    def _empty_job_id_as_none(cls, value: Any) -> int | None:
        if value is None or value == "":
            return None
        return int(value)

    @field_validator("catalog_prefix", "secret_scope_prefix", "catalog_stem")
    @classmethod
    def _normalize_identifier_prefix(cls, value: str) -> str:
        normalized = "".join(ch.lower() if ch.isalnum() else "_" for ch in value.strip())
        normalized = "_".join(part for part in normalized.split("_") if part)
        return normalized or "dq"


@lru_cache
def get_databricks_settings() -> DatabricksSettings:
    return DatabricksSettings()
