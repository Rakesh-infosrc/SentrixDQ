"""Unity Catalog DDL for the Databricks-native backend provider."""

from __future__ import annotations

from dataclasses import dataclass

from app.providers.databricks.sql_client import DatabricksSqlClient, quote_fqn, quote_identifier


SCHEMAS = (
    "control",
    "config",
    "catalog",
    "results",
    "snapshots",
    "scheduler",
    "audit",
    "artifacts",
)


@dataclass(frozen=True)
class TableSpec:
    schema: str
    name: str
    ddl: str

    def create_statement(self, catalog: str) -> str:
        return self.ddl.format(table=quote_fqn(catalog, self.schema, self.name))


def create_catalog_statement(catalog: str, managed_location: str | None = None) -> str:
    if managed_location:
        escaped = managed_location.replace("'", "''")
        return f"CREATE CATALOG IF NOT EXISTS {quote_identifier(catalog)} MANAGED LOCATION '{escaped}'"
    return f"CREATE CATALOG IF NOT EXISTS {quote_identifier(catalog)}"


def create_schema_statement(catalog: str, schema: str) -> str:
    return f"CREATE SCHEMA IF NOT EXISTS {quote_fqn(catalog, schema)}"


def create_volume_statement(catalog: str, schema: str, volume: str) -> str:
    return f"CREATE VOLUME IF NOT EXISTS {quote_fqn(catalog, schema, volume)}"


