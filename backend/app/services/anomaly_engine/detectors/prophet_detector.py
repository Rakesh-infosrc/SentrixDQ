from typing import Any, Dict
import pandas as pd
import numpy as np
import logging
from prophet import Prophet
from . import AnomalyDetector

logger = logging.getLogger(__name__)

class ProphetDetector(AnomalyDetector):
    """
    Monte Carlo-style anomaly detection using Meta Prophet.
    Learns trend, weekly and daily seasonality.
    Provides dynamic prediction intervals (yhat_lower, yhat_upper).
    """
    
    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        Expects a DataFrame with 'timestamp' and 'value' columns.
        """
        if df.empty or len(df) < 7: # Reduced to 7 so user sees it faster
            return {
                "score": 0.0, 
                "details": {
                    "reason": "insufficient_history", 
                    "points": len(df),
                    "required": 7
                }
            }
            
        try:
            # Prepare Prophet format
            # Using deep copy to avoid modifying original df
            # Ensure timestamp is a column
            df_reset = df.reset_index()
            p_df = df_reset[['timestamp', 'value']].copy()
            p_df.columns = ['ds', 'y']
            
            # Remove timezone if any, Prophet expects naive timestamps or specific format
            p_df['ds'] = pd.to_datetime(p_df['ds']).dt.tz_localize(None)
            
            # Current value (last point in df)
            latest_val = p_df.iloc[-1]['y']
            
            # Train on historical points (excluding the current point if we want pure prediction)
            # Actually standard practice is to fit all and look at residual for latest
            
            # Initialize Prophet with sensible defaults for data observability
            model = Prophet(
                interval_width=0.99, # 99% confidence interval (approx +/- 3 std)
                yearly_seasonality=False, # Often not enough data for yearly
                weekly_seasonality=True,
                daily_seasonality=True,
                changepoint_prior_scale=0.05 # Default sensitivity to trend changes
            )
            
            # Fit model
            model.fit(p_df)
            
            # Make prediction for the latest timestamp
            forecast = model.predict(p_df.tail(1))
            
            # Results
            yhat = float(forecast.iloc[0]['yhat'])
            yhat_lower = float(forecast.iloc[0]['yhat_lower'])
            yhat_upper = float(forecast.iloc[0]['yhat_upper'])
            
            # Is it an anomaly?
            is_anomaly = latest_val < yhat_lower or latest_val > yhat_upper
            
            # Score calculation (normalized distance beyond bound)
            score = 0.0
            if is_anomaly:
                if latest_val > yhat_upper:
                    score = min(1.0, (latest_val - yhat_upper) / (yhat_upper - yhat) if (yhat_upper - yhat) > 0 else 1.0)
                else:
                    score = min(1.0, (yhat_lower - latest_val) / (yhat - yhat_lower) if (yhat - yhat_lower) > 0 else 1.0)
                score = max(0.4, score) # Minimum 0.4 if it's an anomaly by index
            
            return {
                "score": score,
                "details": {
                    "method": "prophet",
                    "expected": yhat,
                    "lower_bound": yhat_lower,
                    "upper_bound": yhat_upper,
                    "observed": float(latest_val),
                    "is_anomaly": is_anomaly,
                    "trend": float(forecast.iloc[0]['trend']),
                    "weekly": float(forecast.iloc[0]['weekly']) if 'weekly' in forecast.columns else 0.0,
                    "daily": float(forecast.iloc[0]['daily']) if 'daily' in forecast.columns else 0.0
                }
            }
            
        except Exception as e:
            logger.error(f"Prophet evaluation failed: {str(e)}")
            return {
                "score": 0.0,
                "details": {"error": str(e), "method": "prophet"}
            }
