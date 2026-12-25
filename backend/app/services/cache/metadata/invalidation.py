"""Write-through invalidation helpers for Metadata Serving Layer."""

from __future__ import annotations

from typing import Any

from app.services.cache.metadata import keys
from app.services.cache.metadata.types import WriteEvent


def on_write(event: WriteEvent, cache: Any, **ctx: Any) -> None:
    """Invalidate or write-through cache after Delta mutations."""
    env = str(ctx.get("env") or "")
    datasource = str(ctx.get("datasource") or "")
    table_name = str(ctx.get("table_name") or "")
    connection_id = ctx.get("connection_id")
    cid = str(connection_id).strip() if connection_id else None
    value = ctx.get("value")

    if event in (WriteEvent.CONFIG_SAVE, WriteEvent.RULE_UPSERT, WriteEvent.RULE_DELETE):
        if env and datasource and table_name:
            tc_key = keys.table_config(env, datasource, table_name, cid)
            doc_key = keys.table_config_doc(env, datasource, table_name, cid)
            rules_key = keys.rules(env, datasource, table_name, cid)
            table_cfg = ctx.get("table_config_value")
            if table_cfg is not None and event == WriteEvent.CONFIG_SAVE:
                cache.put(tc_key, table_cfg, namespace="table_config")
            else:
                cache.invalidate(tc_key)
            if value is not None and event == WriteEvent.CONFIG_SAVE:
                cache.put(doc_key, value, namespace="table_config")
            else:
                cache.invalidate(doc_key)
            cache.invalidate(rules_key)
            if cid:
                cache.invalidate_prefix(f"catalog:tables:{cid}")
            cache.invalidate(keys.configured_tables_list(env, datasource))

    elif event == WriteEvent.CONFIG_DELETE:
        if env and datasource and table_name:
            cache.invalidate(keys.table_config(env, datasource, table_name, cid))
            cache.invalidate(keys.table_config_doc(env, datasource, table_name, cid))
            cache.invalidate(keys.rules(env, datasource, table_name, cid))
            if cid:
                cache.invalidate_prefix(f"catalog:tables:{cid}")
            cache.invalidate(keys.configured_tables_list(env, datasource))

    elif event in (WriteEvent.SCHEDULE_SAVE, WriteEvent.SCHEDULE_DELETE):
        if datasource and table_name:
            sk = keys.schedule(datasource, table_name, cid)
            if value is not None and event == WriteEvent.SCHEDULE_SAVE:
                cache.put(sk, value, namespace="schedules")
            else:
                cache.invalidate(sk)
            if cid:
                cache.invalidate(keys.schedules_list(cid))

    elif event in (WriteEvent.CONNECTION_SAVE, WriteEvent.CONNECTION_DELETE):
        ds = datasource or "databricks"
        if cid:
            cache.invalidate(keys.connection(ds, cid))
            cache.invalidate(keys.scope(cid))
            cache.invalidate_prefix(f"catalog:{cid}")
            cache.invalidate_prefix(f"discovery:{cid}")
        cache.invalidate(keys.connections_list(ds))
        cache.invalidate(keys.connections_list_cached(ds, include_scope=False))
        cache.invalidate(keys.connections_list_cached(ds, include_scope=True))

    elif event == WriteEvent.SCOPE_SAVE:
        if cid:
            sk = keys.scope(cid)
            if value is not None:
                cache.put(sk, value, namespace="scope")
            else:
                cache.invalidate(sk)

    elif event == WriteEvent.EXECUTION_PERSIST:
        if cid and table_name:
            cache.invalidate(keys.execution_summary(cid, table_name))
            cache.invalidate_prefix(f"execution_history:{cid}:{table_name}:")
            cache.invalidate_prefix("dashboard:overview:")

    elif event == WriteEvent.CATALOG_REFRESH:
        if cid:
            cache.invalidate_prefix(f"catalog:{cid}")
            cache.invalidate_prefix(f"discovery:{cid}")
