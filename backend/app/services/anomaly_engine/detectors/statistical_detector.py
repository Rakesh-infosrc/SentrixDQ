from typing import Any, Dict
import pandas as pd
import numpy as np
from . import AnomalyDetector

class StatisticalDetector(AnomalyDetector):
    """
    Detects spikes or drops using statistical deviation (MAD, Z-score, IQR).
    """
    
    def __init__(self, sensitivity: float = 3.0):
        self.sensitivity = sensitivity

    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        if df.empty or len(df) < 5:
            return {"score": 0.0, "details": {"reason": "insufficient_data"}}
            
        latest_val = df.iloc[-1]['value']
        history = df.iloc[:-1]['value']
        
        # 1. Median Absolute Deviation (MAD)
        median = history.median()
        mad = (history - median).abs().median()
        
        if mad == 0:
            # Fallback to small percentage band
            lower = median * 0.97
            upper = median * 1.03
        else:
            lower = median - (self.sensitivity * mad)
            upper = median + (self.sensitivity * mad)
            
        is_mad_anomaly = latest_val < lower or latest_val > upper
        mad_score = 1.0 if is_mad_anomaly else 0.0
        
        # 2. Z-Score
        mean = history.mean()
        std = history.std()
        z_score = (latest_val - mean) / std if std > 0 else 0
        z_score_norm = min(1.0, abs(z_score) / 5.0) # Normalize to 0-1
        
        # 3. IQR
        q1 = history.quantile(0.25)
        q3 = history.quantile(0.75)
        iqr = q3 - q1
        iqr_lower = q1 - (1.5 * iqr)
        iqr_upper = q3 + (1.5 * iqr)
        is_iqr_anomaly = latest_val < iqr_lower or latest_val > iqr_upper
        iqr_score = 1.0 if is_iqr_anomaly else 0.0
        
        # 4. Layer 1 — Statistical Baseline (Mean +/- 3 * STD) - specifically requested
        mean = float(history.mean())
        std = float(history.std())
        lower_std3 = mean - (3 * std)
        upper_std3 = mean + (3 * std)
        is_std_anomaly = latest_val < lower_std3 or latest_val > upper_std3
        std_score = 1.0 if is_std_anomaly else 0.0
        
        # Combine statistical scores - slightly giving more weight to MAD for robustness
        # but including the STD/Mean baseline.
        final_score = (mad_score * 0.4) + (z_score_norm * 0.2) + (iqr_score * 0.2) + (std_score * 0.2)
        
        return {
            "score": final_score,
            "details": {
                "method": "statistical",
                "mad_range": [lower, upper],
                "z_score": z_score,
                "iqr_range": [iqr_lower, iqr_upper],
                "std_range": [lower_std3, upper_std3],
                "mean": mean,
                "observed": latest_val
            }
        }
