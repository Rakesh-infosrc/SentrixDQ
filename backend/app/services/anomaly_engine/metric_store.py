from datetime import datetime, timedelta, timezone
from typing import Any
import logging

logger = logging.getLogger(__name__)


class MetricStore:
    """In-memory metric observations for Databricks deployments."""

    def __init__(self):
        self._observations: list[dict[str, Any]] = []

    def store_observations(self, observations: list[dict[str, Any]]):
        self._observations.extend(observations)
        logger.info("Stored %s metric observations (in-memory)", len(observations))

    def get_history(self, metric_id: str, days: int = 30) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        return [
            obs
            for obs in self._observations
            if obs.get("metric_id") == metric_id
            and str(obs.get("timestamp") or "") >= cutoff.isoformat()
        ]
