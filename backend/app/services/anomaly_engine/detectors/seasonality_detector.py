from typing import Any, Dict
import pandas as pd
from . import AnomalyDetector

class SeasonalityDetector(AnomalyDetector):
    """
    Detects anomalies relative to seasonal patterns (Day of Week, Hour of Day).
    """

    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        if df.empty or 'avg_value_by_day_of_week' not in df.columns:
            return {"score": 0.0, "details": {"reason": "seasonality_features_missing"}}
            
        latest = df.iloc[-1]
        observed = latest['value']
        
        # Compare to Day of Week baseline
        dow_avg = latest['avg_value_by_day_of_week']
        hod_avg = latest['avg_value_by_hour_of_day']
        
        # Use a combination of both for the baseline
        seasonal_baseline = (dow_avg + hod_avg) / 2
        
        # Calculate deviation from seasonal baseline
        deviation = abs(observed - seasonal_baseline)
        
        # Use historical std to normalize
        std = df['value'].std()
        score = min(1.0, deviation / (3 * std)) if std > 0 else 0.0
        
        return {
            "score": score,
            "details": {
                "method": "seasonality",
                "seasonal_baseline": float(seasonal_baseline),
                "dow_avg": float(dow_avg),
                "hod_avg": float(hod_avg),
                "observed": float(observed)
            }
        }
