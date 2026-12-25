"""Platform scheduler publisher."""

from __future__ import annotations

import logging
from typing import Any

from app.platform.queue_config import is_databricks_platform

logger = logging.getLogger(__name__)


def publish_table_run_event(payload: dict[str, Any]) -> str | None:
    """
    Publish a table run event to the platform scheduler queue.

    Databricks: scheduler adapter on the platform container.
    GCP/local: Pub/Sub scheduler topic via ``gcp_scheduler_publisher``.
    """
    if is_databricks_platform():
        from app.core.container import get_platform_container

        scheduler = getattr(get_platform_container(), "scheduler", None)
        if scheduler is None:
            logger.warning("[scheduler] platform scheduler adapter not available; skip publish.")
            return None
        return scheduler.publish_table_run_event(payload)

    from app.services.scheduler.gcp_scheduler_publisher import publish_table_run_event as gcp_publish

    return gcp_publish(payload)
