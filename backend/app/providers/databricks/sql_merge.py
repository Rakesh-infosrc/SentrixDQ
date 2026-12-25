"""MERGE INTO SQL builder for Databricks Delta upserts."""

from __future__ import annotations

from typing import Any, Sequence

from app.providers.databricks.sql_client import quote_identifier


def build_merge_upsert_sql(
    fqn: str,
    key_column: str,
    columns: Sequence[str],
    *,
    source_alias: str = "src",
    target_alias: str = "tgt",
) -> str:
    """Build parameterized MERGE for a single-row upsert (one ? per column in USING)."""
    key_quoted = quote_identifier(key_column)
    col_list = ", ".join(quote_identifier(c) for c in columns)
    using_select = ", ".join(f"? AS {quote_identifier(c)}" for c in columns)
    update_set = ", ".join(
        f"{target_alias}.{quote_identifier(c)} = {source_alias}.{quote_identifier(c)}"
        for c in columns
        if c != key_column
    )
    insert_cols = col_list
    insert_vals = ", ".join(f"{source_alias}.{quote_identifier(c)}" for c in columns)
    update_clause = f"UPDATE SET {update_set}" if update_set else f"UPDATE SET {key_quoted} = {source_alias}.{key_quoted}"
    return f"""
MERGE INTO {fqn} AS {target_alias}
USING (SELECT {using_select}) AS {source_alias}
ON {target_alias}.{key_quoted} = {source_alias}.{key_quoted}
WHEN MATCHED THEN {update_clause}
WHEN NOT MATCHED THEN INSERT ({insert_cols}) VALUES ({insert_vals})
""".strip()


def merge_row_parameters(row: dict[str, Any], columns: Sequence[str]) -> tuple[Any, ...]:
    return tuple(row[c] for c in columns)
