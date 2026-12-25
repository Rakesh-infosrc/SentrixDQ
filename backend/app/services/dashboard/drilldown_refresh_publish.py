"""
Publish asset drilldown snapshot refresh requests to the platform queue (Phase 2).

Uses ``PUBSUB_DRILLDOWN_REFRESH_TOPIC`` from ``GCPSettings``.
When the topic is not configured, returns ``None`` and callers should fall back to
``BackgroundTasks`` refresh.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.gcp_config import get_gcp_settings
from app.platform.queue_config import is_queue_publish_configured
from app.platform.queue_publish import publish_refresh_message

logger = logging.getLogger(__name__)


def publish_drilldown_refresh_request(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_seconds: int,
    refresh_reason: str = "stale",
) -> str | None:
    gcp = get_gcp_settings()
    topic_id = gcp.pubsub_drilldown_refresh_topic
    if not is_queue_publish_configured(topic_id=topic_id):
        logger.debug(
            "[drilldown_refresh] Pub/Sub topic or project not configured; skip publish (ds=%s table=%s)",
            datasource,
            table_name,
        )
        return None

    payload: dict[str, Any] = {
        "type": "drilldown_refresh",
        "datasource": (datasource or "").lower(),
        "table_name": table_name,
        "connection_id": connection_id,
        "env": env,
        "ttl_seconds": int(ttl_seconds),
    }

    return publish_refresh_message(
        topic_id=topic_id,
        payload=payload,
        attributes={
            "msg_type": "drilldown_refresh",
            "datasource": str(payload.get("datasource", "")),
            "table_name": str(payload.get("table_name", "")),
            "env": str(payload.get("env", "")),
        },
        reason=refresh_reason,
        priority=None,
        queue_metric="drilldown",
        log_prefix="drilldown_refresh",
    )
