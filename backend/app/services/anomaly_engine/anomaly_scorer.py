from typing import Any, Dict, List
import logging
from .detectors.statistical_detector import StatisticalDetector
from .detectors.distribution_detector import DistributionDetector
from .detectors.freshness_detector import FreshnessDetector

try:
    from .detectors.prophet_detector import ProphetDetector
except Exception:  # Optional dependency (prophet) may not be installed in runtime image.
    ProphetDetector = None

logger = logging.getLogger(__name__)

class AnomalyScorer:
    """
    Monte Carlo Hybrid Anomaly Detection Engine.
    Combines:
    1. Statistical Baselines (Layer 1)
    2. Time-Series Forecasting / Prophet (Layer 2)
    3. Distribution & Multi-metric correlation (Layer 3)
    """
    
    def __init__(self):
        self.detectors = {
            "statistical": StatisticalDetector(sensitivity=3.0),
            "distribution": DistributionDetector(),
            "freshness": FreshnessDetector()
        }
        if ProphetDetector is not None:
            self.detectors["prophet"] = ProphetDetector()  # Layer 2

    def score(self, df: Any, metric_type: str) -> Dict[str, Any]:
        """
        Runs all applicable detectors and aggregates their scores.
        """
        scores = {}
        details = {}
        
        # 1. Run all detectors for full observability
        for name, detector in self.detectors.items():
            try:
                result = detector.detect(df)
                scores[name] = result.get("score", 0.0)
                details[name] = result.get("details", {})
            except Exception as e:
                logger.error(f"Detector {name} failed: {str(e)}")
                scores[name] = 0.0

        # Layer 3 — Hybrid Decision Engine (Modern Strategy)
        stat_score = scores.get("statistical", 0.0)
        prophet_score = scores.get("prophet", 0.0)
        dist_score = scores.get("distribution", 0.0)
        fresh_score = scores.get("freshness", 0.0)
        
        is_stat_anomaly = stat_score >= 0.5
        is_prophet_anomaly = prophet_score >= 0.5
        is_fresh_anomaly = fresh_score >= 0.5
        
        # Decision Logic: if Prophet is available (history >= 7), it is primary
        has_prophet = "prophet" in self.detectors and (
            prophet_score > 0 or details.get("prophet", {}).get("reason") != "insufficient_history"
        )
        
        final_score = 0.0
        classification = "OK"
        
        # If it's a critical freshness violation, prioritize that
        if is_fresh_anomaly and metric_type == "freshness":
            final_score = max(fresh_score, stat_score)
            classification = "ALERT" if final_score >= 0.8 else "WARN"
        elif has_prophet:
            if is_stat_anomaly and is_prophet_anomaly:
                # High confidence
                final_score = max(stat_score, prophet_score, 0.9)
                classification = "ALERT"
            elif is_prophet_anomaly:
                # Medium confidence (Prophet knows seasonality/trend)
                final_score = prophet_score
                classification = "WARN" if prophet_score < 0.8 else "ALERT"
            elif is_stat_anomaly:
                # Medium confidence (Statistical detected spike but Prophet expected it?)
                # This could be seasonality Prophet learned. Trust Prophet over pure Statistical for "OK"
                final_score = stat_score * 0.5 # Subdue statistical if Prophet says it's within bounds
                classification = "WARN" if final_score >= 0.5 else "OK"
            else:
                final_score = max(stat_score * 0.3, prophet_score)
                classification = "OK"
        else:
            # Fallback to pure statistical if < 30 points
            final_score = stat_score
            classification = "ALERT" if final_score >= 0.8 else "WARN" if final_score >= 0.5 else "OK"

        return self._finalize_result(scores, details, final_score, classification)

    def _finalize_result(self, scores: Dict, details: Dict, final_score: float, classification: str, metric_type: str = "numeric") -> Dict[str, Any]:
        return {
            "final_anomaly_score": final_score,
            "classification": classification,
            "model_scores": scores,
            "model_details": details,
            "engine_version": "hybrid-prophet-v2",
            "metric_type": metric_type
        }
