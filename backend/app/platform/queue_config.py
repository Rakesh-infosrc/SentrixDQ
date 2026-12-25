"""Platform queue configuration for Databricks-native queue routing."""

from __future__ import annotations

import logging

from app.core.config import get_settings
from app.core.gcp_config import get_gcp_settings

logger = logging.getLogger(__name__)

ALL_LOGICAL_QUEUES = (
    "scheduler",
    "drilldown_refresh",
    "lineage_refresh",
    "column_lineage_refresh",
    "cache_warmup",
    "lineage_delta",
)

_TOPIC_TO_LOGICAL: dict[str, str] = {
    "dq-scheduler-trigger": "scheduler",
    "dq-drilldown-refresh": "drilldown_refresh",
    "dq-lineage-refresh": "lineage_refresh",
    "dq-column-lineage-refresh": "column_lineage_refresh",
    "dq-cache-warmup": "cache_warmup",
    "dq-lineage-delta": "lineage_delta",
}

# Worker logical queue → GCP subscription settings attribute.
_WORKER_SUBSCRIPTION_ATTR: dict[str, str] = {
    "drilldown_refresh": "pubsub_drilldown_refresh_subscription",
    "lineage_refresh": "pubsub_lineage_refresh_subscription",
    "column_lineage_refresh": "pubsub_column_lineage_refresh_subscription",
    "cache_warmup": "pubsub_cache_warmup_subscription",
    "lineage_delta": "pubsub_lineage_delta_subscription",
}

# Publish logical queue → GCP topic settings attribute.
_PUBLISH_TOPIC_ATTR: dict[str, str] = {
    "scheduler": "pubsub_scheduler_topic",
    "drilldown_refresh": "pubsub_drilldown_refresh_topic",
    "lineage_refresh": "pubsub_lineage_refresh_topic",
    "column_lineage_refresh": "pubsub_column_lineage_refresh_topic",
    "cache_warmup": "pubsub_cache_warmup_topic",
    "lineage_delta": "pubsub_lineage_delta_topic",
}


def get_platform_name() -> str:
    return (get_settings().platform or "databricks").lower()


def is_databricks_platform() -> bool:
    return get_platform_name() == "databricks"


def is_queue_publish_configured(*, topic_id: str | None = None, logical: str | None = None) -> bool:
    return bool(logical or topic_id)


def resolve_publish_target(topic_id: str | None) -> str | None:
    """
    Return the provider-specific publish target.

    ``topic_id`` is typically a GCP short topic name. On Databricks it is mapped
    to the Delta queue logical alias.
    """
    if not topic_id:
        return None
    if is_databricks_platform():
        return resolve_logical_from_topic(topic_id) or topic_id
    return topic_id


def resolve_worker_subscription(logical: str, cli_subscription: str | None = None) -> str:
    """
    Resolve worker subscription/queue id for the active platform.

    Raises ``SystemExit`` when no subscription is configured (matches worker CLI behavior).
    """
    cli = (cli_subscription or "").strip()
    if cli:
        return cli

    if is_databricks_platform():
        if logical in ALL_LOGICAL_QUEUES:
            return logical
        raise SystemExit(f"Unknown Databricks worker queue logical key: {logical}")

    gcp = get_gcp_settings()
    attr = _WORKER_SUBSCRIPTION_ATTR.get(logical)
    if not attr:
        raise SystemExit(f"Unknown worker queue logical key: {logical}")
    sid = getattr(gcp, attr, None) or ""
    if not sid:
        env_name = attr.upper()
        raise SystemExit(
            f"Subscription id required: pass --subscription <id> or set {env_name}"
        )
    return sid


def gcp_topic_for_logical(logical: str) -> str | None:
    attr = _PUBLISH_TOPIC_ATTR.get(logical)
    if not attr:
        return None
    return getattr(get_gcp_settings(), attr, None)


def resolve_logical_from_topic(topic: str) -> str | None:
    if not topic:
        return None
    stripped = topic.strip()
    if stripped in ALL_LOGICAL_QUEUES:
        return stripped
    if stripped in _TOPIC_TO_LOGICAL:
        return _TOPIC_TO_LOGICAL[stripped]
    for base, logical in _TOPIC_TO_LOGICAL.items():
        if stripped.endswith(base):
            return logical
    return None
