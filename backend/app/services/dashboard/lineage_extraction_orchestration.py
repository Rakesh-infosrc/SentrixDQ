"""Overlap / cooldown guards for lineage extraction (Firestore + settings, no Redis)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

_EXTRACTION_STATUS_DOC = "_extraction_status"


def _iso_age_seconds(iso_str: str) -> float | None:
    try:
        ts = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts).total_seconds()
    except Exception:
        return None


def should_skip_global_lineage_extraction(
    col: Any,
    *,
    overlap_skip_sec: int,
    stale_lock_takeover_sec: int,
) -> tuple[bool, str]:
    """
    Skip starting a new global extraction if another is in-flight within overlap window.

    If ``running`` longer than ``stale_lock_takeover_sec``, return (False, "stale_lock_takeover")
    so a stuck job can be superseded.
    """
    try:
        doc = col.document(_EXTRACTION_STATUS_DOC).get()
        if not doc.exists:
            return False, "no_prior_status"
        data = doc.to_dict() or {}
        status = str(data.get("status") or "")
        if status != "running":
            return False, "not_running"

        started = data.get("started_at")
        age_sec: float | None = None
        if hasattr(started, "timestamp"):
            age_sec = datetime.now(timezone.utc).timestamp() - float(started.timestamp())
        elif isinstance(started, datetime):
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            age_sec = (datetime.now(timezone.utc) - started).total_seconds()

        if age_sec is None:
            return False, "running_unknown_age_proceed"

        if age_sec >= stale_lock_takeover_sec:
            logger.warning(
                "[LineageSync] Global extraction marked running for %.0fs — taking over (stale lock).",
                age_sec,
            )
            return False, "stale_lock_takeover"

        if age_sec < overlap_skip_sec:
            return True, f"overlap_running_age_{int(age_sec)}s"

        return False, "running_but_past_overlap_window"
    except Exception as e:
        logger.warning("[LineageSync] overlap check failed (proceeding): %s", e)
        return False, "overlap_check_error"


def should_skip_table_lineage_refresh(
    existing_doc: dict[str, Any] | None,
    *,
    cooldown_sec: int,
) -> tuple[bool, str]:
    if not existing_doc:
        return False, "no_doc"
    if str(existing_doc.get("extraction_status") or "") != "running":
        return False, "not_running"
    iso = existing_doc.get("single_refresh_started_iso")
    if not iso or not isinstance(iso, str):
        return False, "no_start_iso"
    age = _iso_age_seconds(iso)
    if age is None:
        return True, "unknown_age_skip"
    if age < cooldown_sec:
        return True, f"cooldown_{int(age)}s"
    return False, "cooldown_expired"
