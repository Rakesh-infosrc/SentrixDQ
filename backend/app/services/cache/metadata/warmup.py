"""Non-blocking metadata cache warmup on application startup."""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


def start_metadata_cache_warmup() -> None:
    from app.core.config import get_settings

    settings = get_settings()
    if not getattr(settings, "dq_cache_warm_on_startup", False):
        return
    if not getattr(settings, "dq_metadata_cache_enabled", True):
        return

    thread = threading.Thread(target=_warm_metadata_cache, daemon=True, name="metadata-cache-warmup")
    thread.start()


def _warm_metadata_cache() -> None:
    try:
        from app.core.config import get_settings
        from app.services.cache.metadata import get_metadata_cache_service, keys
        from app.services.platform.store_factory import get_config_store, get_connections_store

        settings = get_settings()
        env = settings.environment.value
        datasource = "databricks"
        cache = get_metadata_cache_service()
        limit = int(getattr(settings, "dq_cache_warm_table_limit", 5) or 5)

        cache.get_or_load(
            keys.connections_list_cached(datasource, include_scope=False),
            namespace="connections",
            loader=lambda: get_connections_store().list_connections(datasource),
        )

        active_id = get_connections_store().get_active_connection_id(datasource, env)
        if active_id:
            cache.get_or_load(
                keys.connection(datasource, active_id),
                namespace="connections",
                loader=lambda: get_connections_store().get_connection(datasource, active_id),
            )
            cache.get_or_load(
                keys.catalog(active_id),
                namespace="catalog",
                loader=lambda: {"connection_id": active_id, "warmed": True},
            )

        tables = get_config_store().list_tables(env, datasource)[:limit]
        for item in tables:
            tname = str(item.get("table_name") or "")
            if not tname:
                continue
            cfg = item.get("config_json") if isinstance(item.get("config_json"), dict) else {}
            cid = str(cfg.get("connection_id") or "") or None
            cache.get_or_load(
                keys.table_config(env, datasource, tname, cid),
                namespace="table_config",
                loader=lambda tn=tname, c=cid: get_config_store().get_table_config(env, datasource, tn, connection_id=c),
            )

        logger.info("[metadata_cache_warmup] completed connections=%s tables=%s", active_id or "none", len(tables))
    except Exception as exc:
        logger.warning("[metadata_cache_warmup] failed: %s", exc)
