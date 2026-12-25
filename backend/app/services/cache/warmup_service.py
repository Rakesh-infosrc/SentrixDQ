"""
Publish cache warmup jobs to the platform queue (dedicated topic, additive envelope).

Reuses the same JSON shape as drilldown refresh with ``type: "cache_warmup"`` so workers can
call ``execute_drilldown_refresh_job`` after acquire.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.core.gcp_config import get_gcp_settings
from app.platform.queue_config import is_queue_publish_configured
from app.platform.queue_publish import publish_refresh_message

if TYPE_CHECKING:
    from app.services.cache.warmup_scoring import WarmupScoreInputs

logger = logging.getLogger(__name__)


def publish_cache_warmup_request(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_seconds: int,
    warmup_score: int | None = None,
) -> str | None:
    settings = get_settings()
    if not settings.warmup_publish_enabled:
        return None
    gcp = get_gcp_settings()
    topic_id = gcp.pubsub_cache_warmup_topic
    if not is_queue_publish_configured(topic_id=topic_id):
        logger.debug("[warmup] Pub/Sub topic or project not configured; skip publish")
        return None

    payload: dict[str, Any] = {
        "type": "cache_warmup",
        "datasource": (datasource or "").lower(),
        "table_name": table_name,
        "connection_id": connection_id,
        "env": env,
        "ttl_seconds": int(ttl_seconds),
        "warmup_score": int(warmup_score) if warmup_score is not None else None,
    }

    return publish_refresh_message(
        topic_id=topic_id,
        payload=payload,
        attributes={
            "msg_type": "cache_warmup",
            "datasource": str(payload.get("datasource", "")),
            "env": str(payload.get("env", "")),
        },
        reason="warmup",
        priority=default_warmup_priority(payload),
        queue_metric="cache_warmup",
        log_prefix="warmup",
    )


def default_warmup_priority(payload: dict[str, Any]) -> int:
    try:
        ws = int(payload.get("warmup_score") or 0)
    except (TypeError, ValueError):
        ws = 0
    if ws >= 78:
        return 1
    if ws >= 45:
        return 2
    return 3


def publish_warmup_if_hot(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_seconds: int,
    inputs: "WarmupScoreInputs",
) -> str | None:
    """Convenience: score via ``WarmupScoreInputs`` then publish when enabled."""
    from app.services.cache.warmup_scoring import WarmupScoreInputs, build_warmup_decision

    if not isinstance(inputs, WarmupScoreInputs):
        return None
    d = build_warmup_decision(inputs)
    return publish_cache_warmup_request(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        env=env,
        ttl_seconds=ttl_seconds,
        warmup_score=int(d["warmup_score"]),
    )
