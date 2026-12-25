from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import logging

from app.domain.models import DatasourceType
from app.services.sql_query_run import execute_query
from app.services.anomaly_engine.metric_discovery import DiscoveryEngine

logger = logging.getLogger(__name__)

class MetricCollector:
    """
    Orchestrates metric collection by executing discovered SQL queries in the warehouse.
    """
    
    def __init__(self, datasource: DatasourceType, connection_id: str):
        self.datasource = datasource
        self.connection_id = connection_id
        self.discovery_engine = DiscoveryEngine()

    async def collect_metrics(self, table_name: str, schema_info: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Discovers and executes metrics for a given table.
        Returns a list of observations.
        """
        metric_configs = self.discovery_engine.discover_metrics(table_name, schema_info)
        observations = []
        
        # In a real enterprise system, we should batch these queries into a single SELECT
        # for performance. For now, let's keep it modular.
        
        # Batching optimization: Group by table/column and combine SQL
        batch_sql = self._build_batch_sql(table_name, metric_configs)
        
        try:
            results = await execute_query(
                datasource=self.datasource,
                sql=batch_sql,
                connection_id=self.connection_id,
                limit=1
            )
            
            if results and results["rows"]:
                row = results["rows"][0]
                cols = results["columns"]
                
                # Zip columns and values
                result_map = dict(zip(cols, row))
                
                timestamp = datetime.now(timezone.utc).isoformat()
                
                for config in metric_configs:
                    metric_id = config["metric_id"]
                    # Map config back to result row
                    # We need a way to identify which column in SQL belongs to which metric_id
                    col_alias = self._get_alias_for_metric(config)
                    if col_alias in result_map:
                        observations.append({
                            "metric_id": metric_id,
                            "dataset": self.connection_id, # Or some datasource name
                            "table": table_name,
                            "column": config.get("column"),
                            "metric_type": config["metric_type"],
                            "timestamp": timestamp,
                            "value": result_map[col_alias],
                            "warehouse_source": self.datasource.value
                        })
                        
        except Exception as e:
            logger.error(f"Failed to collect metrics for {table_name}: {str(e)}")
            
        return observations

    def _get_alias_for_metric(self, config: Dict[str, Any]) -> str:
        # Create a safe SQL alias
        alias = config["metric_id"].replace(".", "_").replace("-", "_")
        return alias

    def _build_batch_sql(self, table_name: str, configs: List[Dict[str, Any]]) -> str:
        select_parts = []
        for config in configs:
            alias = self._get_alias_for_metric(config)
            select_parts.append(f"{config['sql']} AS {alias}")
            
        return f"SELECT {', '.join(select_parts)} FROM {table_name}"
