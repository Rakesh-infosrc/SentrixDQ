from typing import Any, List, Dict
import abc

class MetricTemplate:
    def __init__(self, name: str, metric_type: str, sql_template: str):
        self.name = name
        self.metric_type = metric_type
        self.sql_template = sql_template

class DiscoveryEngine:
    """
    Automatically generates metric configurations for tables and columns.
    """
    
    def __init__(self):
        self.volume_metrics = [
            MetricTemplate("row_count", "volume", "COUNT(*)"),
            MetricTemplate("table_size", "volume", "SUM(bytes)") # This might be warehouse specific
        ]
        
        self.freshness_metrics = [
            MetricTemplate("last_updated_timestamp", "freshness", "MAX({column})"),
            MetricTemplate("data_delay_minutes", "freshness", "DATEDIFF(minute, MAX({column}), CURRENT_TIMESTAMP)")
        ]
        
        self.column_metrics = [
            MetricTemplate("null_rate", "column", "COUNT(CASE WHEN {column} IS NULL THEN 1 END) * 1.0 / COUNT(*)"),
            MetricTemplate("distinct_count", "column", "COUNT(DISTINCT {column})"),
            MetricTemplate("duplicate_ratio", "column", "(COUNT({column}) - COUNT(DISTINCT {column})) * 1.0 / NULLIF(COUNT({column}), 0)"),
            MetricTemplate("min_value", "column", "MIN({column})"),
            MetricTemplate("max_value", "column", "MAX({column})"),
            MetricTemplate("average_value", "column", "AVG({column})"),
            MetricTemplate("percentile_25", "column", "PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY {column})"),
            MetricTemplate("percentile_50", "column", "PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY {column})"),
            MetricTemplate("percentile_75", "column", "PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY {column})"),
        ]
        
        self.distribution_metrics = [
             MetricTemplate("histogram", "distribution", "APPROX_TOP_K({column}, 20)") # Approximation for distribution
        ]

    def discover_metrics(self, table_name: str, schema_info: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Generates a list of metric definitions based on table schema.
        """
        metrics = []
        
        # 1. Volume Metrics (Table Level)
        for tmpl in self.volume_metrics:
            if tmpl.name == "table_size": continue # table_size usually needs separate metadata query
            metrics.append({
                "metric_id": f"{table_name}.{tmpl.name}",
                "metric_type": tmpl.metric_type,
                "sql": tmpl.sql_template,
                "table": table_name
            })
            
        # 2. Column & Distribution Metrics
        for col in schema_info:
            col_name = col["name"]
            col_type = col["type"].upper()
            
            # Numeric columns get more metrics
            is_numeric = any(t in col_type for t in ["INT", "FLOAT", "DECIMAL", "DOUBLE", "NUMBER"])
            is_temporal = any(t in col_type for t in ["TIMESTAMP", "DATE", "TIME"])
            
            # Common column metrics
            for tmpl in self.column_metrics:
                if tmpl.name in ["min_value", "max_value", "average_value", "percentile_25", "percentile_50", "percentile_75"] and not is_numeric:
                    continue
                
                metrics.append({
                    "metric_id": f"{table_name}.{tmpl.name}.{col_name}",
                    "metric_type": tmpl.metric_type,
                    "sql": tmpl.sql_template.format(column=col_name),
                    "table": table_name,
                    "column": col_name
                })
            
            # Freshness
            if is_temporal:
                for tmpl in self.freshness_metrics:
                    metrics.append({
                        "metric_id": f"{table_name}.{tmpl.name}.{col_name}",
                        "metric_type": tmpl.metric_type,
                        "sql": tmpl.sql_template.format(column=col_name),
                        "table": table_name,
                        "column": col_name
                    })
                    
            # Distribution
            metrics.append({
                "metric_id": f"{table_name}.histogram.{col_name}",
                "metric_type": "distribution",
                "sql": self.distribution_metrics[0].sql_template.format(column=col_name),
                "table": table_name,
                "column": col_name
            })
            
        return metrics
