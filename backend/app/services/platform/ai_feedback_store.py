"""Platform-routed AI feedback persistence (Databricks Delta)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def store_copilot_feedback(feedback: dict[str, Any]) -> None:
    from app.providers.databricks.delta_store import DatabricksDeltaStore

    event_id = str(uuid4())
    now = datetime.now(timezone.utc).isoformat()
    document = {
        "event_id": event_id,
        "event_type": "ai_feedback",
        "created_at": now,
        **feedback,
    }
    store = DatabricksDeltaStore("audit", "audit_logs", key_column="audit_id")
    store.upsert(
        event_id,
        document,
        typed_values={
            "audit_id": event_id,
            "username": feedback.get("user"),
            "action": "ai_feedback",
            "object_type": feedback.get("context_type"),
            "object_id": feedback.get("context_id"),
            "event_timestamp": now,
            "details": feedback.get("comment"),
        },
    )
