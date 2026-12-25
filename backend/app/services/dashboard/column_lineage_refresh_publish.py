"""Publish column lineage refresh to the platform queue (Phase 3b)."""

from __future__ import annotations

import logging
from typing import Any

from app.core.gcp_config import get_gcp_settings
from app.platform.queue_config import is_queue_publish_configured
from app.platform.queue_publish import publish_refresh_message

logger = logging.getLogger(__name__)


def publish_column_lineage_refresh_request(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    columns: list[str],
    columns_key: str,
    env: str,
    ttl_seconds: int,
    reason: str,
    lineage_version: int = 1,
) -> str | None:
    gcp = get_gcp_settings()
    topic_id = gcp.pubsub_column_lineage_refresh_topic
    if not is_queue_publish_configured(topic_id=topic_id):
        logger.debug(
            "[column_lineage_refresh] Pub/Sub not configured; skip publish ds=%s table=%s",
            datasource,
            table_name,
        )
        return None

    payload: dict[str, Any] = {
        "type": "column_lineage_refresh",
        "datasource": (datasource or "").lower(),
        "table_name": table_name,
        "connection_id": connection_id,
        "columns": list(columns),
        "columns_key": columns_key,
        "env": env,
        "ttl_seconds": int(ttl_seconds),
        "reason": reason,
        "lineage_version": int(lineage_version),
    }

    return publish_refresh_message(
        topic_id=topic_id,
        payload=payload,
        attributes={
            "msg_type": "column_lineage_refresh",
            "datasource": str(payload.get("datasource", "")),
            "table_name": str(payload.get("table_name", "")),
            "env": str(payload.get("env", "")),
        },
        reason=reason,
        priority=None,
        queue_metric="column_lineage",
        log_prefix="column_lineage_refresh",
    )
