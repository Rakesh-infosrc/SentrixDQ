"""Link Looker Studio BigQuery datasources to existing warehouse connections (LS-5)."""

from __future__ import annotations

import logging
from typing import Any

from app.services.platform.store_factory import get_connections_store, get_secret_store

logger = logging.getLogger(__name__)

_CATALOG_INDEX_CACHE: dict[str, dict[str, list[str]]] = {}


def bigquery_connection_project(connection_id: str) -> str | None:
    try:
        secret = get_secret_store().load_secret("bigquery", connection_id) or {}
        pid = (secret.get("project_id") or "").strip()
        return pid or None
    except Exception:
        return None


def _catalog_tables_by_short_name(connection_id: str) -> dict[str, list[str]]:
    if connection_id in _CATALOG_INDEX_CACHE:
        return _CATALOG_INDEX_CACHE[connection_id]

    from app.services.lineage.extractors.bigquery_table_catalog import (
        list_bigquery_connection_table_fqns,
    )

    index: dict[str, list[str]] = {}
    try:
        fqns = list_bigquery_connection_table_fqns(
            connection_id,
            source="catalog",
            max_tables=2000,
        )
        for fqn in fqns:
            short = fqn.split(".")[-1].lower()
            index.setdefault(short, []).append(fqn)
    except Exception as e:
        logger.warning("Studio BQ catalog index failed for %s: %s", connection_id, e)

    _CATALOG_INDEX_CACHE[connection_id] = index
    return index


def resolve_datasource_bq_fqns(
    *,
    bq_tables: list[str],
    datasource_name: str,
    connection_id: str,
    project_id: str,
    preferred_dataset: str | None = None,
) -> list[str]:
    """
    Resolve to ``project.dataset.table`` FQNs using refs + warehouse catalog lookup.
    """
    from app.services.bi_connectors.looker_studio.parsers import (
        normalize_bq_table_refs,
        parse_datasource_title_bq_refs,
    )

    pid = (project_id or "").strip().lower()
    refs: list[str] = []
    refs.extend(bq_tables or [])
    refs.extend(parse_datasource_title_bq_refs(datasource_name, project_id=pid))

    normalized = normalize_bq_table_refs(refs, project_id=pid)
    resolved: list[str] = []
    seen: set[str] = set()

    for ref in normalized:
        if ref.count(".") == 2:
            if ref not in seen:
                seen.add(ref)
                resolved.append(ref)
            continue

        if ref.count(".") == 0 and pid:
            index = _catalog_tables_by_short_name(connection_id)
            matches = index.get(ref.lower(), [])
            if preferred_dataset:
                pref = preferred_dataset.lower()
                matches = [m for m in matches if f".{pref}." in m.lower()] or matches
            if len(matches) == 1:
                fqn = matches[0]
            elif len(matches) > 1:
                fqn = matches[0]
                logger.info(
                    "Multiple BQ tables named %s; using %s (set datasource title to dataset.table)",
                    ref,
                    fqn,
                )
            else:
                continue
            if fqn not in seen:
                seen.add(fqn)
                resolved.append(fqn)

    return resolved


def resolve_linked_bigquery_connection(
    creds: dict[str, Any],
    bq_projects: set[str],
    *,
    fallback_any_bigquery: bool = False,
) -> tuple[str | None, str | None]:
    """
    Resolve a BigQuery warehouse ``connection_id`` for lineage.

    Priority:
    1. Explicit ``linked_bigquery_connection_id`` on BI connection secret
    2. Match ``project_id`` on any active ``bigquery`` warehouse connection
    """
    explicit = (creds.get("linked_bigquery_connection_id") or "").strip()
    if explicit:
        conn = get_connections_store().get_connection("bigquery", explicit)
        if conn:
            return explicit, "bigquery"

    if not bq_projects:
        return None, None

    try:
        conns = get_connections_store().list_connections("bigquery")
    except Exception as e:
        logger.warning("Failed to list bigquery connections for Studio link: %s", e)
        return None, None

    for c in conns:
        cid = c.get("id")
        if not cid or c.get("is_active") is False:
            continue
        if c.get("test_status") not in (None, "connected"):
            if c.get("test_status") == "failed":
                continue
        try:
            secret = get_secret_store().load_secret("bigquery", cid) or {}
        except Exception:
            continue
        pid = (secret.get("project_id") or "").strip().lower()
        if pid and pid in {p.lower() for p in bq_projects}:
            return str(cid), "bigquery"

    if fallback_any_bigquery:
        for c in conns:
            cid = c.get("id")
            if not cid or c.get("is_active") is False:
                continue
            if c.get("test_status") == "failed":
                continue
            return str(cid), "bigquery"

    return None, None


def enrich_datasource_fields_from_bigquery(
    datasource: dict[str, Any],
    *,
    connection_id: str,
) -> list[str]:
    """
    Pull column names from BigQuery INFORMATION_SCHEMA for metric inference (LS-4).
    """
    tables = datasource.get("bq_tables") or []
    if not tables:
        return []

    from app.services.lineage.extractors.bigquery_table_context import fetch_bigquery_table_context

    fields: list[str] = []
    seen: set[str] = set()
    for table in tables[:3]:
        if table.count(".") != 2:
            continue
        try:
            ctx = fetch_bigquery_table_context(
                table,
                connection_id,
                target_cols=None,
                skip_profiling=True,
            )
            for row in ctx.get("schema_summary") or []:
                col = row.get("col") or row.get("name")
                if col and str(col).lower() not in seen:
                    seen.add(str(col).lower())
                    fields.append(str(col))
        except Exception as e:
            logger.debug("BQ schema read for Studio KPI inference failed %s: %s", table, e)
    return fields[:20]
