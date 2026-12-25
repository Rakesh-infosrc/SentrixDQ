"""Generic Delta document helpers used by Databricks legacy facades."""

from __future__ import annotations

from typing import Any

from app.providers.databricks.delta_store import namespace_typed_values


def _resolve_store(namespace: str, connection_id: str | None = None):
    from app.providers.databricks.delta_store import NAMESPACE_TABLES, store_for_connection, store_for_namespace

    if connection_id and namespace in {"dashboard_lineage", "dashboards"}:
        schema, table, key = NAMESPACE_TABLES[namespace]
        return store_for_connection(connection_id, schema, table, key_column=key)
    return store_for_namespace(namespace)


def kv_get(namespace: str, doc_id: str, *, connection_id: str | None = None) -> dict[str, Any] | None:
    return _resolve_store(namespace, connection_id).get(doc_id)


def kv_set(
    namespace: str,
    doc_id: str,
    document: dict[str, Any],
    *,
    merge: bool = False,
    datasource: str | None = None,
    table_fqn: str | None = None,
    connection_id: str | None = None,
) -> None:
    store = _resolve_store(namespace, connection_id)
    if merge:
        existing = store.get(doc_id) or {}
        existing.update(document)
        document = existing
    doc = dict(document)
    doc.setdefault("doc_id", doc_id)
    if datasource is not None:
        doc.setdefault("datasource", datasource)
    if table_fqn is not None:
        doc.setdefault("table_fqn", table_fqn)
    store.upsert(doc_id, doc, typed_values=namespace_typed_values(namespace, doc))


def kv_delete(namespace: str, doc_id: str, *, connection_id: str | None = None) -> bool:
    return _resolve_store(namespace, connection_id).delete(doc_id)


def kv_list(
    namespace: str,
    *,
    datasource: str | None = None,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    filters = {"datasource": datasource} if datasource else None
    return _resolve_store(namespace, connection_id).list(filters=filters)


def kv_query_prefix(
    namespace: str,
    field: str,
    prefix: str,
    *,
    limit: int = 10,
    connection_id: str | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    return _resolve_store(namespace, connection_id).query_prefix(field, prefix, limit=limit)


def kv_stream(namespace: str, *, connection_id: str | None = None) -> list[tuple[str, dict[str, Any]]]:
    return _resolve_store(namespace, connection_id).stream()


def kv_delete_namespace(namespace: str, *, connection_id: str | None = None) -> int:
    return _resolve_store(namespace, connection_id).delete_all()
