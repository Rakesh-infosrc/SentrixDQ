from __future__ import annotations

from enum import Enum
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(str, Enum):
    DEV = "DEV"
    DEMO = "DEMO"
    QA = "QA"
    PROD = "PROD"
    STAGING = "staging"


class GCPSettings(BaseSettings):
    """
    GCP-related configuration loaded from environment variables and `.env`.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gcp_project_id: str | None = Field(default=None, validation_alias="GCP_PROJECT_ID")
    gcp_region: str | None = Field(default=None, validation_alias="GCP_REGION")
    # Path to the service account JSON for the BACKEND specifically (internal infrastructure)
    gcp_service_account_json: str | None = Field(default=None, validation_alias="GCP_SERVICE_ACCOUNT_JSON")

    gcs_results_bucket: str | None = Field(default=None, validation_alias="GCS_RESULTS_BUCKET")
    gcs_results_prefix: str = Field(
        default="dq-results/", validation_alias="GCS_RESULTS_PREFIX"
    )

    secret_prefix: str = Field(default="dqobs/", validation_alias="SECRET_PREFIX")
    firestore_collection_prefix: str = Field(default="dqobs", validation_alias="FIRESTORE_COLLECTION_PREFIX")
    pubsub_scheduler_topic: str | None = Field(default=None, validation_alias="PUBSUB_SCHEDULER_TOPIC")
    pubsub_drilldown_refresh_topic: str | None = Field(
        default=None,
        validation_alias="PUBSUB_DRILLDOWN_REFRESH_TOPIC",
        description="Topic for asset drilldown snapshot refresh jobs (Phase 2). API publishes; Cloud Run worker subscribes.",
    )
    pubsub_drilldown_refresh_subscription: str | None = Field(
        default=None,
        validation_alias="PUBSUB_DRILLDOWN_REFRESH_SUBSCRIPTION",
        description="Pull / streaming subscriber subscription id (same project as GCP_PROJECT_ID).",
    )
    pubsub_lineage_refresh_topic: str | None = Field(
        default=None,
        validation_alias="PUBSUB_LINEAGE_REFRESH_TOPIC",
        description="Topic for table-level lineage UC refresh jobs (Phase 3).",
    )
    pubsub_lineage_refresh_subscription: str | None = Field(
        default=None,
        validation_alias="PUBSUB_LINEAGE_REFRESH_SUBSCRIPTION",
        description="Subscription id for lineage_refresh_worker.",
    )
    pubsub_column_lineage_refresh_topic: str | None = Field(
        default=None,
        validation_alias="PUBSUB_COLUMN_LINEAGE_REFRESH_TOPIC",
        description="Topic for column-level lineage UC refresh jobs (Phase 3b).",
    )
    pubsub_column_lineage_refresh_subscription: str | None = Field(
        default=None,
        validation_alias="PUBSUB_COLUMN_LINEAGE_REFRESH_SUBSCRIPTION",
        description="Subscription id for column_lineage_refresh_worker.",
    )
    pubsub_cache_warmup_topic: str | None = Field(
        default=None,
        validation_alias="PUBSUB_CACHE_WARMUP_TOPIC",
        description="Topic for proactive cache warmup (drilldown materialize) jobs.",
    )
    pubsub_cache_warmup_subscription: str | None = Field(
        default=None,
        validation_alias="PUBSUB_CACHE_WARMUP_SUBSCRIPTION",
        description="Subscription id for cache_warmup_worker.",
    )
    pubsub_lineage_delta_topic: str | None = Field(
        default=None,
        validation_alias="PUBSUB_LINEAGE_DELTA_TOPIC",
        description="Topic for incremental lineage delta refresh jobs.",
    )
    pubsub_lineage_delta_subscription: str | None = Field(
        default=None,
        validation_alias="PUBSUB_LINEAGE_DELTA_SUBSCRIPTION",
        description="Subscription id for incremental_lineage_worker.",
    )

    environment: Environment = Field(default=Environment.DEV, validation_alias="ENVIRONMENT")
    
    enable_cloud_scheduler: bool = Field(default=True, validation_alias="ENABLE_CLOUD_SCHEDULER")
    enable_inapp_scheduler: bool = Field(default=False, validation_alias="ENABLE_INAPP_SCHEDULER")

    # BigQuery Analytical Store
    bq_dataset_results: str | None = Field(default=None, validation_alias="BQ_DATASET_RESULTS")
    bq_table_results: str = Field(default="dq_results_analytical", validation_alias="BQ_TABLE_RESULTS")

    @field_validator("gcs_results_prefix", "secret_prefix")
    @classmethod
    def _ensure_trailing_slash(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Prefix cannot be empty.")
        return s if s.endswith("/") else f"{s}/"


@lru_cache
def get_gcp_settings() -> GCPSettings:
    return GCPSettings()
