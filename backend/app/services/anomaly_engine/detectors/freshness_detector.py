from typing import Any, Dict
from datetime import datetime, timezone
import pandas as pd
from . import AnomalyDetector

class FreshnessDetector(AnomalyDetector):
    """
    Detects delayed data pipelines based on freshness metrics.
    """

    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        latest = df.iloc[-1]
        metric_id = latest['metric_id']
        
        if "data_delay_minutes" not in metric_id and "last_updated" not in metric_id:
            return {"score": 0.0, "details": "not_a_freshness_metric"}
            
        observed_delay = latest['value'] # Assume this is minutes
        
        # Freshness threshold (e.g., 3x historical mean or fixed 24h)
        historical_delay_mean = df.iloc[:-1]['value'].mean()
        historical_delay_std = df.iloc[:-1]['value'].std()
        
        expected_threshold = historical_delay_mean + (3 * historical_delay_std) if historical_delay_std > 0 else 60
        
        score = 0.0
        if observed_delay > expected_threshold:
            score = min(1.0, observed_delay / (2 * expected_threshold))
            
        return {
            "score": score,
            "details": {
                "method": "freshness",
                "observed_delay_min": float(observed_delay),
                "expected_threshold_min": float(expected_threshold)
            }
        }
