from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List
import uuid

class IncidentManager:
    """
    Groups related anomalies into a single incident based on time proximity and table.
    """
    
    def __init__(self, time_window_minutes: int = 60):
        self.time_window = timedelta(minutes=time_window_minutes)
        self.active_incidents: List[Dict[str, Any]] = []

    def group_anomalies(self, new_anomalies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Groups a batch of new anomalies into existing or new incidents.
        """
        incidents = []
        
        # In a real system, we'd fetch active incidents from a store (Firestore)
        # For this prototype, we'll demonstrate the logic
        
        for anomaly in new_anomalies:
            table = anomaly.get("table")
            timestamp = datetime.fromisoformat(anomaly.get("timestamp"))
            
            matched = False
            for incident in incidents:
                if incident["table"] == table:
                    incident_start = datetime.fromisoformat(incident["start_time"])
                    if abs((timestamp - incident_start).total_seconds()) < self.time_window.total_seconds():
                        incident["affected_metrics"].append(anomaly["metric_id"])
                        incident["severity"] = self._max_severity(incident["severity"], anomaly["classification"])
                        matched = True
                        break
            
            if not matched:
                new_incident = {
                    "incident_id": str(uuid.uuid4()),
                    "table": table,
                    "affected_metrics": [anomaly["metric_id"]],
                    "start_time": anomaly["timestamp"],
                    "severity": anomaly["classification"],
                    "status": "OPEN",
                    "root_cause_hint": f"Multiple anomalies detected in table {table}"
                }
                incidents.append(new_incident)
                
        return incidents

    def _max_severity(self, current: str, new_val: str) -> str:
        severity_map = {"OK": 0, "WARN": 1, "ALERT": 2}
        if severity_map.get(new_val, 0) > severity_map.get(current, 0):
            return new_val
        return current
        
