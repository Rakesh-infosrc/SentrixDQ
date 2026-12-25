from __future__ import annotations

import json
from enum import Enum
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict



class Environment(str, Enum):
    DEV = "DEV"
    DEMO = "DEMO"
    QA = "QA"
    PROD = "PROD"
    STAGING = "staging"


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = Field(
        default="dq-observability-backend", validation_alias="SERVICE_NAME"
    )
    environment: Environment = Field(default=Environment.DEV, validation_alias="ENVIRONMENT")

    # If not set, defaults based on `environment`
    log_level: str | None = Field(default=None, validation_alias="LOG_LEVEL")

    host: str = Field(default="0.0.0.0", validation_alias="HOST")
    port: int = Field(default=8002, validation_alias="PORT")
    databricks_app_port: int | None = Field(default=None, validation_alias="DATABRICKS_APP_PORT")
    frontend_dist_path: str | None = Field(default=None, validation_alias="FRONTEND_DIST_PATH")

    # CORS - stored as string to avoid pydantic-settings JSON parsing issues
    cors_allow_origins_raw: str | None = Field(
        default=None, validation_alias="CORS_ALLOW_ORIGINS", exclude=True
    )

    # Credentials encryption
    credentials_encryption_key: str | None = Field(
        default=None, validation_alias="CREDENTIALS_ENCRYPTION_KEY"
    )

    # Looker Studio OAuth (GCP Integrations Step 4)
    looker_studio_oauth_redirect_uri: str | None = Field(
        default=None,
        validation_alias="LOOKER_STUDIO_OAUTH_REDIRECT_URI",
        description="Exact callback URL registered in Google Cloud OAuth client.",
    )
    frontend_base_url: str | None = Field(
        default=None,
        validation_alias="FRONTEND_BASE_URL",
        description="UI origin for post-OAuth redirect (e.g. http://localhost:8080).",
    )

    # Auth configuration
    access_token_expire_minutes: int = Field(
        default=15, validation_alias="ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    session_cookie_secure: bool = Field(
        default=False, validation_alias="SESSION_COOKIE_SECURE"
    )
    disable_auth: bool | None = Field(
        default=None,
        validation_alias="DISABLE_AUTH",
        description="Skip JWT login (defaults to true when ENVIRONMENT=DEMO).",
    )

    # Database configuration (Cloud SQL / Postgres / SQLite)
    db_type: str = Field(default="local", validation_alias="DB_TYPE")
    sqlite_url: str = Field(default="sqlite:///./data-sentinel.db", validation_alias="SQLITE_URL")
    postgres_url: str | None = Field(default=None, validation_alias="POSTGRES_URL")
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")

    # Anomaly detection
    anomaly_score_drop_threshold: float = Field(
        default=10.0, validation_alias="ANOMALY_SCORE_DROP_THRESHOLD"
    )

    # Feature flags (safe defaults)
    enable_s3_history: bool = Field(default=True, validation_alias="ENABLE_S3_HISTORY")
    enable_sqlite_rule_history_fallback: bool = Field(
        default=False,
        validation_alias="ENABLE_SQLITE_RULE_HISTORY_FALLBACK",
        description="When true, fall back to local rule_results.db if Databricks Delta writes fail.",
    )
    enable_anomaly_detection: bool = Field(
        default=True, validation_alias="ENABLE_ANOMALY_DETECTION"
    )
    enable_background_scheduler: bool = Field(
        default=True, validation_alias="ENABLE_BACKGROUND_SCHEDULER"
    )

    # Dashboard lineage → Firestore (Business Impact read model)
    enable_lineage_scheduled_full_refresh: bool = Field(
        default=False,
        validation_alias="ENABLE_LINEAGE_SCHEDULED_FULL_REFRESH",
        description="When true with ENABLE_BACKGROUND_SCHEDULER, register nightly (cron) full Lakeview extraction.",
    )
    lineage_full_refresh_cron: str = Field(
        default="0 2 * * *",
        validation_alias="LINEAGE_FULL_REFRESH_CRON",
        description=(
            "Cron for scheduled full lineage (minute hour day month dow), "
            "interpreted in LINEAGE_FULL_REFRESH_TIMEZONE (e.g. Asia/Kolkata for overnight IST)."
        ),
    )
    lineage_full_refresh_timezone: str = Field(
        default="UTC",
        validation_alias="LINEAGE_FULL_REFRESH_TIMEZONE",
        description="IANA timezone for LINEAGE_FULL_REFRESH_CRON (e.g. Asia/Kolkata).",
    )
    enable_lineage_scheduled_on_api: bool = Field(
        default=True,
        validation_alias="ENABLE_LINEAGE_SCHEDULED_ON_API",
        description=(
            "When false, the FastAPI process does not register the lineage cron "
            "(use a dedicated worker or Cloud Scheduler HTTP instead)."
        ),
    )
    business_pipeline_uc_fallback_on_get: bool = Field(
        default=True,
        validation_alias="BUSINESS_PIPELINE_UC_FALLBACK_ON_GET",
        description=(
            "When false, GET /api/business/pipeline never queries Unity Catalog on cache miss. "
            "BigQuery uses JOBS/snapshot pipeline discovery instead. Prefer false in prod."
        ),
    )
    lineage_global_extraction_overlap_skip_sec: int = Field(
        default=7200,
        validation_alias="LINEAGE_GLOBAL_OVERLAP_SKIP_SEC",
        description="Skip starting global extraction if another is still 'running' and younger than this many seconds.",
    )
    lineage_stale_lock_takeover_sec: int = Field(
        default=21600,
        validation_alias="LINEAGE_STALE_LOCK_TAKEOVER_SEC",
        description="If global extraction stuck in 'running' longer than this, allow a new run to start.",
    )
    lineage_table_refresh_cooldown_sec: int = Field(
        default=900,
        validation_alias="LINEAGE_TABLE_REFRESH_COOLDOWN_SEC",
        description="Minimum seconds between overlapping refresh-single-table runs for the same asset.",
    )

    # Security token for external scheduler triggers (Cloud Scheduler)
    scheduler_secret_token: str | None = Field(
        default=None, validation_alias="SCHEDULER_SECRET_TOKEN"
    )

    scheduler_health_check_timeout: int = Field(
        default=10, validation_alias="SCHEDULER_HEALTH_CHECK_TIMEOUT"
    )

    # AI (optional)
    ai_provider: str = Field(default="deterministic", validation_alias="AI_PROVIDER")

    # Local development
    use_local_secrets: bool = Field(default=True, validation_alias="USE_LOCAL_SECRETS")

    # Dynamic rule SQL engine (Phase 3 — template resolution at execution)
    rule_sql_template_engine_enabled: bool = Field(
        default=True,
        validation_alias="RULE_SQL_TEMPLATE_ENGINE_ENABLED",
        description="When true, QueryExpectations with {{placeholders}} resolve via dynamic_rule_sql before warehouse execution.",
    )
    rule_engine_default_tz: str = Field(
        default="UTC",
        validation_alias="RULE_ENGINE_DEFAULT_TZ",
        description="Default IANA timezone for current_date* expressions when rule meta omits execution_timezone.",
    )

    # DQ execution performance (Phase 1)
    dq_exec_metrics_enabled: bool = Field(
        default=True,
        validation_alias="DQ_EXEC_METRICS_ENABLED",
        description="Emit structured [DQ_METRICS] logs after each table run.",
    )
    dq_skip_running_history: bool = Field(
        default=False,
        validation_alias="DQ_SKIP_RUNNING_HISTORY",
        description=(
            "When true, omit RUNNING execution_events at rule start. "
            "Default false preserves current behavior until UI/scheduler validation completes."
        ),
    )
    dq_async_post_run: bool = Field(
        default=True,
        validation_alias="DQ_ASYNC_POST_RUN",
        description="When true, defer persist/dashboard/alert post-run work to background tasks.",
    )
    dq_bulk_persist_enabled: bool = Field(
        default=True,
        validation_alias="DQ_BULK_PERSIST_ENABLED",
        description=(
            "When true, collect rule artifacts in memory during execution and bulk-persist "
            "at end of run_table_checks. Set false to restore per-rule Delta writes (rollback)."
        ),
    )
    dq_sql_pool_enabled: bool = Field(
        default=True,
        validation_alias="DQ_SQL_POOL_ENABLED",
        description="Reuse Databricks SQL Warehouse connections per (host, http_path, token).",
    )
    dq_sql_merge_enabled: bool = Field(
        default=True,
        validation_alias="DQ_SQL_MERGE_ENABLED",
        description="Use MERGE INTO instead of DELETE+INSERT for Delta upserts.",
    )
    dq_metadata_cache_enabled: bool = Field(
        default=True,
        validation_alias="DQ_METADATA_CACHE_ENABLED",
        description="TTL in-process cache for table configs, rules, and connections.",
    )
    dq_metadata_cache_ttl_seconds: int = Field(
        default=60,
        validation_alias="DQ_METADATA_CACHE_TTL_SECONDS",
        ge=5,
        le=3600,
        description="Legacy fallback TTL for metadata cache entries (seconds).",
    )
    dq_cache_provider: str = Field(
        default="memory",
        validation_alias="DQ_CACHE_PROVIDER",
        description="Metadata cache provider: memory or redis (stub).",
    )
    dq_cache_ttl_connections: int = Field(default=300, validation_alias="DQ_CACHE_TTL_CONNECTIONS", ge=5, le=86400)
    dq_cache_ttl_catalog: int = Field(default=300, validation_alias="DQ_CACHE_TTL_CATALOG", ge=5, le=86400)
    dq_cache_ttl_rules: int = Field(default=120, validation_alias="DQ_CACHE_TTL_RULES", ge=5, le=86400)
    dq_cache_ttl_table_config: int = Field(default=120, validation_alias="DQ_CACHE_TTL_TABLE_CONFIG", ge=5, le=86400)
    dq_cache_ttl_schedules: int = Field(default=60, validation_alias="DQ_CACHE_TTL_SCHEDULES", ge=5, le=86400)
    dq_cache_ttl_dashboard: int = Field(default=30, validation_alias="DQ_CACHE_TTL_DASHBOARD", ge=5, le=86400)
    dq_cache_ttl_execution_summary: int = Field(
        default=15, validation_alias="DQ_CACHE_TTL_EXECUTION_SUMMARY", ge=5, le=86400
    )
    dq_cache_ttl_execution_history: int = Field(
        default=30, validation_alias="DQ_CACHE_TTL_EXECUTION_HISTORY", ge=5, le=86400
    )
    dq_cache_ttl_discovery: int = Field(default=300, validation_alias="DQ_CACHE_TTL_DISCOVERY", ge=5, le=86400)
    dq_cache_ttl_scope: int = Field(default=300, validation_alias="DQ_CACHE_TTL_SCOPE", ge=5, le=86400)
    dq_cache_refresh_max_workers: int = Field(
        default=4, validation_alias="DQ_CACHE_REFRESH_MAX_WORKERS", ge=1, le=32
    )
    dq_cache_refresh_timeout_sec: int = Field(
        default=60, validation_alias="DQ_CACHE_REFRESH_TIMEOUT_SEC", ge=5, le=600
    )
    dq_cache_refresh_retry_seconds: int = Field(
        default=30, validation_alias="DQ_CACHE_REFRESH_RETRY_SECONDS", ge=5, le=600
    )
    dq_cache_refresh_max_retries: int = Field(
        default=3, validation_alias="DQ_CACHE_REFRESH_MAX_RETRIES", ge=0, le=10
    )
    dq_cache_max_entries: int = Field(default=10000, validation_alias="DQ_CACHE_MAX_ENTRIES", ge=100, le=1000000)
    dq_cache_stale_max_seconds: int = Field(
        default=3600, validation_alias="DQ_CACHE_STALE_MAX_SECONDS", ge=60, le=86400
    )
    dq_cache_warm_on_startup: bool = Field(
        default=False,
        validation_alias="DQ_CACHE_WARM_ON_STARTUP",
        description="Warm frequently-used metadata in background on startup.",
    )
    dq_cache_warm_table_limit: int = Field(
        default=5, validation_alias="DQ_CACHE_WARM_TABLE_LIMIT", ge=1, le=50
    )
    dq_partial_rule_sync: bool = Field(
        default=True,
        validation_alias="DQ_PARTIAL_RULE_SYNC",
        description="Sync only changed rule_ids to config.rules instead of full table rewrite.",
    )
    dq_persist_async: bool = Field(
        default=True,
        validation_alias="DQ_PERSIST_ASYNC",
        description="Defer bulk persistence to background worker after rule execution completes.",
    )
    dq_persist_retry_max: int = Field(
        default=3,
        validation_alias="DQ_PERSIST_RETRY_MAX",
        ge=1,
        le=10,
        description="Max retry attempts for async persistence worker.",
    )
    dq_persist_retry_base_ms: int = Field(
        default=500,
        validation_alias="DQ_PERSIST_RETRY_BASE_MS",
        ge=100,
        le=30000,
        description="Base backoff (ms) for async persistence retries.",
    )
    dq_spark_result_persist_enabled: bool = Field(
        default=False,
        validation_alias="DQ_SPARK_RESULT_PERSIST_ENABLED",
        description=(
            "Phase 5 conditional: persist rule results via Spark Delta writes. "
            "Enable only when Decision Gate shows SQL persist remains a bottleneck."
        ),
    )

    # DQ Spark execution (Phase 2a — disabled by default; routing not wired in dq_runner until 2c)
    dq_spark_execution_enabled: bool = Field(
        default=False,
        validation_alias="DQ_SPARK_EXECUTION_ENABLED",
        description="Global kill switch for Databricks Connect + GE Spark execution.",
    )
    dq_spark_fallback_sql: bool = Field(
        default=True,
        validation_alias="DQ_SPARK_FALLBACK_SQL",
        description="When true, retry failed Spark rules on SQL Warehouse (used in Phase 2b+).",
    )
    dq_spark_cache_df: bool = Field(
        default=False,
        validation_alias="DQ_SPARK_CACHE_DF",
        description="When true, cache Spark DataFrame after table load in SparkExecutionEngine.",
    )
    dq_spark_rule_allowlist: str = Field(
        default="",
        validation_alias="DQ_SPARK_RULE_ALLOWLIST",
        description="Comma-separated expectation names allowed on Spark when non-empty.",
    )
    dq_spark_auto_routing_enabled: bool = Field(
        default=True,
        validation_alias="DQ_SPARK_AUTO_ROUTING_ENABLED",
        description=(
            "When true, route eligible rules to Spark only when table rule count meets "
            "DQ_SPARK_AUTO_ROUTING_MIN_RULES (Databricks + Spark enabled). "
            "When false, per-rule Spark routing applies without the threshold."
        ),
    )
    dq_spark_auto_routing_min_rules: int = Field(
        default=5,
        validation_alias="DQ_SPARK_AUTO_ROUTING_MIN_RULES",
        ge=1,
        description="Minimum rule count for automatic Spark routing (default 5, benchmark break-even).",
    )
    dq_spark_session_ttl_seconds: int = Field(
        default=900,
        validation_alias="DQ_SPARK_SESSION_TTL_SECONDS",
        ge=60,
        description="TTL for cached Databricks Connect sessions per connection (seconds).",
    )
    dq_spark_session_retries: int = Field(
        default=2,
        validation_alias="DQ_SPARK_SESSION_RETRIES",
        ge=1,
        le=5,
        description="Retry attempts when opening a Connect session fails transiently.",
    )

    # Phase 2 — optional Redis (Memorystore / ElastiCache). API remains functional when disabled.
    redis_url: str | None = Field(default=None, validation_alias="REDIS_URL")
    redis_enabled: bool = Field(default=False, validation_alias="REDIS_ENABLED")
    redis_socket_timeout_sec: float = Field(default=2.0, validation_alias="REDIS_SOCKET_TIMEOUT_SEC")
    redis_drilldown_ttl_seconds: int = Field(
        default=180,
        validation_alias="REDIS_DRILLDOWN_TTL_SECONDS",
        description="TTL for full asset drilldown JSON blob in Redis (seconds).",
    )
    redis_business_tab_ttl_seconds: int = Field(
        default=600,
        validation_alias="REDIS_BUSINESS_TAB_TTL_SECONDS",
        description="TTL for business impact + pipeline JSON in Redis (seconds).",
    )
    governance_warmup_on_hub_sync: bool = Field(
        default=False,
        validation_alias="GOVERNANCE_WARMUP_ON_HUB_SYNC",
        description="When true, POST /dashboard/governance/warm-assets may be triggered from hub sync (client opt-in).",
    )
    governance_warmup_max_concurrent: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias="GOVERNANCE_WARMUP_MAX_CONCURRENT",
        description="Max assets warmed in parallel during governance warmup (Phase 4).",
    )

    catalog_read_mode: str = Field(
        default="inventory",
        validation_alias="CATALOG_READ_MODE",
        description="Asset catalog browse: inventory | legacy | inventory_with_legacy_fallback",
    )
    catalog_stale_hours: int = Field(
        default=24,
        validation_alias="CATALOG_STALE_HOURS",
        description="Hours after last_discovered_at before UI shows stale inventory warning.",
    )

    # Phase 2 — hot path: no synchronous warehouse compute when false (Redis/Firestore only + async refresh).
    allow_drilldown_live_compute: bool = Field(
        default=True,
        validation_alias="ALLOW_DRILLDOWN_LIVE_COMPUTE",
        description="When false, drilldown resolver never calls compute_asset_governance_summary on the request thread; serves cache/stale/empty and enqueues refresh.",
    )
    drilldown_refresh_use_pubsub: bool = Field(
        default=False,
        validation_alias="DRILLDOWN_REFRESH_USE_PUBSUB",
        description="When true with PUBSUB_DRILLDOWN_REFRESH_TOPIC, publish refresh requests instead of only BackgroundTasks.",
    )
    drilldown_refresh_allow_background_fallback: bool = Field(
        default=True,
        validation_alias="DRILLDOWN_REFRESH_ALLOW_BACKGROUND_FALLBACK",
        description=(
            "When true (default), failed or skipped Pub/Sub publish falls back to BackgroundTasks refresh. "
            "Set false in production with workers subscribed so the API never runs in-process refresh."
        ),
    )

    # Phase 3 — lineage GET path: no synchronous Unity Catalog when false (Redis / lineage_snapshots + async refresh).
    lineage_uc_fallback_on_get: bool = Field(
        default=False,
        validation_alias="LINEAGE_UC_FALLBACK_ON_GET",
        description=(
            "When false, GET /api/kpi/lineage never queries Unity Catalog (Databricks-only). "
            "BigQuery always uses snapshot serving regardless of this flag. "
            "Deprecated for multi-warehouse prod: prefer false and rely on lineage_snapshots."
        ),
    )
    lineage_enrich_on_get: bool = Field(
        default=False,
        validation_alias="LINEAGE_ENRICH_ON_GET",
        description=(
            "When false, GET /api/kpi/lineage does not query Postgres per neighbor table; "
            "uses neighbor_stats from lineage_snapshots when present. Prefer false in prod."
        ),
    )
    lineage_refresh_use_pubsub: bool = Field(
        default=False,
        validation_alias="LINEAGE_REFRESH_USE_PUBSUB",
        description="When true with PUBSUB_LINEAGE_REFRESH_TOPIC, publish lineage refresh events from GET path.",
    )
    lineage_refresh_allow_background_fallback: bool = Field(
        default=True,
        validation_alias="LINEAGE_REFRESH_ALLOW_BACKGROUND_FALLBACK",
        description="When false, lineage refresh does not fall back to BackgroundTasks if Pub/Sub publish fails.",
    )
    redis_lineage_ttl_seconds: int = Field(
        default=300,
        validation_alias="REDIS_LINEAGE_TTL_SECONDS",
        description="TTL for lineage snapshot JSON in Redis (seconds).",
    )
    lineage_snapshot_ttl_seconds: int = Field(
        default=86400,
        validation_alias="LINEAGE_SNAPSHOT_TTL_SECONDS",
        description="Advisory freshness window for lineage_snapshots (seconds). Default 24h.",
    )
    lineage_bq_bulk_max_tables: int = Field(
        default=500,
        validation_alias="LINEAGE_BQ_BULK_MAX_TABLES",
        description="Max tables per BigQuery connection bulk lineage refresh.",
    )
    lineage_bq_bulk_delay_seconds: float = Field(
        default=0.5,
        validation_alias="LINEAGE_BQ_BULK_DELAY_SECONDS",
        description="Pause between inline per-table BQ lineage refreshes (seconds).",
    )

    redis_upstream_health_ttl_seconds: int = Field(
        default=300,
        validation_alias="REDIS_UPSTREAM_HEALTH_TTL_SECONDS",
        description="TTL for upstream-health JSON in Redis (seconds).",
    )
    upstream_health_snapshot_ttl_seconds: int = Field(
        default=600,
        validation_alias="UPSTREAM_HEALTH_SNAPSHOT_TTL_SECONDS",
        description="Advisory freshness window for Firestore upstream_health_snapshots (seconds).",
    )

    # Phase 3b — column lineage GET: snapshot-first when false (Redis / column_lineage_snapshots + async refresh).
    column_lineage_uc_fallback_on_get: bool = Field(
        default=True,
        validation_alias="COLUMN_LINEAGE_UC_FALLBACK_ON_GET",
        description=(
            "When false, GET /api/kpi/lineage/columns never queries Unity Catalog. "
            "BigQuery always uses column_lineage_snapshots regardless. Prefer false in prod."
        ),
    )
    column_lineage_refresh_use_pubsub: bool = Field(
        default=False,
        validation_alias="COLUMN_LINEAGE_REFRESH_USE_PUBSUB",
        description="When true with PUBSUB_COLUMN_LINEAGE_REFRESH_TOPIC, publish column lineage refresh from GET path.",
    )
    column_lineage_refresh_allow_background_fallback: bool = Field(
        default=True,
        validation_alias="COLUMN_LINEAGE_REFRESH_ALLOW_BACKGROUND_FALLBACK",
        description="When false, column lineage refresh does not fall back to BackgroundTasks if Pub/Sub publish fails.",
    )
    redis_column_lineage_ttl_seconds: int = Field(
        default=300,
        validation_alias="REDIS_COLUMN_LINEAGE_TTL_SECONDS",
        description="TTL for column lineage snapshot JSON in Redis (seconds).",
    )
    column_lineage_snapshot_ttl_seconds: int = Field(
        default=600,
        validation_alias="COLUMN_LINEAGE_SNAPSHOT_TTL_SECONDS",
        description="Advisory freshness window for Firestore column_lineage_snapshots (seconds).",
    )

    # Snapshot freshness intelligence (additive; disabled by default).
    freshness_metadata_write: bool = Field(
        default=False,
        validation_alias="FRESHNESS_METADATA_WRITE",
        description="When true, lineage snapshot writes include bounded freshness metadata fields.",
    )
    freshness_evaluator_enabled: bool = Field(
        default=False,
        validation_alias="FRESHNESS_EVALUATOR_ENABLED",
        description="When true, freshness_evaluator_worker may run batch scoring against lineage_snapshots.",
    )
    freshness_evaluator_batch_size: int = Field(
        default=50,
        validation_alias="FRESHNESS_EVALUATOR_BATCH_SIZE",
        description="Max lineage snapshot documents processed per evaluator batch (hard-capped in store).",
    )
    freshness_evaluator_sla_warn_ratio: float = Field(
        default=0.85,
        validation_alias="FRESHNESS_EVALUATOR_SLA_WARN_RATIO",
        description="Age/SLA ratio at or above this counts as 'near' for ds_freshness_sla_breached_total telemetry.",
    )
    freshness_evaluator_publish_refresh: bool = Field(
        default=False,
        validation_alias="FRESHNESS_EVALUATOR_PUBLISH_REFRESH",
        description="When true, evaluator may publish lineage refresh Pub/Sub messages for near-breach docs (use with care).",
    )
    refresh_priority_enqueue: bool = Field(
        default=False,
        validation_alias="REFRESH_PRIORITY_ENQUEUE",
        description="When true, lineage/drilldown/column refresh publishes add priority/reason Pub/Sub attributes.",
    )

    # Proactive cache warmup (additive; separate Pub/Sub topic).
    warmup_publish_enabled: bool = Field(
        default=False,
        validation_alias="WARMUP_PUBLISH_ENABLED",
        description="When true, API/services may publish cache_warmup Pub/Sub messages.",
    )
    warmup_worker_enabled: bool = Field(
        default=False,
        validation_alias="WARMUP_WORKER_ENABLED",
        description="When false, cache_warmup_worker exits immediately (safe rollout).",
    )
    warmup_hotset_max_entries: int = Field(
        default=5000,
        validation_alias="WARMUP_HOTSET_MAX_ENTRIES",
        description="Max entries in Redis warmup hot-set ZSET.",
    )
    warmup_worker_concurrency: int = Field(
        default=4,
        validation_alias="WARMUP_WORKER_CONCURRENCY",
        description="Max concurrent warmup materialize jobs per worker process.",
    )
    warmup_inflight_lock_sec: int = Field(
        default=120,
        validation_alias="WARMUP_INFLIGHT_LOCK_SEC",
        description="Redis NX lock TTL for deduping overlapping warmup of the same asset hash.",
    )

    # Incremental lineage (delta queue; falls back to full refresh when needed).
    lineage_partitions_enabled: bool = Field(
        default=False,
        validation_alias="LINEAGE_PARTITIONS_ENABLED",
        description="When true, lineage_delta_service may emit bounded partition ids.",
    )
    lineage_delta_enabled: bool = Field(
        default=False,
        validation_alias="LINEAGE_DELTA_ENABLED",
        description="When false, incremental_lineage_worker is a no-op at startup.",
    )
    lineage_delta_max_partitions: int = Field(
        default=8,
        validation_alias="LINEAGE_DELTA_MAX_PARTITIONS",
        description="Max partitions per delta job before forcing full lineage refresh.",
    )
    lineage_delta_max_hops: int = Field(
        default=2,
        validation_alias="LINEAGE_DELTA_MAX_HOPS",
        description="Bounded hop radius for incremental lineage traversal hints.",
    )

    # Redis scalability (optional encodings / batching).
    redis_compression: bool = Field(
        default=False,
        validation_alias="REDIS_COMPRESSION",
        description="When true, large drilldown Redis payloads may be zlib-compressed (ASCII envelope).",
    )
    redis_compression_min_bytes: int = Field(
        default=2048,
        validation_alias="REDIS_COMPRESSION_MIN_BYTES",
        description="Minimum serialized JSON size before compression is attempted.",
    )
    redis_compression_algorithm: str = Field(
        default="zlib",
        validation_alias="REDIS_COMPRESSION_ALGORITHM",
        description="zlib or lz4 (lz4 requires lz4 package).",
    )
    redis_pipeline_batch: bool = Field(
        default=False,
        validation_alias="REDIS_PIPELINE_BATCH",
        description="When true, callers may batch Redis SETEX via redis_pipeline helpers.",
    )
    redis_pipeline_batch_size: int = Field(
        default=32,
        validation_alias="REDIS_PIPELINE_BATCH_SIZE",
        description="Max commands per pipeline flush.",
    )

    # Platform (databricks | gcp | local)
    platform: str = Field(default="databricks", validation_alias="PLATFORM")

    # Databricks Apps workspace identity (auto-detected when DATABRICKS_CLIENT_ID is injected).
    workspace_identity_enabled: bool | None = Field(
        default=None,
        validation_alias="WORKSPACE_IDENTITY_ENABLED",
        description="When true, use Databricks App SP + forwarded user token instead of PAT onboarding.",
    )
    workspace_identity_dev_simulate: bool = Field(
        default=False,
        validation_alias="WORKSPACE_IDENTITY_DEV_SIMULATE",
        description="Local dev: accept X-Workspace-User headers without Databricks Apps runtime.",
    )

    # Default Super Admin Seeding
    default_admin_username: str = Field(
        default="admin", validation_alias="DEFAULT_ADMIN_USERNAME"
    )
    default_admin_password: str = Field(
        default="admin123", validation_alias="DEFAULT_ADMIN_PASSWORD"
    )

    @property
    def auth_bypass_enabled(self) -> bool:
        # DQ Demo client preview — no login gate when ENVIRONMENT=DEMO.
        if self.environment == Environment.DEMO:
            return True
        if self.disable_auth is not None:
            return self.disable_auth
        return False

    @property
    def cors_allow_origins(self) -> list[str]:
        """
        Parse CORS_ALLOW_ORIGINS from string (comma-separated or JSON list) to list.
        Accepts:
        - JSON list: '["http://localhost:5173"]'
        - Comma-separated string: 'http://localhost:5173,http://localhost:3000'
        """
        if not self.cors_allow_origins_raw:
            return []
        
        v = self.cors_allow_origins_raw.strip()
        if not v:
            return []
        
        # Try JSON first
        if v.startswith("["):
            try:
                arr = json.loads(v)
                if isinstance(arr, list):
                    return [str(x).strip() for x in arr if str(x).strip()]
            except Exception:
                pass
        
        # Fall back to comma-separated
        return [p.strip() for p in v.split(",") if p.strip()]

    @property
    def effective_log_level(self) -> str:
        if self.log_level:
            return self.log_level
        return "DEBUG" if self.environment == Environment.DEV else "INFO"

    @property
    def listen_port(self) -> int:
        """Port for uvicorn; prefers DATABRICKS_APP_PORT in Databricks Apps runtime."""
        return int(self.databricks_app_port or self.port)

    @property
    def gcp(self):
        """
        Access GCP settings (Firestore/GCS/SecretManager prefixes, region, etc.).
        """
        from app.core.gcp_config import get_gcp_settings
        return get_gcp_settings()


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance (safe to import anywhere)."""

    return Settings()

