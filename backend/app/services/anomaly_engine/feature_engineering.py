import pandas as pd
from typing import Any, Dict, List
import numpy as np

class FeatureEngineer:
    """
    Computes derived features from historical metric observations.
    """
    
    def compute_features(self, history: List[Dict[str, Any]]) -> pd.DataFrame:
        if not history:
            return pd.DataFrame()
            
        df = pd.DataFrame(history)
        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
        df = df.sort_values('timestamp')
        df['value'] = pd.to_numeric(df['value'])
        
        # Use timestamp as index for time-based rolling windows
        df = df.set_index('timestamp')
        
        # 1. Rolling Statistics
        df['rolling_mean_7d'] = df['value'].rolling(window='7D').mean()
        df['rolling_std_7d'] = df['value'].rolling(window='7D').std()
        df['rolling_median_30d'] = df['value'].rolling(window='30D').median()
        
        # 2. Seasonality Features
        df['day_of_week'] = df.index.dayofweek
        df['hour_of_day'] = df.index.hour
        
        # Compute seasonal averages (this would ideally be done over a larger group, but here we add it per row)
        df['avg_value_by_day_of_week'] = df.groupby('day_of_week')['value'].transform('mean')
        df['avg_value_by_hour_of_day'] = df.groupby('hour_of_day')['value'].transform('mean')
        
        # 3. Trend Features
        # Simple slope over last 7 observations
        idx_series = df.index.to_series()
        df['trend_slope'] = df['value'].diff() / idx_series.diff().dt.total_seconds().values
        
        # Week over week growth (approximate if daily)
        df['prev_week_value'] = df['value'].shift(7)
        df['wow_growth'] = (df['value'] - df['prev_week_value']) / df['prev_week_value'].replace(0, np.nan)
        
        # 4. Volatility Indicators
        df['variance_7d'] = df['value'].rolling(window='7D').var()
        df['moving_std_30d'] = df['value'].rolling(window='30D').std()
        
        return df
