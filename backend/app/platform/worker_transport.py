"""
Worker queue transport helpers — thin facade over ``QueueProvider``.

Workers should import from here instead of ``google.cloud.pubsub_v1``.
"""

from __future__ import annotations

from typing import Any

from app.core.container import get_platform_container
from app.platform.interfaces.queue import QueueHandler, QueueMessage, QueueProvider

DEFAULT_FLOW_CONTROL = {"max_messages": 1, "max_bytes": 10 * 1024 * 1024}


def get_queue() -> QueueProvider:
    return get_platform_container().queue


def run_streaming_subscribe(
    subscription_id: str,
    callback: QueueHandler,
    *,
    flow_control: dict[str, Any] | None = None,
    worker_name: str = "worker",
) -> None:
    """Blocking streaming consumer (SIGINT/SIGTERM aware). Handler calls ``message.ack()`` / ``nack()``."""
    get_queue().subscribe(
        subscription_id,
        callback,
        flow_control=flow_control or DEFAULT_FLOW_CONTROL,
        worker_name=worker_name,
    )


def pull_messages(
    subscription_id: str,
    *,
    max_messages: int = 1,
    timeout_sec: float = 60.0,
) -> list[QueueMessage]:
    return get_queue().pull(
        subscription_id,
        max_messages=max_messages,
        timeout_sec=timeout_sec,
    )


def acknowledge_messages(subscription_id: str, ack_ids: list[str]) -> None:
    get_queue().acknowledge(subscription_id, ack_ids)
