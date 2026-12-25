from typing import Any, Dict, List
import logging

logger = logging.getLogger(__name__)

class AlertService:
    """
    Sends contextual alerts for detected anomalies and incidents.
    """
    
    async def send_anomaly_alert(self, anomaly: Dict[str, Any]):
        """
        Sends a single anomaly alert with context.
        """
        message = self._format_anomaly_message(anomaly)
        logger.info(f"ALERT SENT: {message}")
        
        # Integration hooks would go here
        # self._send_to_slack(message)
        # self._send_to_pagerduty(message)

    def _format_anomaly_message(self, anomaly: Dict[str, Any]) -> str:
        metric = anomaly.get("metric_id")
        observed = anomaly.get("value")
        score = anomaly.get("final_anomaly_score")
        
        # Extract details if available
        details = anomaly.get("model_details", {}).get("statistical", {})
        expected_range = details.get("mad_range", "N/A")
        
        msg = (
            f"🚨 *Anomaly Detected* 🚨\n"
            f"Metric: {metric}\n"
            f"Observed Value: {observed}\n"
            f"Expected Range: {expected_range}\n"
            f"Confidence Score: {score:.2f}\n"
            f"Possible Cause: Pipeline delay or Data Shift"
        )
        return msg

    async def send_incident_alert(self, incident: Dict[str, Any]):
        """
        Sends an incident alert grouping multiple anomalies.
        """
        metrics_list = ", ".join(incident["affected_metrics"])
        msg = (
            f"🔥 *Incident Alert* 🔥\n"
            f"Incident ID: {incident['incident_id']}\n"
            f"Affected Metrics: {metrics_list}\n"
            f"Severity: {incident['severity']}\n"
            f"Start Time: {incident['start_time']}"
        )
        logger.info(f"INCIDENT ALERT SENT: {msg}")
