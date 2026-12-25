from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.domain.anomaly_models import AnomalyRuleConfig, AnomalyStatus, ThresholdMode, SensitivityLevel
from app.services.anomaly import auto_threshold

from app.services.anomaly_engine.feature_engineering import FeatureEngineer
from app.services.anomaly_engine.anomaly_scorer import AnomalyScorer

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Singletons for the engine
_feature_engineer = FeatureEngineer()
_scorer = AnomalyScorer()

def sanitize_for_storage(data: Any) -> Any:
    """
    Recursively converts numpy/pandas types to native Python types for Firestore.
    """
    if isinstance(data, dict):
        return {k: sanitize_for_storage(v) for k, v in data.items()}
    elif isinstance(data, (list, tuple)):
        return [sanitize_for_storage(v) for v in data]
    elif isinstance(data, (np.integer, np.int64, np.int32)):
        return int(data)
    elif isinstance(data, (np.floating, np.float64, np.float32)):
        return float(data)
    elif isinstance(data, (np.bool_, bool)) and hasattr(data, "item"):
        return data.item()
    elif isinstance(data, np.ndarray):
        return sanitize_for_storage(data.tolist())
    elif pd.isna(data):
        return None
    return data

@dataclass
class EvaluationResult:
    """Result of anomaly evaluation."""

    status: AnomalyStatus
    reason_code: str
    observed_value: float
    expected_value: float | None
    threshold_low: float | None
    threshold_high: float | None
    deviation_pct: float | None
    z_score: float | None
    anomaly_score: float | None
    recommendation_text: str | None
    details_json: dict[str, Any]


def evaluate_anomaly(
    rule: AnomalyRuleConfig,
    observed_value: float,
    training_series: list[tuple[datetime, float]],
) -> EvaluationResult:
    """
    Evaluate an observed value against thresholds (AUTO or MANUAL).
    """
    if rule.threshold_mode == ThresholdMode.MANUAL:
        return _evaluate_manual(rule, observed_value)
    else:
        return _evaluate_auto_ensemble(rule, observed_value, training_series)


def _evaluate_manual(rule: AnomalyRuleConfig, observed_value: float) -> EvaluationResult:
    # Use manual bounds or fall back to legacy expected_min/max
    low = rule.manual_min if rule.manual_min is not None else rule.expected_min
    high = rule.manual_max if rule.manual_max is not None else rule.expected_max
    
    if low is None or high is None:
        return EvaluationResult(
            status=AnomalyStatus.ERROR,
            reason_code="MISSING_THRESHOLDS",
            observed_value=observed_value,
            expected_value=None,
            threshold_low=None,
            threshold_high=None,
            deviation_pct=None,
            z_score=None,
            anomaly_score=None,
            recommendation_text="Threshold mode is MANUAL but bounds are not set.",
            details_json={},
        )

    # Basic bounds check for manual
    if low <= observed_value <= high:
        return EvaluationResult(
            status=AnomalyStatus.OK,
            reason_code="WITHIN_MANUAL_BOUNDS",
            observed_value=observed_value,
            expected_value=(low + high) / 2,
            threshold_low=low,
            threshold_high=high,
            deviation_pct=None,
            z_score=None,
            anomaly_score=0.0,
            recommendation_text=None,
            details_json={"low": low, "high": high},
        )
    
    # Simple deviation calculation
    if observed_value < low:
        dev_pct = (low - observed_value) / low * 100.0 if low != 0 else 100.0
        reason = "OUTSIDE_MANUAL_LOW"
    else:
        dev_pct = (observed_value - high) / high * 100.0 if high != 0 else 100.0
        reason = "OUTSIDE_MANUAL_HIGH"

    return EvaluationResult(
        status=AnomalyStatus.ALERT,
        reason_code=reason,
        observed_value=observed_value,
        expected_value=(low + high) / 2,
        threshold_low=low,
        threshold_high=high,
        deviation_pct=dev_pct,
        z_score=None,
        anomaly_score=1.0,
        recommendation_text=f"Value {observed_value} is outside manual bounds [{low}, {high}].",
        details_json={"low": low, "high": high},
    )


