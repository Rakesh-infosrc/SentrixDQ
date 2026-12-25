"""Databricks anomaly observations store facade."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.domain.anomaly_models import AnomalyObservation
from app.providers.databricks import kv_document_store as kv

_NS = "anomaly_observations"


def _doc_id(anomaly_rule_id: str, execution_ts: datetime) -> str:
    return f"{anomaly_rule_id.replace('/', '--')}__{execution_ts.isoformat()}"


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "observation_id": doc.get("observation_id"),
        "anomaly_rule_id": doc.get("anomaly_rule_id"),
        "datasource": doc.get("datasource"),
        "metric_name": doc.get("metric_name"),
        "observed_value": doc.get("observed_value"),
        "threshold_low": doc.get("threshold_low"),
        "threshold_high": doc.get("threshold_high"),
        "status": doc.get("status"),
        "reason_code": doc.get("reason_code"),
        "recommendation_text": doc.get("recommendation_text"),
        "anomaly_score": doc.get("anomaly_score"),
        "is_in_training_set": doc.get("is_in_training_set", True),
        "user_feedback": doc.get("user_feedback"),
        "z_score": doc.get("z_score"),
        "deviation_pct": doc.get("deviation_pct"),
        "execution_ts": doc.get("execution_ts"),
        "execution_duration_ms": doc.get("execution_duration_ms"),
        "details_json": doc.get("details_json") or {},
        "expected_min": doc.get("expected_min"),
        "expected_max": doc.get("expected_max"),
    }


def put_observation(obs: AnomalyObservation) -> None:
    doc_id = _doc_id(obs.anomaly_rule_id, obs.execution_ts)
    data = obs.model_dump(mode="json")
    data["observation_id"] = str(obs.observation_id)
    kv.kv_set(_NS, doc_id, data, datasource=data.get("datasource"))


def list_observations_objs(anomaly_rule_id: str, days: int = 7) -> list[AnomalyObservation]:
    return [AnomalyObservation(**obs) for obs in list_observations(anomaly_rule_id, days)]


def list_observations(anomaly_rule_id: str, days: int = 7) -> list[dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    docs = [d for d in kv.kv_list(_NS) if d.get("anomaly_rule_id") == anomaly_rule_id]
    out = [_parse_doc(d) for d in docs if str(d.get("execution_ts") or "") >= cutoff]
    out.sort(key=lambda d: str(d.get("execution_ts") or ""), reverse=True)
    return out


def update_observation_feedback(observation_id: str, feedback: str, is_in_training: bool) -> None:
    for doc_id, doc in kv.kv_stream(_NS):
        if str(doc.get("observation_id")) == str(observation_id):
            doc["user_feedback"] = feedback
            doc["is_in_training_set"] = is_in_training
            kv.kv_set(_NS, doc_id, doc, datasource=doc.get("datasource"))
            return


def latest_observation(anomaly_rule_id: str) -> dict[str, Any] | None:
    observations = list_observations(anomaly_rule_id, days=3650)
    return observations[0] if observations else None


def fetch_latest_observations_batch(datasource: str, days: int = 30) -> dict[str, dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    latest: dict[str, dict[str, Any]] = {}
    for doc in kv.kv_list(_NS, datasource=datasource):
        if str(doc.get("execution_ts") or "") < cutoff:
            continue
        obs = _parse_doc(doc)
        arid = obs.get("anomaly_rule_id")
        if arid and (arid not in latest or str(obs.get("execution_ts") or "") > str(latest[arid].get("execution_ts") or "")):
            latest[arid] = obs
    return latest


def delete_all_observations(dry_run: bool = False) -> int:
    if dry_run:
        return len(kv.kv_list(_NS))
    return kv.kv_delete_namespace(_NS)
