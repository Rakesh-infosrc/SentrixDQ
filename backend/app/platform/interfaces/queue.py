"""
Queue abstraction for async job dispatch.

Business logic should publish via QueueProvider, not google.cloud.pubsub_v1.
Workers use ``subscribe`` / ``pull`` / ``acknowledge`` for consumption.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


@dataclass
class QueueMessage:
    """
    Normalized message envelope for worker handlers.

    Handlers must call ``ack()`` or ``nack()`` explicitly (streaming pull).
    Pull-mode: collect ``ack_id`` and batch via ``QueueProvider.acknowledge``.
    """

    message_id: str
    body: bytes
    attributes: dict[str, str] = field(default_factory=dict)
    delivery_attempt: int | None = None
    ack_id: str | None = None
    _ack_fn: Callable[[], None] | None = field(default=None, repr=False, compare=False)
    _nack_fn: Callable[[], None] | None = field(default=None, repr=False, compare=False)

    @property
    def data(self) -> bytes:
        """Alias for Pub/Sub ``message.data`` compatibility in worker callbacks."""
        return self.body

    def ack(self) -> None:
        if self._ack_fn is not None:
            self._ack_fn()

    def nack(self) -> None:
        if self._nack_fn is not None:
            self._nack_fn()


QueueHandler = Callable[[QueueMessage], None]


class QueueProvider(Protocol):
    """
    Publish and consume async work queues.

    Topic/subscription ids are provider-specific strings from platform config.
    """

    def publish(
        self,
        topic: str,
        payload: dict[str, Any],
        *,
        attributes: dict[str, str] | None = None,
    ) -> str | None:
        """Publish JSON-serializable payload. Returns message id or None if skipped."""
        ...

    def subscribe(
        self,
        subscription: str,
        handler: QueueHandler,
        *,
        flow_control: dict[str, Any] | None = None,
        worker_name: str = "worker",
    ) -> None:
        """
        Blocking streaming consumer until SIGINT/SIGTERM or fatal error.

        Handler is responsible for ``message.ack()`` / ``message.nack()``.
        """
        ...

    def pull(
        self,
        subscription: str,
        *,
        max_messages: int = 1,
        timeout_sec: float = 60.0,
    ) -> list[QueueMessage]:
        """Synchronous pull (Cloud Run job / pull-once mode)."""
        ...

    def acknowledge(self, subscription: str, ack_ids: list[str]) -> None:
        """Batch-acknowledge messages from ``pull``."""
        ...
