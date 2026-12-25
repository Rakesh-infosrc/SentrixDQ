"""Databricks anomaly rules store facade."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.domain.anomaly_models import AnomalyRuleConfig
from app.providers.databricks import kv_document_store as kv

_NS = "anomaly_rules"


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "anomaly_rule_id": doc.get("anomaly_rule_id"),
        "table_name": doc.get("table_name"),
        "datasource": doc.get("datasource"),
        "config_json": doc.get("config_json"),
        "enabled": doc.get("enabled"),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
    }


def upsert_anomaly_rule(config: AnomalyRuleConfig) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    doc_id = config.anomaly_rule_id
    existing = kv.kv_get(_NS, doc_id) or {}
    config_dict = config.model_dump(mode="json")
    data = {
        "anomaly_rule_id": config.anomaly_rule_id,
        "table_name": config.table_name,
        "datasource": config.datasource.value if hasattr(config.datasource, "value") else str(config.datasource),
        "connection_id": config.connection_id,
        "config_json": config_dict,
        "enabled": config.enabled,
        "created_at": existing.get("created_at", now),
        "updated_at": now,
    }
    kv.kv_set(_NS, doc_id, data, datasource=data["datasource"])
    return data


def get_anomaly_rule(anomaly_rule_id: str, datasource: str | None = None) -> dict[str, Any] | None:
    doc = kv.kv_get(_NS, anomaly_rule_id)
    if not doc:
        return None
    if datasource and doc.get("datasource") != datasource:
        return None
    return _parse_doc(doc)


def list_anomaly_rules(datasource: str | None = None) -> list[dict[str, Any]]:
    from app.providers.databricks.control_plane_store import (
        fetch_all_documents,
        iter_connection_catalogs,
        sql_client_for_connection,
    )

    out: list[dict[str, Any]] = []
    for cid, cat in iter_connection_catalogs(datasource):
        if not cat:
            continue
        client = sql_client_for_connection(cid)
        if not client:
            continue
        try:
            docs = fetch_all_documents(client, cat, "config", "anomaly_rules")
            if datasource:
                docs = [d for d in docs if d.get("datasource") == datasource]
            out.extend(docs)
        except Exception:
            continue
    return [_parse_doc(d) for d in out]


def update_rule_training_metadata(
    anomaly_rule_id: str,
    last_trained_ts: datetime,
    low: float,
    high: float,
    model_version: str | None = None,
) -> None:
    doc = kv.kv_get(_NS, anomaly_rule_id)
    if not doc:
        return
    cfg = dict(doc.get("config_json") or {})
    cfg.update({
        "last_trained_ts": last_trained_ts.isoformat(),
        "last_threshold_low": low,
        "last_threshold_high": high,
        "last_model_version": model_version,
    })
    doc["config_json"] = cfg
    doc["updated_at"] = datetime.now(timezone.utc).isoformat()
    kv.kv_set(_NS, anomaly_rule_id, doc, datasource=doc.get("datasource"))


def delete_anomaly_rule(anomaly_rule_id: str, datasource: str) -> None:
    kv.kv_delete(_NS, anomaly_rule_id)
