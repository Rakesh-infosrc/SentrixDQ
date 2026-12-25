"""Databricks table config store — Delta-primary with JSON bootstrap fallback."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.control_plane_store import (
    bootstrap_delete_table_config,
    bootstrap_list_table_configs,
    delete_table_config_delta,
    iter_connection_catalogs,
    json_bootstrap_enabled,
    list_table_configs_delta,
    read_table_config_delta,
    registry_put_table_config,
    write_table_config_delta,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _doc_id(datasource: str, table_name: str, connection_id: str | None = None) -> str:
    safe_ds = datasource.replace("/", "--")
    safe_table = table_name.replace("/", "--")
    return f"{connection_id}::{safe_ds}::{safe_table}" if connection_id else f"{safe_ds}__{safe_table}"


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "table_name": doc.get("table_name"),
        "datasource": doc.get("datasource"),
        "config_json": doc.get("config_json"),
        "version": doc.get("version"),
        "updated_at": doc.get("updated_at"),
        "updated_by": doc.get("updated_by"),
    }


def _connection_id_from_doc(doc: dict[str, Any]) -> str | None:
    cfg = doc.get("config_json") or {}
    if isinstance(cfg, dict):
        cid = cfg.get("connection_id")
        return str(cid).strip() if cid else None
    return None


def _persist_doc(doc: dict[str, Any], *, rule_ids_to_sync: list[str] | None = None) -> dict[str, Any]:
    cid = _connection_id_from_doc(doc)
    if cid:
        write_table_config_delta(cid, doc, rule_ids_to_sync=rule_ids_to_sync)
    registry_put_table_config(doc)
    return doc


def _get_doc(doc_id: str, connection_id: str | None = None) -> dict[str, Any] | None:
    if connection_id:
        delta = read_table_config_delta(connection_id, doc_id)
        if delta:
            return delta
    if json_bootstrap_enabled():
        for doc in bootstrap_list_table_configs():
            if doc.get("doc_id") == doc_id:
                return dict(doc)
    return None


def _list_all_docs(datasource: str | None = None) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for connection_id, _catalog in iter_connection_catalogs(datasource):
        for doc in list_table_configs_delta(connection_id, datasource):
            doc_id = str(doc.get("doc_id") or "")
            if doc_id:
                merged[doc_id] = doc
    if merged:
        return list(merged.values())
    if json_bootstrap_enabled():
        return [dict(d) for d in bootstrap_list_table_configs(datasource)]
    return []


def upsert_table_config(
    env: str,
    datasource: str,
    table_name: str,
    config_dict: dict[str, Any],
    *,
    rule_ids_to_sync: list[str] | None = None,
) -> dict[str, Any]:
    cid = config_dict.get("connection_id")
    cid = str(cid).strip() if cid else None
    doc_id = _doc_id(datasource, table_name, cid)
    existing = _get_doc(doc_id, cid)
    version = int((existing or {}).get("version") or 0) + 1
    data = {
        "doc_id": doc_id,
        "table_name": table_name,
        "datasource": datasource,
        "config_json": {**config_dict, "connection_id": cid},
        "version": version,
        "updated_at": _now(),
        "updated_by": "system",
    }
    sync_ids = rule_ids_to_sync
    if sync_ids is None and existing:
        old_cfg = (existing.get("config_json") or {}) if isinstance(existing.get("config_json"), dict) else {}
        old_ids = {
            str(r.get("rule_id"))
            for r in (old_cfg.get("rules") or [])
            if isinstance(r, dict) and r.get("rule_id")
        }
        new_ids = {
            str(r.get("rule_id"))
            for r in (config_dict.get("rules") or [])
            if isinstance(r, dict) and r.get("rule_id")
        }
        removed = old_ids - new_ids
        if removed and cid:
            from app.providers.databricks.control_plane_store import delete_rule_rows

            delete_rule_rows(cid, table_name, sorted(removed))
        added = new_ids - old_ids
        changed = (new_ids & old_ids) if old_cfg else new_ids
        if added and len(added) < len(new_ids):
            sync_ids = sorted(added)
        elif not added and removed and changed:
            sync_ids = sorted(changed)
    result = _parse_doc(_persist_doc(data, rule_ids_to_sync=sync_ids))
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    on_write(
        WriteEvent.CONFIG_SAVE,
        get_metadata_cache_service(),
        env=env,
        datasource=datasource,
        table_name=table_name,
        connection_id=cid,
        value=result,
    )
    return result


def get_table_config(env: str, datasource: str, table_name: str, connection_id: str | None = None) -> dict[str, Any] | None:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache = get_metadata_cache_service()
    cache_key = keys.table_config_doc(env, datasource, table_name, connection_id)

    def _load() -> dict[str, Any] | None:
        return _get_table_config_uncached(env, datasource, table_name, connection_id)

    return cache.get_or_load(cache_key, namespace="table_config", loader=_load)


def _get_table_config_uncached(
    env: str, datasource: str, table_name: str, connection_id: str | None = None
) -> dict[str, Any] | None:
    for doc_id in [_doc_id(datasource, table_name, connection_id), _doc_id(datasource, table_name)]:
        doc = _get_doc(doc_id, connection_id)
        if doc:
            return _parse_doc(doc)
    for doc in _list_all_docs(datasource=datasource):
        if doc.get("table_name") == table_name:
            if connection_id:
                cfg = doc.get("config_json") or {}
                if str((cfg if isinstance(cfg, dict) else {}).get("connection_id") or "") != connection_id:
                    continue
            return _parse_doc(doc)
    return None


def list_tables(env: str, datasource: str) -> list[dict[str, Any]]:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache = get_metadata_cache_service()
    cache_key = keys.configured_tables_list(env, datasource)
    return cache.get_or_load(
        cache_key,
        namespace="configured_tables",
        loader=lambda: [_parse_doc(doc) for doc in _list_all_docs(datasource=datasource)],
        allow_none=False,
    ) or []


def list_tables_with_rules(env: str, datasource: str, limit: int = 200) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for doc in _list_all_docs(datasource=datasource)[:limit]:
        config = doc.get("config_json") or {}
        rules = config.get("rules") or []
        active_count = sum(
            1
            for rule in rules
            if isinstance(rule, dict)
            and rule.get("lifecycle_status", "ACTIVE") == "ACTIVE"
            and rule.get("enabled", True) is not False
        )
        if active_count:
            items.append({
                "table_name": doc.get("table_name"),
                "updated_at": doc.get("updated_at"),
                "rule_count": active_count,
            })
    return items[:limit]


def delete_table_config(env: str, datasource: str, table_name: str, connection_id: str | None = None) -> None:
    doc_id = _doc_id(datasource, table_name, connection_id)
    if connection_id:
        delete_table_config_delta(connection_id, doc_id)
    bootstrap_delete_table_config(doc_id)
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    on_write(
        WriteEvent.CONFIG_DELETE,
        get_metadata_cache_service(),
        env=env,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )


def list_tables_by_connection(env: str, connection_id: str | list[str] | None) -> list[dict[str, Any]]:
    if connection_id and connection_id != "all":
        ids = connection_id if isinstance(connection_id, list) else [connection_id]
        docs: list[dict[str, Any]] = []
        for cid in ids:
            docs.extend(list_table_configs_delta(str(cid)))
        if docs:
            return [_parse_doc(d) for d in docs]
        if json_bootstrap_enabled():
            id_set = set(ids)
            docs = [
                d
                for d in bootstrap_list_table_configs()
                if str((d.get("config_json") or {}).get("connection_id") or "") in id_set
            ]
            return [_parse_doc(d) for d in docs]
        return []
    return [_parse_doc(d) for d in _list_all_docs()]
