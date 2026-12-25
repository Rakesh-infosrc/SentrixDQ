from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.models import DatasourceType, ExecutionEngine, TableConfig
from app.services.execution.base import ExecutionEngineAdapter
from app.services.execution.spark_engine import SparkExecutionEngine
from app.services.execution.sql_engine import SqlExecutionEngine
from app.services.platform.store_factory import get_secret_store


@dataclass(frozen=True)
class EngineWiringError(RuntimeError):
    message: str

    def __str__(self) -> str:  # pragma: no cover
        return self.message


def _to_str(v: Any) -> str:
    if v is None:
        return ""
    return str(v)


def _split_table_parts(table_name: str) -> tuple[str | None, str | None, str]:
    """Split table name into (catalog, schema, table)."""
    parts = [p.strip() for p in table_name.strip(".").split(".")]
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return None, parts[0], parts[1]
    return None, None, parts[0] if parts else table_name


def _build_snowflake_sqlalchemy_url(table_config: TableConfig, connection_id: str | None = None) -> tuple[str, str, str]:
    """
    Build Snowflake SQLAlchemy URL using integration connection credentials.
    Requires connection_id to be provided.
    """
    if not connection_id:
        raise EngineWiringError(
            "connection_id is required. Configure and set an active connection in the Integrations tab."
        )
    creds = get_secret_store().load_secret("snowflake", connection_id)
    if not creds:
        raise EngineWiringError(
            f"No credentials found for Snowflake connection_id={connection_id}. "
            "Save credentials in the Integrations tab first."
        )
    # Expected (from UI): account, username, password, warehouse, role
    account = creds.get("account")
    user = creds.get("user") or creds.get("username")
    password = creds.get("password")
    warehouse = creds.get("warehouse")
    role = creds.get("role")
    catalog_from_table, schema_from_table, _ = _split_table_parts(table_config.table_name)
    database = ""
    if not catalog_from_table:
        database = _to_str(creds.get("database")) or ""
        
    schema = ""
    if not schema_from_table:
        schema = _to_str(creds.get("schema")) or ""

    missing = [k for k, v in (("account", account), ("user", user), ("password", password)) if not v]
    if missing:
        raise EngineWiringError(f"Snowflake credentials missing required fields: {', '.join(missing)}")

    try:
        from snowflake.sqlalchemy import URL  # type: ignore
    except Exception:
        # Fallback string format (may still work if dialect is installed).
        # TODO: Prefer installing `snowflake-sqlalchemy` and using URL().
        base = f"snowflake://{user}:{password}@{account}"
        if database and schema:
            base += f"/{database}/{schema}"
        elif database:
            base += f"/{database}"
        params: list[str] = []
        if warehouse:
            params.append(f"warehouse={warehouse}")
        if role:
            params.append(f"role={role}")
        if params:
            base += "?" + "&".join(params)
        return base

    import logging
    logger = logging.getLogger(__name__)
    
    snowflake_url = URL(
        account=_to_str(account),
        user=_to_str(user),
        password=_to_str(password),
        database=database,
        schema=schema,
        warehouse=_to_str(warehouse),
        role=_to_str(role),
    )
    url_str = str(snowflake_url)
    # Log sanitized URL for debugging
    logger.info(f"Generated Snowflake URL for {table_config.table_name}")
    return url_str, database, schema


def _build_databricks_sqlalchemy_url(table_config: TableConfig, connection_id: str | None = None) -> tuple[str, str | None, str | None]:
    """
    Databricks SQLAlchemy URL using the official databricks-sqlalchemy dialect.

    Requires: pip install databricks-sqlalchemy
    URL format: databricks://token:{token}@{host}?http_path={http_path}&catalog=...&schema=...
    Requires connection_id to be provided.
    """
    if not connection_id:
        raise EngineWiringError(
            "connection_id is required. Configure and set an active connection in the Integrations tab."
        )
    creds = get_secret_store().load_secret("databricks", connection_id)
    if not creds:
        raise EngineWiringError(
            f"No credentials found for Databricks connection_id={connection_id}. "
            "Save credentials in the Integrations tab first."
        )
    host = creds.get("server_hostname") or creds.get("host")
    http_path = creds.get("http_path")
    token = creds.get("access_token") or creds.get("token")
    
    # Catalog/Schema precedence: If table name is 3-part, rely on it primarily.
    # Otherwise, use credentials as the 'Scope'.
    catalog_from_table, schema_from_table, _ = _split_table_parts(table_config.table_name)
    
    # DYNAMIC: If table has 3 parts, we ignore the creds catalog to avoid double-prefixing.
    catalog = creds.get("catalog")
    if catalog_from_table:
        catalog = catalog_from_table
        
    schema = creds.get("schema")
    if schema_from_table:
        schema = schema_from_table

    missing = [k for k, v in (("host", host), ("http_path", http_path), ("token", token)) if not v]
    if missing:
        raise EngineWiringError(
            f"Databricks credentials missing required fields for SQL engine: {', '.join(missing)}"
        )

    # Official databricks-sqlalchemy: databricks:// (not databricks+connector)
    url = f"databricks://token:{token}@{host}?http_path={http_path}"
    
    # DYNAMIC FIX: Only set catalog/schema in URL if they are EXPLICITLY in credentials 
    # AND the table name is NOT already a fully qualified path.
    # This prevents 'Double Scoping' (catalog.catalog.schema.table).
    db_catalog = creds.get("catalog")
    db_schema = creds.get("schema")
    
    if not catalog_from_table and db_catalog:
        url += f"&catalog={db_catalog}"
    if not schema_from_table and db_schema:
        url += f"&schema={db_schema}"
        
    return url, catalog or db_catalog, schema or db_schema


