from typing import Any, Dict
import pandas as pd
import numpy as np
from . import AnomalyDetector

class ForecastingDetector(AnomalyDetector):
    """
    Predicts expected metric values based on historical trends.
    Uses Exponential Moving Average as a lightweight forecasting model.
    """
    
    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        if df.empty or len(df) < 14: # Need at least 2 weeks of daily data for decent EMA
            return {"score": 0.0, "details": {"reason": "insufficient_history"}}
            
        # Use Simple Exponential Smoothing (EWMA) as a proxy for forecasting
        # In a production environment, you would use 'statsmodels.tsa.holtwinters' or 'prophet'
        df['ema'] = df['value'].ewm(span=7).mean()
        
        expected_value = df.iloc[-2]['ema'] if len(df) > 1 else df.iloc[-1]['value']
        observed_value = df.iloc[-1]['value']
        
        # Deviation calculation
        deviation = abs(observed_value - expected_value)
        std_dev = df['value'].std()
        
        # Score is normalized deviation
        score = min(1.0, deviation / (3 * std_dev)) if std_dev > 0 else 0.0
        
        return {
            "score": score,
            "details": {
                "method": "forecasting (EMA)",
                "expected": float(expected_value),
                "observed": float(observed_value),
                "deviation_pct": float(deviation / expected_value) if expected_value != 0 else 0
            }
        }
