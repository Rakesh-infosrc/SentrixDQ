"""Publish incremental lineage delta orchestration messages (separate topic)."""

from __future__ import annotations

import logging
from typing import Any

from app.core.gcp_config import get_gcp_settings
from app.platform.queue_config import is_queue_publish_configured
from app.platform.queue_publish import publish_refresh_message

logger = logging.getLogger(__name__)


def publish_lineage_delta_request(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_seconds: int,
    partition_ids: list[str] | None = None,
    max_hops: int = 2,
    change_kind: str = "metadata",
    lineage_version: int = 1,
) -> str | None:
    gcp = get_gcp_settings()
    topic_id = gcp.pubsub_lineage_delta_topic
    if not is_queue_publish_configured(topic_id=topic_id):
        logger.debug("[lineage_delta] topic not configured; skip publish")
        return None

    payload: dict[str, Any] = {
        "type": "lineage_delta",
        "datasource": (datasource or "").lower(),
        "table_name": table_name,
        "connection_id": connection_id,
        "env": env,
        "ttl_seconds": int(ttl_seconds),
        "partition_ids": list(partition_ids or []),
        "max_hops": int(max_hops),
        "change_kind": str(change_kind or "metadata"),
        "lineage_version": int(lineage_version),
    }

    return publish_refresh_message(
        topic_id=topic_id,
        payload=payload,
        attributes={
            "msg_type": "lineage_delta",
            "datasource": str(payload.get("datasource", "")),
            "env": str(payload.get("env", "")),
        },
        reason="delta",
        priority=2,
        queue_metric=None,
        log_prefix="lineage_delta",
    )
