import statistics
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple

from app.domain.anomaly_models import (
    AnomalyObservation, 
    AnomalyRuleConfig, 
    AnomalyStatus, 
    SensitivityLevel,
    FeedbackType
)

def get_training_series(
    observations: List[AnomalyObservation], 
    config: AnomalyRuleConfig
) -> List[Tuple[datetime, float]]:
    """
    Filters and prepares historical observations for training.
    
    1. Filter by training window.
    2. Exclude points in training_exclusions.
    3. Exclude anomalies if exclude_anomalies_by_default is True, 
       UNLESS user marked them as normal.
    4. Include only points in training_inclusions (if provided).
    """
    now = datetime.now(timezone.utc)
    
    series = []
    
    # Sort observations by execution time descending
    sorted_obs = sorted(observations, key=lambda x: x.execution_ts, reverse=True)
    
    for obs in sorted_obs:
        # 1. Training window check
        obs_ts = obs.execution_ts
        if obs_ts.tzinfo is None:
            obs_ts = obs_ts.replace(tzinfo=timezone.utc)
            
        delta = (now - obs_ts).days
        if delta > config.training_window_days:
            continue
            
        # 2. Exclusions (TimeRange)
        ts = obs_ts
        is_excluded = False
        for ex in config.training_exclusions:
            ex_start = ex.start_ts
            if ex_start.tzinfo is None: ex_start = ex_start.replace(tzinfo=timezone.utc)
            ex_end = ex.end_ts
            if ex_end.tzinfo is None: ex_end = ex_end.replace(tzinfo=timezone.utc)
            
            if ex_start <= ts <= ex_end:
                is_excluded = True
                break
        if is_excluded:
            continue
            
        # 3. Anomaly policy
        # If it's an anomaly (WARN/ALERT), we might exclude it
        is_anomaly = obs.status in [AnomalyStatus.WARN, AnomalyStatus.ALERT]
        if is_anomaly and config.training_data_policy.exclude_anomalies_by_default:
            # Check if user marked it as normal
            if obs.user_feedback != FeedbackType.MARKED_NORMAL:
                continue
        
        # 4. Inclusions (if any provided)
        if config.training_inclusions:
            is_included = False
            for inc in config.training_inclusions:
                inc_start = inc.start_ts
                if inc_start.tzinfo is None: inc_start = inc_start.replace(tzinfo=timezone.utc)
                inc_end = inc.end_ts
                if inc_end.tzinfo is None: inc_end = inc_end.replace(tzinfo=timezone.utc)
                
                if inc_start <= ts <= inc_end:
                    is_included = True
                    break
            if not is_included:
                continue
                
        series.append((ts, obs.observed_value))
        
    # Return sorted by time ascending for training
    return sorted(series, key=lambda x: x[0])

def train_thresholds(
    series: List[Tuple[datetime, float]], 
    sensitivity: SensitivityLevel
) -> Tuple[float, float, dict]:
    """
    Computes thresholds using Median and Median Absolute Deviation (MAD).
    """
    if not series:
        return 0.0, 0.0, {"error": "empty_series"}
        
    values = [v for _, v in series]
    median = statistics.median(values)
    
    # MAD = median(|x_i - median|)
    abs_devs = [abs(v - median) for v in values]
    mad = statistics.median(abs_devs)
    
    # sigma approx 1.4826 * MAD
    sigma = 1.4826 * mad
    
    # Sensitivity factor k
    k_map = {
        SensitivityLevel.LOW: 4.0,
        SensitivityLevel.MEDIUM: 3.0,
        SensitivityLevel.HIGH: 2.0
    }
    k = k_map.get(sensitivity, 3.0)
    
    # Guard: if sigma is too small (e.g. constant data), use a default band
    if sigma < 1e-6:
        low = median * 0.97
        high = median * 1.03
        method = "percent_band_fallback"
    else:
        low = median - k * sigma
        high = median + k * sigma
        method = "mad_sigma"
        
    return low, high, {
        "median": median,
        "mad": mad,
        "sigma": sigma,
        "k": k,
        "method": method,
        "point_count": len(values)
    }

def classify_observation(
    value: float, 
    low: float, 
    high: float, 
    sensitivity: SensitivityLevel,
    model_meta: dict
) -> Tuple[AnomalyStatus, float, str]:
    """
    Classifies a new observation based on trained thresholds.
    """
    sigma = model_meta.get("sigma", 0)
    
    # Anomaly Score based on distance from median in sigmas
    median = model_meta.get("median", 0)
    if sigma > 1e-6:
        score = abs(value - median) / sigma
    else:
        # Fallback score if sigma is near zero
        score = abs(value - median) / (abs(median) * 0.01 + 1e-9)

    # Within bounds -> OK
    if low <= value <= high:
        return AnomalyStatus.OK, score, "WITHIN_LEARNED_BOUNDS"
        
    # Outside bounds, check WARN vs ALERT
    # Define warn band based on sensitivity
    warn_band_k_map = {
        SensitivityLevel.LOW: 1.5,
        SensitivityLevel.MEDIUM: 1.0,
        SensitivityLevel.HIGH: 0.5
    }
    warn_band_k = warn_band_k_map.get(sensitivity, 1.0)
    
    # If sigma is usable
    if sigma > 1e-6:
        warn_distance = warn_band_k * sigma
        if value < low:
            if (low - value) <= warn_distance:
                return AnomalyStatus.WARN, score, "NEAR_THRESHOLD_LOW"
            else:
                return AnomalyStatus.ALERT, score, "OUTSIDE_THRESHOLD_LOW"
        else: # value > high
            if (value - high) <= warn_distance:
                return AnomalyStatus.WARN, score, "NEAR_THRESHOLD_HIGH"
            else:
                return AnomalyStatus.ALERT, score, "OUTSIDE_THRESHOLD_HIGH"
    else:
        # Fallback if sigma is zero
        return AnomalyStatus.ALERT, score, "OUTSIDE_PERCENT_BAND"

def get_recommendation(
    status: AnomalyStatus, 
    value: float, 
    low: float, 
    high: float,
    insufficient_data: bool = False
) -> Optional[str]:
    if insufficient_data:
        return "Insufficient training data. Thresholds may be unreliable. Run the rule more frequently or increase training window."
        
    if status == AnomalyStatus.ALERT:
        return "Value significantly deviates from history. If this is expected, mark it as normal to update thresholds."
    elif status == AnomalyStatus.WARN:
        return "Value slightly deviates from history. Consider monitoring or adjusting sensitivity if this repeatably causes warnings."
        
    return None
