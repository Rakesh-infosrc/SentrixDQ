"""
Grouped & Time-Trend Row Anomaly Detection Service (DQX AnomalyEngine-inspired).

Clean-room NumPy/Pandas implementation supporting:
- Auto-discovery of numeric behavioral metrics (excluding ID columns)
- `baseline_by`: robust per-group median/MAD deviation so multi-asset IoT data
  compares each row against its own asset/sensor baseline
- `baseline_over_time`: linear time-trend residual feature
- Per-row anomaly score (0..100) + per-feature attribution percentages (SHAP-style)
"""
from __future__ import annotations

import datetime
import logging
import math
from typing import Any

import numpy as np
import pandas as pd

from app.domain.models import DatasourceType, ExecutionEngine, TableConfig

logger = logging.getLogger(__name__)


def score_dataframe_anomalies(
    df: pd.DataFrame,
    *,
    columns: list[str] | None = None,
    exclude_columns: list[str] | None = None,
    baseline_by: list[str] | None = None,
    baseline_over_time: str | None = None,
    threshold_pct: float = 95.0,
    max_anomalies: int = 50,
) -> dict[str, Any]:
    """
    Score each row in `df` for multivariate robust Z-score anomalies with optional
    group conditioning (`baseline_by`) and temporal trend residuals (`baseline_over_time`).
    """
    if df.empty:
        return {
            "total_rows_scored": 0,
            "anomalies_found": 0,
            "anomaly_rate_pct": 0.0,
            "features_used": [],
            "baseline_by": baseline_by or [],
            "baseline_over_time": baseline_over_time,
            "threshold_score": threshold_pct,
            "anomalous_rows": [],
            "feature_importance": [],
        }

    excl = {c.lower() for c in (exclude_columns or [])}
    grp_cols = [c for c in (baseline_by or []) if c in df.columns]
    for g in grp_cols:
        excl.add(g.lower())
    if baseline_over_time:
        excl.add(baseline_over_time.lower())

    if columns:
        feat_cols = [c for c in columns if c in df.columns and c.lower() not in excl]
    else:
        feat_cols = []
        for c in df.columns:
            cl = c.lower()
            if cl in excl or cl == "id" or cl.endswith("_id"):
                continue
            coerced = pd.to_numeric(df[c], errors="coerce")
            if coerced.notna().sum() >= max(3, int(len(df) * 0.3)) and coerced.nunique(dropna=True) > 1:
                feat_cols.append(c)

    if not feat_cols:
        return {
            "total_rows_scored": int(len(df)),
            "anomalies_found": 0,
            "anomaly_rate_pct": 0.0,
            "features_used": [],
            "baseline_by": grp_cols,
            "baseline_over_time": baseline_over_time,
            "threshold_score": threshold_pct,
            "anomalous_rows": [],
            "feature_importance": [],
            "note": "No suitable non-ID numeric columns found for anomaly scoring.",
        }

    work = df.copy()
    z_matrix: dict[str, np.ndarray] = {}

    def _robust_z(arr: np.ndarray) -> np.ndarray:
        finite = arr[np.isfinite(arr)]
        if finite.size < 2:
            return np.zeros_like(arr, dtype=float)
        med = float(np.median(finite))
        mad = float(np.median(np.abs(finite - med))) * 1.4826
        scale = mad if mad > 1e-9 else float(np.std(finite))
        if scale <= 1e-9:
            return np.zeros_like(arr, dtype=float)
        out = np.abs(arr - med) / scale
        out[~np.isfinite(out)] = 0.0
        return out

    # Temporal trend axis if requested
    time_numeric: np.ndarray | None = None
    if baseline_over_time and baseline_over_time in work.columns:
        ts = pd.to_datetime(work[baseline_over_time], errors="coerce")
        if ts.notna().sum() >= 3:
            time_numeric = (ts.astype("int64") // 10**9).to_numpy(dtype=float)

    for col in feat_cols:
        vals = pd.to_numeric(work[col], errors="coerce").to_numpy(dtype=float)
        # Global / group-conditioned deviation
        if grp_cols:
            dev = np.zeros(len(work), dtype=float)
            group_keys = work[grp_cols].astype(str).agg("|".join, axis=1)
            for _, idx in group_keys.groupby(group_keys).groups.items():
                pos = np.array(list(idx), dtype=int)
                if len(pos) >= 3:
                    dev[pos] = _robust_z(vals[pos])
                else:
                    dev[pos] = _robust_z(vals)[pos]
            z_scores = dev
        else:
            z_scores = _robust_z(vals)

        # Temporal residual contribution if baseline_over_time provided (computed on group-relative deviations)
        if time_numeric is not None:
            group_centered = np.array(vals, dtype=float)
            if grp_cols:
                group_keys = work[grp_cols].astype(str).agg("|".join, axis=1)
                for _, idx in group_keys.groupby(group_keys).groups.items():
                    pos = np.array(list(idx), dtype=int)
                    fin = group_centered[pos][np.isfinite(group_centered[pos])]
                    if fin.size > 0:
                        group_centered[pos] = group_centered[pos] - float(np.median(fin))
            valid_mask = np.isfinite(group_centered) & np.isfinite(time_numeric)
            if valid_mask.sum() >= 5 and np.std(time_numeric[valid_mask]) > 0:
                t_mean = np.mean(time_numeric[valid_mask])
                t_std = np.std(time_numeric[valid_mask])
                t_norm = (time_numeric[valid_mask] - t_mean) / t_std
                slope, intercept = np.polyfit(t_norm, group_centered[valid_mask], 1)
                t_all = (time_numeric - t_mean) / t_std
                expected = slope * t_all + intercept
                resid_z = _robust_z(group_centered - expected)
                z_scores = np.maximum(z_scores, resid_z)

        z_matrix[col] = np.clip(z_scores, 0.0, 20.0)

    stacked = np.column_stack([z_matrix[c] for c in feat_cols])
    # RMS across features mapped to 0..100 confidence score (sigma=3 -> ~75, sigma=6+ -> ~98+)
    rms_sigma = np.sqrt(np.mean(stacked**2, axis=1))
    scores_0_100 = 100.0 * (1.0 - np.exp(-0.45 * rms_sigma))
    cutoff = float(np.percentile(scores_0_100, min(max(threshold_pct, 50.0), 99.9)))
    # Require minimum statistical deviation >= 2.0 sigma so flat data isn't falsely flagged
    is_anom = (scores_0_100 >= cutoff) & (rms_sigma >= 2.0)

    anom_indices = np.where(is_anom)[0]
    # Sort descending by severity
    anom_indices = anom_indices[np.argsort(-scores_0_100[anom_indices])][:max_anomalies]

    anomalous_rows: list[dict[str, Any]] = []
    feat_totals = {c: 0.0 for c in feat_cols}
    for idx in anom_indices:
        row_z = {c: float(z_matrix[c][idx]) for c in feat_cols}
        z_sum = sum(row_z.values()) or 1.0
        contributions = {c: round((v / z_sum) * 100.0, 1) for c, v in sorted(row_z.items(), key=lambda x: -x[1]) if v > 0}
        for c, v in row_z.items():
            feat_totals[c] += v

        raw_row = work.iloc[int(idx)].to_dict()
        clean_row = {
            str(k): (
                v.isoformat()
                if hasattr(v, "isoformat")
                else (None if (isinstance(v, float) and math.isnan(v)) else v)
            )
            for k, v in raw_row.items()
        }
        top_feat = next(iter(contributions), feat_cols[0])
        anomalous_rows.append(
            {
                "row_index": int(idx),
                "anomaly_score": round(float(scores_0_100[idx]), 2),
                "sigma_distance": round(float(rms_sigma[idx]), 2),
                "primary_driver": top_feat,
                "feature_contributions_pct": contributions,
                "values": clean_row,
            }
        )

    tot_imp = sum(feat_totals.values()) or 1.0
    feat_imp = [
        {"feature": c, "importance_pct": round((v / tot_imp) * 100.0, 1)}
        for c, v in sorted(feat_totals.items(), key=lambda x: -x[1])
    ]

    anom_cnt = int(is_anom.sum())
    return {
        "total_rows_scored": int(len(df)),
        "anomalies_found": anom_cnt,
        "anomaly_rate_pct": round((anom_cnt / max(len(df), 1)) * 100.0, 2),
        "features_used": feat_cols,
        "baseline_by": grp_cols,
        "baseline_over_time": baseline_over_time,
        "threshold_score": round(cutoff, 2),
        "anomalous_rows": anomalous_rows,
        "feature_importance": feat_imp,
    }


def detect_table_row_anomalies(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    columns: list[str] | None = None,
    exclude_columns: list[str] | None = None,
    baseline_by: list[str] | None = None,
    baseline_over_time: str | None = None,
    threshold_pct: float = 95.0,
    sample_limit: int = 5000,
) -> dict[str, Any]:
    """Fetch bounded sample from warehouse table and run grouped/time-aware anomaly detection."""
    from sqlalchemy import create_engine, text as sa_text
    from app.services.execution.engine_factory import create_execution_engine

    try:
        ds_enum = DatasourceType(datasource)
    except Exception:
        ds_enum = DatasourceType.databricks

    tcfg = TableConfig(
        table_name=table_name,
        datasource=ds_enum,
        execution_engine=ExecutionEngine.sql,
        connection_id=connection_id,
        rules=[],
    )
    adapter = create_execution_engine(tcfg, connection_id=connection_id)
    batch = adapter.prepare_batch(tcfg, datetime.date.today(), "full")
    engine = getattr(batch, "shared_engine", None)
    if engine is None:
        engine = create_engine(
            batch.sqlalchemy_url,
            pool_pre_ping=True,
            connect_args=getattr(batch, "connect_args", None) or {},
        )

    with engine.connect() as conn:
        res = conn.execute(sa_text(f"SELECT * FROM ({batch.query}) AS _anom LIMIT {int(min(max(sample_limit, 50), 20000))}"))
        cols = list(res.keys())
        rows = res.fetchall()

    df = pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
    result = score_dataframe_anomalies(
        df,
        columns=columns,
        exclude_columns=exclude_columns,
        baseline_by=baseline_by,
        baseline_over_time=baseline_over_time,
        threshold_pct=threshold_pct,
    )
    return {"table_name": table_name, "datasource": datasource, **result}