TABLE_SPECS: tuple[TableSpec, ...] = (
    # control
    TableSpec("control", "connections", """
CREATE TABLE IF NOT EXISTS {table} (
  id STRING NOT NULL,
  datasource STRING NOT NULL,
  connection_name STRING,
  environment STRING,
  region STRING,
  description STRING,
  owner_team STRING,
  is_active BOOLEAN,
  test_status STRING,
  test_error STRING,
  test_latency_ms DOUBLE,
  scope_enabled BOOLEAN,
  allowed_databases ARRAY<STRING>,
  allowed_schemas ARRAY<STRING>,
  allowed_tables ARRAY<STRING>,
  allowed_dashboards ARRAY<STRING>,
  storage_mode STRING,
  s3_root STRING,
  catalog_name STRING,
  created_by STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "connection_secrets", """
CREATE TABLE IF NOT EXISTS {table} (
  connection_id STRING NOT NULL,
  connector STRING NOT NULL,
  secret_scope STRING NOT NULL,
  secret_key STRING NOT NULL,
  secret_type STRING,
  version STRING,
  last_changed TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "connection_scopes", """
CREATE TABLE IF NOT EXISTS {table} (
  connection_id STRING NOT NULL,
  scope_enabled BOOLEAN,
  allowed_databases ARRAY<STRING>,
  allowed_schemas ARRAY<STRING>,
  allowed_tables ARRAY<STRING>,
  allowed_dashboards ARRAY<STRING>,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "users", """
CREATE TABLE IF NOT EXISTS {table} (
  user_id STRING NOT NULL,
  username STRING NOT NULL,
  email STRING,
  role STRING,
  is_active BOOLEAN,
  org_id STRING,
  managed_by STRING,
  created_by STRING,
  created_at TIMESTAMP,
  last_login TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "sessions", """
CREATE TABLE IF NOT EXISTS {table} (
  session_id STRING NOT NULL,
  user_id STRING NOT NULL,
  username STRING,
  last_activity TIMESTAMP,
  expires_at TIMESTAMP,
  created_at TIMESTAMP,
  client_ip STRING,
  user_agent STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "user_scopes", """
CREATE TABLE IF NOT EXISTS {table} (
  user_id STRING NOT NULL,
  allowed_datasources ARRAY<STRING>,
  allowed_connections ARRAY<STRING>,
  allowed_tables ARRAY<STRING>,
  allowed_dashboards ARRAY<STRING>,
  org_id STRING,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "teams", """
CREATE TABLE IF NOT EXISTS {table} (
  team_id STRING NOT NULL,
  name STRING,
  connection_id STRING,
  member_ids ARRAY<STRING>,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "apps", """
CREATE TABLE IF NOT EXISTS {table} (
  app_id STRING NOT NULL,
  name STRING,
  connection_id STRING,
  team_owner_id STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "access_requests", """
CREATE TABLE IF NOT EXISTS {table} (
  request_id STRING NOT NULL,
  user_id STRING,
  status STRING,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("control", "granted_scopes", """
CREATE TABLE IF NOT EXISTS {table} (
  grant_id STRING NOT NULL,
  user_id STRING,
  is_active BOOLEAN,
  expires_at TIMESTAMP,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    # config
    TableSpec("config", "table_configs", """
CREATE TABLE IF NOT EXISTS {table} (
  doc_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  version BIGINT,
  updated_at TIMESTAMP,
  updated_by STRING,
  config_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "rules", """
CREATE TABLE IF NOT EXISTS {table} (
  rule_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  lifecycle_status STRING,
  enabled BOOLEAN,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "rule_parameters", """
CREATE TABLE IF NOT EXISTS {table} (
  parameter_id STRING NOT NULL,
  rule_id STRING,
  connection_id STRING,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "schedules", """
CREATE TABLE IF NOT EXISTS {table} (
  doc_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  enabled BOOLEAN,
  frequency STRING,
  cron_expression STRING,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "anomaly_rules", """
CREATE TABLE IF NOT EXISTS {table} (
  anomaly_rule_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  enabled BOOLEAN,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "suggested_rules", """
CREATE TABLE IF NOT EXISTS {table} (
  suggestion_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  status STRING,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("config", "notification_configs", """
CREATE TABLE IF NOT EXISTS {table} (
  config_id STRING NOT NULL,
  connection_id STRING,
  enabled BOOLEAN,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    # catalog
    TableSpec("catalog", "assets", """
CREATE TABLE IF NOT EXISTS {table} (
  asset_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  catalog_name STRING,
  schema_name STRING,
  table_name STRING,
  table_fqn STRING,
  asset_type STRING,
  last_discovered_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "columns", """
CREATE TABLE IF NOT EXISTS {table} (
  column_id STRING NOT NULL,
  asset_id STRING,
  connection_id STRING,
  table_fqn STRING,
  column_name STRING,
  ordinal_position BIGINT,
  data_type STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "profiles", """
CREATE TABLE IF NOT EXISTS {table} (
  profile_id STRING NOT NULL,
  connection_id STRING,
  table_fqn STRING,
  profiled_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "schema_versions", """
CREATE TABLE IF NOT EXISTS {table} (
  schema_version_id STRING NOT NULL,
  connection_id STRING,
  table_fqn STRING,
  version BIGINT,
  observed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "lineage_edges", """
CREATE TABLE IF NOT EXISTS {table} (
  edge_id STRING NOT NULL,
  connection_id STRING,
  source_table STRING,
  target_table STRING,
  edge_type STRING,
  observed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "discovery_runs", """
CREATE TABLE IF NOT EXISTS {table} (
  discovery_run_id STRING NOT NULL,
  connection_id STRING,
  status STRING,
  started_at TIMESTAMP,
  completed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "bi_dashboards", """
CREATE TABLE IF NOT EXISTS {table} (
  connection_id STRING NOT NULL,
  dashboard_id STRING NOT NULL,
  dashboard_title STRING,
  dashboard_url STRING,
  widget_count INT,
  datasource STRING,
  extracted_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("catalog", "bi_dashboard_widgets", """
CREATE TABLE IF NOT EXISTS {table} (
  connection_id STRING NOT NULL,
  dashboard_id STRING NOT NULL,
  widget_id STRING NOT NULL,
  widget_title STRING,
  widget_type STRING,
  sql_text STRING,
  tables_used ARRAY<STRING>,
  datasets ARRAY<STRING>,
  dashboard_title STRING,
  dashboard_url STRING,
  extracted_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    # results
    TableSpec("results", "table_runs", """
CREATE TABLE IF NOT EXISTS {table} (
  run_id STRING NOT NULL,
  execution_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  catalog_name STRING,
  schema_name STRING,
  table_name STRING,
  execution_status STRING,
  total_rules BIGINT,
  passed_rules BIGINT,
  failed_rules BIGINT,
  dq_score DOUBLE,
  started_at TIMESTAMP,
  completed_at TIMESTAMP,
  execution_duration_ms DOUBLE,
  execution_ts TIMESTAMP,
  run_date DATE,
  metadata_json STRING,
  document_json STRING
) USING DELTA
PARTITIONED BY (run_date)
"""),
    TableSpec("results", "rule_results", """
CREATE TABLE IF NOT EXISTS {table} (
  result_id STRING NOT NULL,
  doc_id STRING NOT NULL,
  run_id STRING NOT NULL,
  execution_id STRING NOT NULL,
  rule_id STRING NOT NULL,
  rule_name STRING,
  connection_id STRING,
  datasource STRING,
  catalog_name STRING,
  schema_name STRING,
  table_name STRING,
  column_name STRING,
  rule_type STRING,
  expectation STRING,
  status STRING,
  failed_count BIGINT,
  passed_count BIGINT,
  unexpected_count BIGINT,
  total_count BIGINT,
  execution_time_ms DOUBLE,
  severity STRING,
  execution_ts TIMESTAMP,
  created_at TIMESTAMP,
  result_date DATE,
  details_json STRING,
  document_json STRING
) USING DELTA
PARTITIONED BY (result_date)
"""),
    TableSpec("results", "execution_events", """
CREATE TABLE IF NOT EXISTS {table} (
  event_id STRING NOT NULL,
  run_id STRING NOT NULL,
  rule_id STRING,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  status STRING,
  message STRING,
  event_timestamp TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "failed_samples", """
CREATE TABLE IF NOT EXISTS {table} (
  sample_id STRING NOT NULL,
  result_id STRING,
  run_id STRING,
  execution_id STRING,
  rule_id STRING,
  connection_id STRING,
  table_name STRING,
  failed_record_json STRING,
  artifact_uri STRING,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "incidents", """
CREATE TABLE IF NOT EXISTS {table} (
  incident_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  status STRING,
  severity STRING,
  team_id STRING,
  assigned_user STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "anomalies", """
CREATE TABLE IF NOT EXISTS {table} (
  anomaly_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  metric STRING,
  status STRING,
  severity STRING,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "anomaly_observations", """
CREATE TABLE IF NOT EXISTS {table} (
  observation_id STRING NOT NULL,
  anomaly_rule_id STRING,
  connection_id STRING,
  datasource STRING,
  metric_name STRING,
  status STRING,
  execution_ts TIMESTAMP,
  created_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "table_summaries", """
CREATE TABLE IF NOT EXISTS {table} (
  doc_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  latest_execution_id STRING,
  latest_score DOUBLE,
  latest_dq_score DOUBLE,
  last_run_status STRING,
  last_run_time TIMESTAMP,
  latest_ts TIMESTAMP,
  failed_rules BIGINT,
  fail_count_24h BIGINT,
  incident_count BIGINT,
  anomaly_open_count BIGINT,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("results", "score_history", """
CREATE TABLE IF NOT EXISTS {table} (
  score_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  dq_score DOUBLE,
  recorded_at TIMESTAMP,
  score_date DATE,
  document_json STRING
) USING DELTA
PARTITIONED BY (score_date)
"""),
    TableSpec("results", "execution_metrics", """
CREATE TABLE IF NOT EXISTS {table} (
  metric_id STRING NOT NULL,
  execution_id STRING,
  connection_id STRING,
  metric_name STRING,
  metric_value DOUBLE,
  recorded_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    # snapshots
    TableSpec("snapshots", "widget_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  widget STRING,
  env STRING,
  user_id STRING,
  connection_scope_key STRING,
  table_fqn STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("snapshots", "lineage_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("snapshots", "drilldown_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("snapshots", "executive_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  user_id STRING,
  connection_scope_key STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("snapshots", "upstream_health_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    TableSpec("snapshots", "column_lineage_snapshots", """
CREATE TABLE IF NOT EXISTS {table} (
  snapshot_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  columns_key STRING,
  updated_at TIMESTAMP,
  expires_at TIMESTAMP,
  snapshot_version BIGINT,
  payload_json STRING,
  document_json STRING
) USING DELTA
"""),
    # scheduler
    TableSpec("scheduler", "schedules", """
CREATE TABLE IF NOT EXISTS {table} (
  schedule_id STRING NOT NULL,
  connection_id STRING,
  datasource STRING,
  table_name STRING,
  enabled BOOLEAN,
  cron_expression STRING,
  next_run_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("scheduler", "job_runs", """
CREATE TABLE IF NOT EXISTS {table} (
  job_run_id STRING NOT NULL,
  schedule_id STRING,
  connection_id STRING,
  status STRING,
  started_at TIMESTAMP,
  completed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("scheduler", "queue", """
CREATE TABLE IF NOT EXISTS {table} (
  message_id STRING NOT NULL,
  topic STRING,
  status STRING,
  available_at TIMESTAMP,
  locked_until TIMESTAMP,
  claimed_by STRING,
  attempt_count BIGINT,
  max_attempts BIGINT,
  last_error STRING,
  created_at TIMESTAMP,
  payload_json STRING,
  attributes_json STRING
) USING DELTA
"""),
    TableSpec("scheduler", "locks", """
CREATE TABLE IF NOT EXISTS {table} (
  lock_id STRING NOT NULL,
  owner STRING,
  expires_at TIMESTAMP,
  updated_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("scheduler", "retries", """
CREATE TABLE IF NOT EXISTS {table} (
  retry_id STRING NOT NULL,
  message_id STRING,
  attempt BIGINT,
  next_attempt_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("scheduler", "workflow_state", """
CREATE TABLE IF NOT EXISTS {table} (
  workflow_id STRING NOT NULL,
  workflow_name STRING,
  last_poll_at TIMESTAMP,
  status STRING,
  document_json STRING
) USING DELTA
"""),
    # audit
    TableSpec("audit", "audit_logs", """
CREATE TABLE IF NOT EXISTS {table} (
  audit_id STRING NOT NULL,
  username STRING,
  action STRING,
  object_type STRING,
  object_id STRING,
  event_timestamp TIMESTAMP,
  event_date DATE,
  details STRING,
  document_json STRING
) USING DELTA
PARTITIONED BY (event_date)
"""),
    TableSpec("audit", "query_logs", """
CREATE TABLE IF NOT EXISTS {table} (
  query_id STRING NOT NULL,
  connection_id STRING,
  username STRING,
  query_type STRING,
  executed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("audit", "access_logs", """
CREATE TABLE IF NOT EXISTS {table} (
  access_id STRING NOT NULL,
  username STRING,
  connection_id STRING,
  resource_type STRING,
  resource_id STRING,
  accessed_at TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
    TableSpec("audit", "security_events", """
CREATE TABLE IF NOT EXISTS {table} (
  event_id STRING NOT NULL,
  event_type STRING,
  severity STRING,
  username STRING,
  event_timestamp TIMESTAMP,
  document_json STRING
) USING DELTA
"""),
)


ARTIFACT_VOLUMES = (
    "failed_samples_volume",
    "profiling_reports_volume",
    "lineage_exports_volume",
    "snapshot_payloads_volume",
)

# ---------------------------------------------------------------------------
# Slim product scope: Integration + Asset Catalog + Dashboard + Scheduling.
# Used by per-connection provisioning (test connection success).
# Full TABLE_SPECS / SCHEMAS remain for reference and lazy schema-ensure paths.
# ---------------------------------------------------------------------------

PRODUCT_SCHEMAS = (
    "control",
    "config",
    "catalog",
    "results",
    "snapshots",
    "artifacts",
)

PRODUCT_TABLE_KEYS: frozenset[tuple[str, str]] = frozenset(
    {
        # Integration tab
        ("control", "connections"),
        ("control", "connection_secrets"),
        ("control", "connection_scopes"),
        ("control", "granted_scopes"),
        # Asset Catalog + discovery + scheduling
        ("catalog", "assets"),
        ("catalog", "discovery_runs"),
        ("config", "table_configs"),
        ("config", "rules"),
        ("config", "schedules"),
        # Rule execution + history
        ("results", "table_runs"),
        ("results", "rule_results"),
        ("results", "execution_events"),
        ("results", "failed_samples"),
        ("results", "table_summaries"),
        ("results", "score_history"),
        # Dashboard widget cache + drilldown
        ("snapshots", "widget_snapshots"),
        ("snapshots", "drilldown_snapshots"),
        ("snapshots", "lineage_snapshots"),
        ("snapshots", "upstream_health_snapshots"),
    }
)

PRODUCT_VOLUMES = ("failed_samples_volume",)


def product_table_specs() -> tuple[TableSpec, ...]:
    """Delta tables required for the slim DQ product (three tabs + scheduler)."""
    return tuple(spec for spec in TABLE_SPECS if (spec.schema, spec.name) in PRODUCT_TABLE_KEYS)


def table_spec_for(schema: str, name: str) -> TableSpec | None:
    for spec in TABLE_SPECS:
        if spec.schema == schema and spec.name == name:
            return spec
    return None


_TABLE_ENSURED: set[tuple[str, str, str]] = set()
_SCHEMA_DDL_ENSURED: set[tuple[str, str]] = set()


def mark_catalog_ddl_ensured(catalog: str, *, product_only: bool = False) -> None:
    """Record that provision (or bulk ensure) already created schemas/tables for this catalog."""
    schemas = PRODUCT_SCHEMAS if product_only else SCHEMAS
    specs = product_table_specs() if product_only else TABLE_SPECS
    for schema in schemas:
        _SCHEMA_DDL_ENSURED.add((catalog, schema))
    for spec in specs:
        _TABLE_ENSURED.add((catalog, spec.schema, spec.name))


def clear_ddl_ensure_cache() -> None:
    """Test helper — reset in-process DDL memoization."""
    _TABLE_ENSURED.clear()
    _SCHEMA_DDL_ENSURED.clear()


def ensure_table(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    name: str,
) -> None:
    """Create schema/table if missing (idempotent). Skips DDL when already ensured this process."""
    table_key = (catalog, schema, name)
    if table_key in _TABLE_ENSURED:
        return
    spec = table_spec_for(schema, name)
    if not spec:
        return
    schema_key = (catalog, schema)
    if schema_key not in _SCHEMA_DDL_ENSURED:
        try:
            client.execute(create_catalog_statement(catalog))
        except Exception:
            pass
        client.execute(create_schema_statement(catalog, schema))
        _SCHEMA_DDL_ENSURED.add(schema_key)
    client.execute(spec.create_statement(catalog))
    _TABLE_ENSURED.add(table_key)
