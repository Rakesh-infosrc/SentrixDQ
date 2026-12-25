"""Databricks anomaly store facade."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from app.providers.databricks import kv_document_store as kv

AnomalyStatus = Literal["open", "ack", "closed"]
_NS = "anomalies"


def _doc_id(metric: str, timestamp_iso: str) -> str:
    return f"METRIC--{metric.replace('/', '--')}--TS--{timestamp_iso.replace('/', '--')}"


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "pk": doc.get("pk"),
        "sk": doc.get("sk"),
        "metric": doc.get("metric"),
        "timestamp_iso": doc.get("timestamp_iso"),
        "value": doc.get("value"),
        "z_score": doc.get("z_score"),
        "severity": doc.get("severity"),
        "status": doc.get("status"),
        "details": doc.get("details_json") or {},
        "created_at": doc.get("created_at"),
    }


def put_anomaly(
    *,
    env: str,
    datasource: str,
    table_name: str,
    metric: str,
    timestamp_iso: str,
    value: float | None,
    z_score: float | None,
    severity: str,
    status: AnomalyStatus = "open",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pk = f"ENV--{env}--DS--{datasource}--TABLE--{table_name}"
    sk = _doc_id(metric, timestamp_iso)
    doc_id = f"{pk}--{sk}"
    now = datetime.now(timezone.utc).isoformat()
    data: dict[str, Any] = {
        "anomaly_id": doc_id,
        "pk": pk,
        "sk": sk,
        "datasource": datasource,
        "table_name": table_name,
        "metric": metric,
        "timestamp_iso": timestamp_iso,
        "value": value,
        "z_score": z_score,
        "severity": severity,
        "status": status,
        "details_json": details or {},
        "created_at": now,
    }
    kv.kv_set(_NS, doc_id, data, datasource=datasource)
    return {"pk": pk, "sk": sk, "created_at": now}


def list_anomalies(env: str, datasource: str, table_name: str, *, days: int = 7) -> list[dict[str, Any]]:
    pk = f"ENV--{env}--DS--{datasource}--TABLE--{table_name}"
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))).isoformat()
    docs = [
        d for d in kv.kv_list(_NS, datasource=datasource)
        if d.get("pk") == pk and str(d.get("created_at") or "") >= cutoff
    ]
    out = [_parse_doc(d) for d in docs]
    out.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
    return out


def update_anomaly_status(pk: str, sk: str, status: AnomalyStatus) -> dict[str, Any]:
    doc_id = f"{pk}--{sk}"
    doc = kv.kv_get(_NS, doc_id)
    if doc:
        doc["status"] = status
        kv.kv_set(_NS, doc_id, doc, datasource=doc.get("datasource"))
    return {"pk": pk, "sk": sk, "status": status}
