"""Delta-table backed queue adapter for Databricks orchestration."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.platform.interfaces.queue import QueueHandler, QueueMessage
from app.providers.databricks.delta_store import DatabricksDeltaStore, dumps_json

logger = logging.getLogger(__name__)


class DatabricksQueueAdapter:
    """QueueProvider backed by ``scheduler.queue`` Delta table.

    This is intentionally simple: Databricks Workflows should consume due rows
    in batches. The FastAPI process uses the same interface for fire-and-forget
    refresh requests without depending on an external queue service.
    """

    def __init__(self) -> None:
        self._store = DatabricksDeltaStore("scheduler", "queue", key_column="message_id")
        self.visibility_timeout_sec = 300
        self.default_max_attempts = 5

    def publish(
        self,
        topic: str,
        payload: dict[str, Any],
        *,
        attributes: dict[str, str] | None = None,
    ) -> str | None:
        message_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        doc = {
            "message_id": message_id,
            "topic": topic,
            "status": "READY",
            "available_at": now,
            "locked_until": None,
            "claimed_by": None,
            "attempt_count": 0,
            "max_attempts": self.default_max_attempts,
            "last_error": None,
            "created_at": now,
            "payload": payload,
            "attributes": attributes or {},
        }
        self._store.upsert(
            message_id,
            doc,
            typed_values={
                "message_id": message_id,
                "topic": topic,
                "status": "READY",
                "available_at": now,
                "locked_until": None,
                "claimed_by": None,
                "attempt_count": 0,
                "max_attempts": self.default_max_attempts,
                "last_error": None,
                "created_at": now,
                "payload_json": dumps_json(payload),
                "attributes_json": dumps_json(attributes or {}),
            },
        )
        logger.info(
            "[databricks-queue] published message_id=%s topic=%s",
            message_id,
            topic,
        )
        return message_id

    def pull(
        self,
        subscription: str,
        *,
        max_messages: int = 1,
        timeout_sec: float = 60.0,
    ) -> list[QueueMessage]:
        deadline = time.time() + max(0.0, timeout_sec)
        while True:
            docs = self._store.list(filters={"topic": subscription}, limit=max_messages * 4)
            ready = [doc for doc in docs if self._is_claimable(doc)]
            claimed = [doc for doc in (self._try_claim(d, worker_id=str(uuid4())) for d in ready) if doc]
            if claimed or time.time() >= deadline:
                break
            time.sleep(min(1.0, max(0.0, deadline - time.time())))

        messages: list[QueueMessage] = []
        for doc in claimed[: max(1, int(max_messages))]:
            message_id = str(doc.get("message_id") or "")
            if not message_id:
                continue

            def _ack(mid: str = message_id) -> None:
                self._mark(mid, "ACKED")

            def _nack(mid: str = message_id) -> None:
                self._mark(mid, "READY")

            messages.append(
                QueueMessage(
                    message_id=message_id,
                    body=json.dumps(doc.get("payload") or {}).encode("utf-8"),
                    attributes={k: str(v) for k, v in (doc.get("attributes") or {}).items()},
                    ack_id=message_id,
                    _ack_fn=_ack,
                    _nack_fn=_nack,
                )
            )
        return messages

    def acknowledge(self, subscription: str, ack_ids: list[str]) -> None:
        for ack_id in ack_ids:
            if ack_id:
                self._mark(ack_id, "ACKED")

    def subscribe(
        self,
        subscription: str,
        handler: QueueHandler,
        *,
        flow_control: dict[str, Any] | None = None,
        worker_name: str = "worker",
    ) -> None:
        max_messages = int((flow_control or {}).get("max_messages", 1))
        logger.info("[databricks-queue] subscribe loop started subscription=%s", subscription)
        while True:
            for message in self.pull(subscription, max_messages=max_messages, timeout_sec=20.0):
                try:
                    handler(message)
                except Exception:
                    logger.exception("[databricks-queue] handler failed worker=%s", worker_name)
                    message.nack()

    def _mark(self, message_id: str, status: str) -> None:
        doc = self._store.get(message_id)
        if not doc:
            return
        doc["status"] = status
        if status == "ACKED":
            doc["locked_until"] = None
            doc["claimed_by"] = None
        elif status == "READY":
            max_attempts = int(doc.get("max_attempts") or self.default_max_attempts)
            if int(doc.get("attempt_count") or 0) >= max_attempts:
                doc["status"] = "POISON"
            doc["locked_until"] = None
            doc["claimed_by"] = None
        self._store.upsert(
            message_id,
            doc,
            typed_values={
                "message_id": message_id,
                "topic": doc.get("topic"),
                "status": doc.get("status"),
                "available_at": doc.get("available_at"),
                "locked_until": doc.get("locked_until"),
                "claimed_by": doc.get("claimed_by"),
                "attempt_count": doc.get("attempt_count"),
                "max_attempts": doc.get("max_attempts"),
                "last_error": doc.get("last_error"),
                "created_at": doc.get("created_at"),
                "payload_json": dumps_json(doc.get("payload") or {}),
                "attributes_json": dumps_json(doc.get("attributes") or {}),
            },
        )

    def _is_claimable(self, doc: dict[str, Any]) -> bool:
        status = doc.get("status")
        if status == "READY":
            return True
        if status != "IN_FLIGHT":
            return False
        locked_until = doc.get("locked_until")
        if not locked_until:
            return True
        try:
            lock_ts = datetime.fromisoformat(str(locked_until).replace("Z", "+00:00"))
        except Exception:
            return True
        if lock_ts.tzinfo is None:
            lock_ts = lock_ts.replace(tzinfo=timezone.utc)
        return lock_ts <= datetime.now(timezone.utc)

    def _try_claim(self, doc: dict[str, Any], *, worker_id: str) -> dict[str, Any] | None:
        message_id = str(doc.get("message_id") or "")
        if not message_id or not self._is_claimable(doc):
            return None
        attempts = int(doc.get("attempt_count") or 0) + 1
        max_attempts = int(doc.get("max_attempts") or self.default_max_attempts)
        if attempts > max_attempts:
            doc["status"] = "POISON"
            doc["attempt_count"] = attempts
            self._store.upsert(message_id, doc, typed_values=self._typed(doc))
            logger.warning(
                "[databricks-queue] poison message_id=%s topic=%s attempts=%s",
                message_id,
                doc.get("topic"),
                attempts,
            )
            return None
        doc["status"] = "IN_FLIGHT"
        doc["claimed_by"] = worker_id
        doc["attempt_count"] = attempts
        doc["locked_until"] = (
            datetime.now(timezone.utc) + timedelta(seconds=self.visibility_timeout_sec)
        ).isoformat()
        self._store.upsert(message_id, doc, typed_values=self._typed(doc))
        logger.info(
            "[databricks-queue] claimed message_id=%s topic=%s attempt=%s worker_id=%s",
            message_id,
            doc.get("topic"),
            attempts,
            worker_id,
        )
        return doc

    def _typed(self, doc: dict[str, Any]) -> dict[str, Any]:
        return {
            "message_id": doc.get("message_id"),
            "topic": doc.get("topic"),
            "status": doc.get("status"),
            "available_at": doc.get("available_at"),
            "locked_until": doc.get("locked_until"),
            "claimed_by": doc.get("claimed_by"),
            "attempt_count": doc.get("attempt_count"),
            "max_attempts": doc.get("max_attempts"),
            "last_error": doc.get("last_error"),
            "created_at": doc.get("created_at"),
            "payload_json": dumps_json(doc.get("payload") or {}),
            "attributes_json": dumps_json(doc.get("attributes") or {}),
        }
