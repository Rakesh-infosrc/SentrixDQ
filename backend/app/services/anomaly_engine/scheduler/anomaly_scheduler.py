from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from typing import Any, Dict, List
import logging

from app.services.anomaly_engine.metric_collector import MetricCollector
from app.services.anomaly_engine.metric_store import MetricStore
from app.services.anomaly_engine.feature_engineering import FeatureEngineer
from app.services.anomaly_engine.anomaly_scorer import AnomalyScorer
from app.services.anomaly_engine.incident_manager import IncidentManager
from app.services.anomaly_engine.alert_service import AlertService
from app.domain.models import DatasourceType

logger = logging.getLogger(__name__)

class AnomalyScheduler:
    """
    Orchestrates the end-to-end anomaly detection pipeline on a schedule.
    """
    
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.metric_store = MetricStore()
        self.feature_engineer = FeatureEngineer()
        self.scorer = AnomalyScorer()
        self.incident_manager = IncidentManager()
        self.alert_service = AlertService()

    def start(self):
        if not self.scheduler.running:
            self.scheduler.start()
            logger.info("Anomaly Engine Scheduler started.")

    def add_table_job(self, connection_id: str, datasource: DatasourceType, table_name: str, schedule: str = "0 * * * *"):
        """
        Adds a scheduled job for a specific table.
        Default: Hourly.
        """
        job_id = f"{connection_id}_{table_name}_anomaly_run"
        self.scheduler.add_job(
            self.run_pipeline,
            CronTrigger.from_crontab(schedule),
            args=[connection_id, datasource, table_name],
            id=job_id,
            replace_existing=True
        )
        logger.info(f"Scheduled anomaly job for {table_name} with cron: {schedule}")

    async def run_pipeline(self, connection_id: str, datasource: DatasourceType, table_name: str):
        """
        The core pipeline: Discovery -> Collection -> Storage -> Feature Eng -> Detection -> Scoring -> Incidents -> Alerts.
        """
        logger.info(f"Running anomaly pipeline for {table_name}")
        
        # 1 & 2. Discovery & Collection
        # NOTE: In a real system, you'd fetch schema_info from a cached store or INFORMATION_SCHEMA
        collector = MetricCollector(datasource, connection_id)
        # Mocking schema_info for demonstration
        schema_info = [{"name": "id", "type": "int"}, {"name": "created_at", "type": "timestamp"}]
        
        observations = await collector.collect_metrics(table_name, schema_info)
        
        # 3. Store Observations
        if observations:
            self.metric_store.store_observations(observations)
            
        # 4, 5 & 6. Feature Eng, Detection & Scoring
        anomalies = []
        for obs in observations:
            metric_id = obs["metric_id"]
            history = self.metric_store.get_history(metric_id, days=30)
            
            if len(history) >= 5: # Basic minimum for any model
                df_features = self.feature_engineer.compute_features(history)
                score_result = self.scorer.score(df_features, obs["metric_type"])
                
                if score_result["classification"] != "OK":
                    anomaly_event = {**obs, **score_result}
                    anomalies.append(anomaly_event)
                    await self.alert_service.send_anomaly_alert(anomaly_event)

        # 7. Incident Management
        if anomalies:
            incidents = self.incident_manager.group_anomalies(anomalies)
            for incident in incidents:
                await self.alert_service.send_incident_alert(incident)
                
        logger.info(f"Pipeline completed for {table_name}. Detected {len(anomalies)} anomalies.")
