"""Snapshot document id helpers for Databricks-backed snapshot tables."""

from __future__ import annotations

import hashlib
import json


def lineage_snapshot_document_id(datasource: str, connection_key: str, table_name: str) -> str:
    raw = json.dumps(
        {"ds": (datasource or "").lower(), "cid": connection_key or "none", "tn": table_name},
        sort_keys=True,
        separators=(",", ":"),
    )
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]
    return f"lineage_tbl::{h}"[:700]


def asset_drilldown_snapshot_document_id(datasource: str, connection_key: str, table_name: str) -> str:
    raw = json.dumps(
        {"ds": (datasource or "").lower(), "cid": connection_key or "none", "tn": table_name},
        sort_keys=True,
        separators=(",", ":"),
    )
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]
    return f"asset_drill::{h}"[:700]


def column_lineage_snapshot_document_id(
    datasource: str, connection_key: str, table_name: str, columns_key: str
) -> str:
    raw = json.dumps(
        {
            "ds": (datasource or "").lower(),
            "cid": connection_key or "none",
            "tn": table_name,
            "ck": (columns_key or "").lower(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]
    return f"col_lineage::{h}"[:700]


def upstream_health_snapshot_document_id(datasource: str, connection_key: str, table_name: str) -> str:
    raw = json.dumps(
        {"ds": (datasource or "").lower(), "cid": connection_key or "none", "tn": table_name},
        sort_keys=True,
        separators=(",", ":"),
    )
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]
    return f"upstream_health_tbl::{h}"[:700]


def kpi_snapshot_document_id(user_id: str, scope_key: str) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    return f"kpi_context::{safe_uid}::{scope_key}"[:700]


def priority_assets_snapshot_document_id(user_id: str, scope_key: str, limit: int) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    return f"priority_assets::{safe_uid}::{scope_key}::lim{int(limit)}"[:700]


def rule_trends_snapshot_document_id(user_id: str, scope_key: str, days: int) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    return f"rule_trends::{safe_uid}::{scope_key}::d{int(days)}"[:700]


def feed_failures_snapshot_document_id(user_id: str, scope_key: str, limit: int) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    return f"feed_failures::{safe_uid}::{scope_key}::lim{int(limit)}"[:700]


def executive_snapshot_document_id(user_id: str, scope_key: str) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    return f"executive::{safe_uid}::{scope_key}"[:700]


def governance_snapshot_document_id(
    user_id: str,
    scope_key: str,
    mode: str,
    failure_hours: int,
) -> str:
    safe_uid = (user_id or "unknown").replace("/", "--").replace(".", "_")
    safe_mode = (mode or "monitored").replace("/", "--")
    return f"governance::{safe_uid}::{scope_key}::m{safe_mode}::h{int(failure_hours)}"[:700]