def _build_bigquery_sqlalchemy_url(table_config: TableConfig, connection_id: str | None = None) -> tuple[str, dict[str, Any], dict[str, Any], str, str]:
    """
    Build BigQuery SQLAlchemy URL and connect_args.
    Requires connection_id to be provided.
    URL format: bigquery://project-id/dataset-id
    """
    if not connection_id:
        raise EngineWiringError(
            "connection_id is required. Configure and set an active connection in the Integrations tab."
        )
    creds = get_secret_store().load_secret("bigquery", connection_id)
    if not creds:
        raise EngineWiringError(
            f"No credentials found for BigQuery connection_id={connection_id}. "
            "Save credentials in the Integrations tab first."
        )
    
    project = creds.get("project_id")
    if not project:
        raise EngineWiringError("BigQuery credentials missing required field: project_id")

    catalog_from_table, schema_from_table, _ = _split_table_parts(table_config.table_name)
    dataset = creds.get("dataset") or schema_from_table
    
    url = f"bigquery://{project}"
    if dataset:
        url += f"/{dataset}"
        
    connect_args: dict[str, Any] = {}
    create_engine_kwargs: dict[str, Any] = {}
    sa_json = creds.get("service_account_json")
    if sa_json:
        try:
            import json
            if isinstance(sa_json, str):
                credentials_info = json.loads(sa_json)
            else:
                credentials_info = sa_json
            create_engine_kwargs["credentials_info"] = credentials_info
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to parse BigQuery service_account_json: {e}")
    
    return url, connect_args, create_engine_kwargs, project, dataset


def create_execution_engine(table_config: TableConfig, connection_id: str | None = None) -> ExecutionEngineAdapter:
    """
    Factory for execution engines.
    Requires connection_id to be provided for SQL engines (uses integration connection credentials).

    - Snowflake + SQL -> SQLAlchemy engine (snowflake-sqlalchemy URL)
    - Databricks + SQL -> Databricks SQLAlchemy dialect
    - Databricks + Spark -> SparkSession-backed engine (placeholder if not available)
    """

    if table_config.execution_engine == ExecutionEngine.spark:
        return SparkExecutionEngine(connection_id=connection_id)

    if table_config.execution_engine == ExecutionEngine.sql:
        if table_config.datasource == DatasourceType.snowflake:
            url, db, schm = _build_snowflake_sqlalchemy_url(table_config, connection_id)
            return SqlExecutionEngine(sqlalchemy_url=url, context_catalog=db, context_schema=schm)
        if table_config.datasource == DatasourceType.databricks:
            url, cat, schm = _build_databricks_sqlalchemy_url(table_config, connection_id)
            return SqlExecutionEngine(sqlalchemy_url=url, context_catalog=cat, context_schema=schm)
        if table_config.datasource == DatasourceType.bigquery:
            url, connect_args, create_engine_kwargs, proj, ds = _build_bigquery_sqlalchemy_url(table_config, connection_id)
            return SqlExecutionEngine(
                sqlalchemy_url=url, 
                connect_args=connect_args, 
                create_engine_kwargs=create_engine_kwargs,
                context_catalog=proj,
                context_schema=ds
            )
        if table_config.datasource == DatasourceType.aws_athena:
            if not connection_id:
                raise EngineWiringError("connection_id is required for AWS Athena.")
            creds = get_secret_store().load_secret("aws_athena", connection_id) or {}
            region = creds.get("aws_region") or "us-west-2"
            s3_dir = creds.get("s3_staging_dir") or ""
            schm = creds.get("schema_name") or "default"
            url = f"awsathena+rest://athena.{region}.amazonaws.com:443/{schm}?s3_staging_dir={s3_dir}"
            return SqlExecutionEngine(sqlalchemy_url=url, context_catalog=creds.get("catalog_name") or "AwsDataCatalog", context_schema=schm)
        if table_config.datasource == DatasourceType.postgresql:
            if not connection_id:
                raise EngineWiringError("connection_id is required for PostgreSQL.")
            creds = get_secret_store().load_secret("postgresql", connection_id) or {}
            user = creds.get("username") or ""
            pw = creds.get("password") or ""
            host = creds.get("host") or "localhost"
            port = int(creds.get("port") or 5432)
            db = creds.get("database") or "postgres"
            ssl = creds.get("sslmode") or "require"
            url = f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}?sslmode={ssl}"
            return SqlExecutionEngine(sqlalchemy_url=url, context_catalog=db, context_schema=creds.get("schema") or "public")
        if table_config.datasource == DatasourceType.clickhouse:
            if not connection_id:
                raise EngineWiringError("connection_id is required for ClickHouse.")
            creds = get_secret_store().load_secret("clickhouse", connection_id) or {}
            user = creds.get("username") or "default"
            pw = creds.get("password") or ""
            host = creds.get("host") or ""
            port = int(creds.get("port") or 8443)
            db = creds.get("database") or "default"
            url = f"clickhouse+http://{user}:{pw}@{host}:{port}/{db}"
            return SqlExecutionEngine(sqlalchemy_url=url, context_catalog=db, context_schema=db)

        raise EngineWiringError(f"Unsupported datasource for SQL engine: {table_config.datasource.value}")

    raise EngineWiringError(f"Unsupported execution_engine: {table_config.execution_engine.value}")

