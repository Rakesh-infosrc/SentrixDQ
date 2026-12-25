from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.domain.models import TableConfig
from app.services.execution.base import BatchContext, ExecutionEngineAdapter, compute_partition_window


@dataclass(frozen=True)
class SqlBatch(BatchContext):
    """
    SQL batch context with a concrete query and bind params.

    Note: Great Expectations SQL execution typically uses SQLAlchemy engines + table/query assets.
    This object can be adapted later into a GE BatchRequest / SqlAlchemyBatchData.
    """

    query: str = ""
    params: dict[str, Any] | None = None
    sqlalchemy_url: str | None = None
    connect_args: dict[str, Any] | None = None
    create_engine_kwargs: dict[str, Any] | None = None  # e.g. credentials_info for BigQuery
    # Reuse the execution engine's pooled connection for rule SQL (avoids extra warehouse sessions).
    shared_engine: Any | None = None
    # Populated once per table run (DESCRIBE TABLE) and reused for schema-only rules.
    physical_columns: tuple[str, ...] | None = None
    # Lowercase column name → warehouse data type (from single DESCRIBE per run).
    physical_column_types: dict[str, str] | None = None


class SqlExecutionEngine(ExecutionEngineAdapter):
    def __init__(self, *, 
                 sqlalchemy_url: str, 
                 connect_args: dict[str, Any] | None = None, 
                 create_engine_kwargs: dict[str, Any] | None = None,
                 context_catalog: str | None = None,
                 context_schema: str | None = None) -> None:
        self._sqlalchemy_url = sqlalchemy_url
        self._connect_args = connect_args or {}
        self._create_engine_kwargs = create_engine_kwargs or {}
        self._context_catalog = context_catalog
        self._context_schema = context_schema
        self._engine = None

    def _get_engine(self):
        if self._engine is None:
            try:
                from sqlalchemy import create_engine  # type: ignore
                self._engine = create_engine(
                    self._sqlalchemy_url, 
                    pool_pre_ping=True, 
                    connect_args=self._connect_args,
                    **self._create_engine_kwargs
                )
            except Exception as e:
                raise RuntimeError(f"SQLAlchemy is not available or connection failed: {e!r}") from e
        return self._engine

    def prepare_batch(self, table_config: TableConfig, exec_date: date, run_mode: str) -> SqlBatch:
        pw = None
        where = ""
        params: dict[str, Any] = {}

        if table_config.partition and run_mode == "incremental":
            pw = compute_partition_window(table_config.partition, exec_date)
            where = f" WHERE {pw.column} >= :start_date AND {pw.column} <= :end_date"
            params["start_date"] = pw.start_date
            params["end_date"] = pw.end_date

        # DYNAMIC PATH RESOLUTION: Handle different Catalog/Schema per account
        # Principle: Absolute Path (Table Config) > Session Scope (Integrations)
        from app.services.execution.engine_factory import _split_table_parts
        c_orig, s_orig, t_orig = _split_table_parts(table_config.table_name)
        
        # If the table config ALREADY has a catalog (3 parts), we use it as the absolute path.
        # Otherwise, we see if the Connection context provides one.
        final_catalog = c_orig or self._context_catalog
        final_schema = s_orig or self._context_schema
        final_table = t_orig

        # Reconstruct table path based on final resolved parts
        raw_table_path = final_table
        if final_schema:
            raw_table_path = f"{final_schema}.{raw_table_path}"
        if final_catalog:
            raw_table_path = f"{final_catalog}.{raw_table_path}"

        # Quoting Hierarchy:
        # Databricks and BigQuery: hierarchical backticks `catalog`.`schema`.`table`
        # Snowflake: hierarchical double quotes "DB"."SCHEMA"."TABLE"
        table_name = raw_table_path
        if table_config.datasource.value in ("bigquery", "databricks") and not table_name.startswith("`"):
            parts = table_name.split(".")
            table_name = ".".join([f"`{p}`" for p in parts])
        elif table_config.datasource.value == "snowflake" and not table_name.startswith('"'):
            # Quote parts individually if it's a dotted hierarchy
            parts = table_name.split(".")
            table_name = ".".join([f'"{p}"' for p in parts])

        query = f"SELECT * FROM {table_name}{where}"

        # Ensure engine can be created early (fail-fast).
        _ = self._get_engine()

        return SqlBatch(
            datasource=table_config.datasource,
            execution_engine=table_config.execution_engine,
            table_name=table_config.table_name,
            partition_window=pw,
            query=query,
            params=params or None,
            sqlalchemy_url=self._sqlalchemy_url,
            connect_args=self._connect_args or None,
            create_engine_kwargs=self._create_engine_kwargs or None,
            shared_engine=self._get_engine(),
        )

    def get_column_metadata(self, batch: SqlBatch) -> tuple[list[str], dict[str, str]]:
        """
        Get physical column names and types for the batch (single metadata pass when possible).
        """
        from app.services.execution.run_metrics import get_metrics_collector

        try:
            from sqlalchemy import text
            engine = self._get_engine()
            ds_type = batch.datasource.value if hasattr(batch.datasource, "value") else str(batch.datasource)

            if ds_type in ("databricks", "snowflake"):
                table_name = batch.table_name
                if ds_type == "databricks" and not table_name.startswith("`"):
                    table_name = ".".join([f"`{p}`" for p in table_name.split(".")])
                elif ds_type == "snowflake" and not table_name.startswith('"'):
                    table_name = ".".join([f'"{p}"' for p in table_name.split(".")])

                try:
                    metrics = get_metrics_collector()
                    if metrics is not None:
                        metrics.increment_describe()
                    with engine.connect() as conn:
                        res = conn.execute(text(f"DESCRIBE TABLE {table_name}"))
                        rows = res.fetchall()
                        cols: list[str] = []
                        types: dict[str, str] = {}
                        for r in rows:
                            if not r or not r[0]:
                                continue
                            name = str(r[0]).strip()
                            if name.startswith("#") or name.lower() in (
                                "col_name",
                                "data_type",
                                "comment",
                            ):
                                continue
                            cols.append(name)
                            if len(r) > 1 and r[1] is not None:
                                types[name.lower()] = str(r[1]).strip()
                        if cols:
                            return cols, types
                except Exception:
                    pass

            col_sql = f"SELECT * FROM ({batch.query}) AS _grounding_src LIMIT 0"
            with engine.connect() as conn:
                res = conn.execute(text(col_sql), batch.params or {})
                if hasattr(res, "keys"):
                    names = list(res.keys())
                    return names, {}
        except Exception:
            pass
        return [], {}

    def get_columns(self, batch: SqlBatch) -> list[str]:
        """
        Get physical column names for the batch query (truth/grounding).
        Optimizes for Databricks/Snowflake using native metadata calls where possible
        to avoid 'LIMIT 0' roundtrip overhead on large tables.
        """
        columns, _types = self.get_column_metadata(batch)
        return columns

    def get_total_count(self, batch: SqlBatch) -> int | None:
        """
        Retrieve total row count. For heavyweight warehouses, we use native metadata
        commands to avoid expensive COUNT(*) on large tables.
        """
        try:
            from sqlalchemy import text  # type: ignore
        except Exception:
            return None

        # Optimization: If the query is a simple 'SELECT * FROM table' (the default)
        # and we are on Databricks/Snowflake, we can fetch metadata row counts.
        is_simple_query = " WHERE " not in batch.query.upper() and " LIMIT " not in batch.query.upper()
        
        try:
            engine = self._get_engine()
            
            if is_simple_query:
                # Find the raw table path (remove quotes if present)
                raw_table = batch.table_name
                
                if batch.datasource.value == "databricks":
                    # Databricks: DESCRIBE TABLE EXTENDED returns statistics
                    try:
                        from app.services.execution.run_metrics import get_metrics_collector

                        metrics = get_metrics_collector()
                        if metrics is not None:
                            metrics.increment_describe()
                        # We need to extract the 3-part name if possible
                        # The query 'SELECT * FROM `a`.`b`.`c`' implies the table name
                        with engine.connect() as conn:
                            # Use internal Spark SQL command for statistics
                            res = conn.execute(text(f"DESCRIBE TABLE EXTENDED {raw_table}"))
                            rows = res.fetchall()
                            for row in rows:
                                if row[0] == "Statistics":
                                    # Statistics value is like "X bytes, Y rows"
                                    stats_str = str(row[1])
                                    if "rows" in stats_str:
                                        import re
                                        match = re.search(r"(\d+)\s+rows", stats_str)
                                        if match:
                                            return int(match.group(1))
                    except Exception:
                        pass
                
                elif batch.datasource.value == "snowflake":
                    # Snowflake: SHOW TABLES LIKE ... contains 'rows' column
                    try:
                        with engine.connect() as conn:
                            # Extract table name only from possible catalog.schema.table
                            table_name_only = raw_table.split('.')[-1].replace('"', '').replace('`', '')
                            # Get schema if possible
                            parts = raw_table.split('.')
                            if len(parts) >= 2:
                                schema_scope = parts[-2].replace('"', '').replace('`', '')
                                conn.execute(text(f"USE SCHEMA {schema_scope}"))
                            
                            res = conn.execute(text(f"SHOW TABLES LIKE '{table_name_only}'"))
                            row = res.fetchone()
                            if row:
                                # 'rows' is typically the 5th or 6th column depending on snowflake version
                                # but usually we can search for it in result keys
                                rd = dict(res.mappings().one())
                                if "rows" in rd:
                                    return int(rd["rows"])
                    except Exception:
                        pass

            # --- GENERIC FALLBACK ---
            count_sql = f"SELECT COUNT(*) AS n FROM ({batch.query}) AS t"
            with engine.connect() as conn:
                res = conn.execute(text(count_sql), batch.params or {})
                row = res.fetchone()
                return int(row[0]) if row else 0
        except Exception:
            return None

    def close(self) -> None:
        if self._engine is not None:
            try:
                self._engine.dispose()
            except Exception:
                pass
            self._engine = None