def _evaluate_auto_ensemble(
    rule: AnomalyRuleConfig, 
    observed_value: float, 
    training_series: list[tuple[datetime, float]]
) -> EvaluationResult:
    
    # 1. Prepare history for Feature Engineering
    # We append the current point to history to compute features for it
    history = []
    for ts, val in training_series:
        history.append({"timestamp": ts.isoformat(), "value": val, "metric_id": rule.metric_name, "metric_type": "numeric"})
    
    # Add current point
    history.append({"timestamp": datetime.now(timezone.utc).isoformat(), "value": observed_value, "metric_id": rule.metric_name, "metric_type": "numeric"})
    
    # 2. Run Engine
    try:
        df_features = _feature_engineer.compute_features(history)
        # The scorer expects 'metric_type'. We can infer or default.
        metric_type = "numeric"
        if "freshness" in rule.metric_name.lower() or "delay" in rule.metric_name.lower():
            metric_type = "freshness"
            
        score_result = _scorer.score(df_features, metric_type)
        
        # 3. Map result back to EvaluationResult
        status_map = {
            "OK": AnomalyStatus.OK,
            "WARN": AnomalyStatus.WARN,
            "ALERT": AnomalyStatus.ALERT
        }
        
        # Extract thresholds from detectors
        model_details = score_result.get("model_details", {})
        
        # Prioritize Prophet bounds if available
        prophet_details = model_details.get("prophet", {})
        low = prophet_details.get("lower_bound")
        high = prophet_details.get("upper_bound")
        
        # Fallback to Statistical if Prophet is missing (e.g. < 30 points)
        if low is None or high is None:
            stats_details = model_details.get("statistical", {})
            low, high = stats_details.get("mad_range", [None, None])
        
        # Last resort: check freshness detector
        if low is None and high is None:
            fresh_details = model_details.get("freshness", {})
            if "expected_threshold_min" in fresh_details:
                low = 0.0
                high = fresh_details["expected_threshold_min"]
        
        # Fallback recommendations
        rec = None
        if score_result["classification"] != "OK":
            rec = f"Hybrid engine ({score_result.get('engine_version', 'v2')}) detected anomaly with score {score_result['final_anomaly_score']:.2f}. "
            if prophet_details and not prophet_details.get("is_anomaly") == False:
                 rec += f"Forecast expected {prophet_details.get('expected', 0):.2f} but saw {observed_value:.2f}."
            elif model_details.get("statistical", {}).get("z_score"):
                rec += f"Z-Score: {model_details['statistical']['z_score']:.1f}."
        
        return EvaluationResult(
            status=status_map.get(score_result["classification"], AnomalyStatus.OK),
            reason_code=f"ENSEMBLE_{score_result['classification']}",
            observed_value=observed_value,
            expected_value=prophet_details.get("expected") or model_details.get("statistical", {}).get("mean"),
            threshold_low=low,
            threshold_high=high,
            deviation_pct=model_details.get("statistical", {}).get("deviation_pct"),
            z_score=model_details.get("statistical", {}).get("z_score"),
            anomaly_score=score_result["final_anomaly_score"],
            recommendation_text=rec,
            details_json=sanitize_for_storage(score_result)
        )
        
    except Exception as e:
        logger.error(f"Ensemble evaluation failed for {rule.metric_name}: {str(e)}")
        # Fallback to legacy or error
        return EvaluationResult(
            status=AnomalyStatus.ERROR,
            reason_code="ENSEMBLE_FAILURE",
            observed_value=observed_value,
            expected_value=None,
            threshold_low=None,
            threshold_high=None,
            deviation_pct=None,
            z_score=None,
            anomaly_score=None,
            recommendation_text=f"Ensemble error: {str(e)}",
            details_json={}
        )
