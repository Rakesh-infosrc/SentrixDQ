"""Databricks schedule store — Delta-primary with JSON bootstrap fallback."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.control_plane_store import (
    delete_schedule_delta,
    list_schedules_delta,
    read_schedule_delta,
    schedule_doc_id,
    write_schedule_delta,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "table_name": doc.get("table_name"),
        "datasource": doc.get("datasource"),
        "connection_id": doc.get("connection_id"),
        "enabled": doc.get("enabled", True),
        "frequency": doc.get("frequency", "daily"),
        "time": doc.get("time", "00:00"),
        "timezone": doc.get("timezone", "UTC"),
        "day_of_week": doc.get("day_of_week", "0"),
        "cron_expression": doc.get("cron_expression"),
        "dependency_config": doc.get("dependency_config"),
        "updated_at": doc.get("updated_at"),
    }


def _resolve_connection_id(datasource: str, table_name: str, config: dict[str, Any]) -> str | None:
    cid = config.get("connection_id")
    if cid:
        return str(cid)
    try:
        from app.core.config import get_settings
        from app.providers.databricks.legacy import config_store

        env = get_settings().environment.value
        item = config_store.get_table_config(env, datasource, table_name)
        if item and isinstance(item.get("config_json"), dict):
            return str(item["config_json"].get("connection_id") or "") or None
    except Exception:
        pass
    return None


def save_schedule(
    datasource: str,
    table_name: str,
    config: dict[str, Any],
    *,
    connection_id: str | None = None,
) -> dict[str, Any]:
    now = _now()
    cid = connection_id or _resolve_connection_id(datasource, table_name, config)
    doc_id = schedule_doc_id(datasource, table_name, cid)
    data = {
        "doc_id": doc_id,
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": cid,
        "enabled": config.get("enabled", True),
        "frequency": config.get("frequency", "daily"),
        "time": config.get("time", "00:00"),
        "timezone": config.get("timezone", "UTC"),
        "day_of_week": config.get("day_of_week", "0"),
        "cron_expression": config.get("cron_expression"),
        "dependency_config": config.get("dependency_config"),
        "updated_at": now,
    }
    if cid:
        write_schedule_delta(cid, data)
    result = {"datasource": datasource, "table_name": table_name, **config, "updated_at": now, "configured": True}
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    on_write(
        WriteEvent.SCHEDULE_SAVE,
        get_metadata_cache_service(),
        datasource=datasource,
        table_name=table_name,
        connection_id=cid,
        value=_parse_doc(data) if cid else result,
    )
    return result


def _load_schedule_uncached(
    datasource: str,
    table_name: str,
    *,
    connection_id: str | None = None,
) -> dict[str, Any] | None:
    cid = connection_id or _resolve_connection_id(datasource, table_name, {})
    if cid:
        doc = read_schedule_delta(cid, schedule_doc_id(datasource, table_name, cid))
        if doc:
            return _parse_doc(doc)
        legacy_id = schedule_doc_id(datasource, table_name)
        doc = read_schedule_delta(cid, legacy_id)
        if doc:
            return _parse_doc(doc)
    return None


def get_schedule(
    datasource: str,
    table_name: str,
    *,
    connection_id: str | None = None,
) -> dict[str, Any] | None:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cid = connection_id or _resolve_connection_id(datasource, table_name, {})
    cache_key = keys.schedule(datasource, table_name, cid)
    return get_metadata_cache_service().get_or_load(
        cache_key,
        namespace="schedules",
        loader=lambda: _load_schedule_uncached(datasource, table_name, connection_id=connection_id),
    )


def delete_schedule(
    datasource: str,
    table_name: str,
    *,
    connection_id: str | None = None,
) -> None:
    cid = connection_id or _resolve_connection_id(datasource, table_name, {})
    if cid:
        delete_schedule_delta(cid, schedule_doc_id(datasource, table_name, cid))
        delete_schedule_delta(cid, schedule_doc_id(datasource, table_name))
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    on_write(
        WriteEvent.SCHEDULE_DELETE,
        get_metadata_cache_service(),
        datasource=datasource,
        table_name=table_name,
        connection_id=cid,
    )


def _list_schedules_uncached(enabled_only: bool = False) -> list[dict[str, Any]]:
    docs = list_schedules_delta()
    if enabled_only:
        docs = [d for d in docs if d.get("enabled", True)]
    return [_parse_doc(d) for d in docs]


def list_schedules(enabled_only: bool = False) -> list[dict[str, Any]]:
    from app.services.cache.metadata import get_metadata_cache_service

    cache = get_metadata_cache_service()
    cache_key = f"schedules:list:all:{'enabled' if enabled_only else 'all'}"
    return cache.get_or_load(
        cache_key,
        namespace="schedules",
        loader=lambda: _list_schedules_uncached(enabled_only),
    ) or []
