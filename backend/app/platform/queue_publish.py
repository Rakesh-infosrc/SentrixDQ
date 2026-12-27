"""
Shared helpers for publishing refresh jobs via ``QueueProvider``.

Keeps attribute merging (tracing, refresh priority) out of business modules so
they do not import ``google.cloud.pubsub_v1`` directly.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.container import get_platform_container
from app.platform.queue_config import is_queue_publish_configured, resolve_publish_target
from app.telemetry.tracing import merge_pubsub_trace_attributes

logger = logging.getLogger(__name__)


def _refresh_priority_pubsub_attributes(
    *,
    refresh_priority_enqueue: bool = False,
    reason: str = "",
    priority: int | None = None,
) -> dict[str, str]:
    attrs: dict[str, str] = {}
    if reason:
        attrs["refresh_reason"] = str(reason)
    if priority is not None:
        attrs["refresh_priority"] = str(priority)
    elif refresh_priority_enqueue:
        attrs["refresh_priority"] = "normal"
    return attrs


def publish_refresh_message(
    *,
    topic_id: str | None,
    payload: dict[str, Any],
    attributes: dict[str, str],
    reason: str,
    priority: int | None = None,
    queue_metric: str | None = None,
    log_prefix: str,
) -> str | None:
    """
    Publish a governance refresh payload with standard Pub/Sub attributes.

    Returns message id or ``None`` when topic/project is missing or publish fails.
    """
    if not is_queue_publish_configured(topic_id=topic_id):
        logger.debug("[%s] queue/topic not configured; skip publish", log_prefix)
        return None

    publish_target = resolve_publish_target(topic_id)
    if not publish_target:
        logger.debug("[%s] could not resolve publish target; skip publish", log_prefix)
        return None

    merged = dict(attributes)
    merged.update(merge_pubsub_trace_attributes())
    ap = get_settings()
    merged.update(
        _refresh_priority_pubsub_attributes(
            refresh_priority_enqueue=ap.refresh_priority_enqueue,
            reason=reason,
            priority=priority,
        )
    )

    try:
        message_id = get_platform_container().queue.publish(
            publish_target,
            payload,
            attributes=merged,
        )
        if message_id:
            logger.info("[%s] published message_id=%s target=%s", log_prefix, message_id, publish_target)
            if queue_metric:
                try:
                    from app.telemetry.dashboard_metrics import record_refresh_and_queue_publish

                    record_refresh_and_queue_publish(queue=queue_metric, result="ok")
                except Exception:
                    pass
        return message_id
    except Exception as exc:
        logger.warning("[%s] publish failed: %s", log_prefix, exc)
        if queue_metric:
            try:
                from app.telemetry.dashboard_metrics import record_refresh_and_queue_publish

                record_refresh_and_queue_publish(queue=queue_metric, result="fail")
            except Exception:
                pass
        return None
