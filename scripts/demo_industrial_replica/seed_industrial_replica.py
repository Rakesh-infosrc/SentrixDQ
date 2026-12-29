#!/usr/bin/env python3
"""
Deterministic Synthetic Industrial Telemetry Replica for SentrixDQ.

Creates 7 generic industrial IoT & predictive maintenance Delta tables inside a target
Unity Catalog schema and supports toggling between:
  - healthy          : Clean baseline dataset (~99-100% DQ health)
  - inject-incidents : Reproduces all 6 industrial telemetry & advisory pipeline defects
  - reset            : Rebuilds clean healthy baseline from scratch

Zero proprietary company or customer names are used.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import random
import time
from dataclasses import dataclass
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("seed_industrial_replica")

DEFAULT_CATALOG = os.getenv("DEMO_TARGET_CATALOG", "industrial_telemetry")
DEFAULT_SCHEMA = os.getenv("DEMO_TARGET_SCHEMA", "industrial_telemetry_poc")
DEFAULT_WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID", "228906ca4562d7b7")
DEFAULT_PROFILE = os.getenv("DATABRICKS_CONFIG_PROFILE", "Personal")


@dataclass(frozen=True)
class SeedSummary:
    catalog: str
    schema: str
    mode: str
    table_counts: dict[str, int]
    injected_defects: dict[str, int]


def _ts_str(ts: dt.datetime) -> str:
    return ts.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _sql_str(val: str | None) -> str:
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"


def _sql_ts(ts: dt.datetime | None) -> str:
    if ts is None:
        return "CAST(NULL AS TIMESTAMP)"
    return f"TIMESTAMP '{_ts_str(ts)}'"


def _sql_num(val: float | int | None) -> str:
    if val is None:
        return "NULL"
    return str(val)


def _sql_bool(val: bool) -> str:
    return "TRUE" if val else "FALSE"


def _sql_double_array(vals: list[float]) -> str:
    if not vals:
        return "CAST(ARRAY() AS ARRAY<DOUBLE>)"
    items = ", ".join(f"CAST({v:.4f} AS DOUBLE)" for v in vals)
    return f"ARRAY({items})"


def build_synthetic_dataset(
    *,
    mode: str = "healthy",
    seed: int = 42,
    now: dt.datetime | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    """Build deterministic in-memory rows for all 7 tables and return (tables, injected_defects)."""
    if mode not in {"healthy", "inject-incidents", "reset"}:
        raise ValueError(f"Unsupported mode: {mode!r}")

    inject = mode == "inject-incidents"
    rng = random.Random(seed)
    ref_now = (now or dt.datetime.now(dt.timezone.utc)).replace(second=0, microsecond=0)
    base_eff = ref_now - dt.timedelta(days=90)

    # 1. account_publish_policy_dim (SCD2 tenant policy)
    accounts = [
        ("ACCT-101", "enterprise", True),
        ("ACCT-102", "enterprise", True),
        ("ACCT-103", "standard", False),
        ("ACCT-104", "standard", True),
        ("ACCT-105", "pilot", False),
    ]
    account_rows: list[dict[str, Any]] = [
        {
            "account_id": acct_id,
            "account_tier": tier,
            "auto_publish_enabled": pub,
            "effective_from": base_eff,
            "effective_to": None,
        }
        for acct_id, tier, pub in accounts
    ]

    # 2. asset_topology_dim (SCD2 equipment & sensor point hierarchy)
    equipment_profiles = [
        ("centrifugal_pump", 3.80, 4.20, 0.03, 52.0),
        ("cooling_fan", 1.45, 2.10, 0.02, 41.0),
        ("rotary_compressor", 0.58, 0.90, 0.02, 64.0),
        ("drive_motor", 1.85, 2.40, 0.02, 57.0),
    ]
    points_meta: list[dict[str, Any]] = []
    topology_rows: list[dict[str, Any]] = []

    # Create 24 primary sensor points (SP-0001 .. SP-0024) + SP-0042 + SP-0088
    point_ids = [f"SP-{i:04d}" for i in range(1, 25)] + ["SP-0042", "SP-0088"]
    for idx, sp_id in enumerate(point_ids):
        if sp_id == "SP-0088":
            eq_type, pk_mean, rms_mean, bias_mean, temp_mean = equipment_profiles[2]  # rotary_compressor
        else:
            eq_type, pk_mean, rms_mean, bias_mean, temp_mean = equipment_profiles[idx % len(equipment_profiles)]
        asset_idx = (idx // 2) + 1
        asset_id = f"AST-{asset_idx:03d}"
        acct_id = accounts[idx % len(accounts)][0]
        zone = f"Zone-{(idx % 3) + 1}"
        points_meta.append(
            {
                "sensor_point_id": sp_id,
                "asset_id": asset_id,
                "asset_name": f"{eq_type.replace('_', ' ').title()} {asset_idx:03d}",
                "equipment_type": eq_type,
                "plant_zone": zone,
                "account_id": acct_id,
                "pk_mean": pk_mean,
                "rms_mean": rms_mean,
                "bias_mean": bias_mean,
                "temp_mean": temp_mean,
            }
        )
        topology_rows.append(
            {
                "topology_sk": f"TOPO-{sp_id}-V1",
                "sensor_point_id": sp_id,
                "asset_id": asset_id,
                "asset_name": f"{eq_type.replace('_', ' ').title()} {asset_idx:03d}",
                "equipment_type": eq_type,
                "plant_zone": zone,
                "account_id": acct_id,
                "effective_from": base_eff,
                "effective_to": None,
                "is_current": True,
            }
        )

    defects = {
        "sentinel_32767_rows": 0,
        "future_timestamp_rows": 0,
        "bad_poll_interval_rows": 0,
        "null_equipment_type_rows": 0,
        "empty_waveform_array_rows": 0,
        "scd2_overlap_rows": 0,
        "orphan_account_rows": 0,
        "gap_sensor_points": 0,
        "compressor_anomaly_rows": 0,
        "dropped_signal_map_rows": 0,
        "drifted_advisory_rows": 0,
    }

    if inject:
        # FR-2: Overlapping open SCD2 window for SP-0042 + orphaned account keys
        sp42 = next(p for p in points_meta if p["sensor_point_id"] == "SP-0042")
        topology_rows.append(
            {
                "topology_sk": "TOPO-SP-0042-V2-OVERLAP",
                "sensor_point_id": "SP-0042",
                "asset_id": sp42["asset_id"],
                "asset_name": sp42["asset_name"],
                "equipment_type": sp42["equipment_type"],
                "plant_zone": "Zone-Reassigned",
                "account_id": sp42["account_id"],
                "effective_from": base_eff + dt.timedelta(days=30),
                "effective_to": None,
                "is_current": True,
            }
        )
        defects["scd2_overlap_rows"] = 1

        for k in range(3):
            sp_ref = points_meta[k]
            topology_rows.append(
                {
                    "topology_sk": f"TOPO-ORPHAN-{k+1}",
                    "sensor_point_id": sp_ref["sensor_point_id"],
                    "asset_id": sp_ref["asset_id"],
                    "asset_name": sp_ref["asset_name"],
                    "equipment_type": sp_ref["equipment_type"],
                    "plant_zone": sp_ref["plant_zone"],
                    "account_id": "ACCT-999",
                    "effective_from": base_eff - dt.timedelta(days=10),
                    "effective_to": base_eff - dt.timedelta(days=1),
                    "is_current": False,
                }
            )
        defects["orphan_account_rows"] = 3

    # 3. sensor_telemetry_readings (last 10 hours @ 15-minute intervals = 40 steps)
    gap_points = {"SP-0010", "SP-0011", "SP-0012", "SP-0013"} if inject else set()
    if gap_points:
        defects["gap_sensor_points"] = len(gap_points)

    telemetry_rows: list[dict[str, Any]] = []
    roles = ("VibrationX", "HousingTemp")
    rid = 1
    for step in range(40):
        # Step 39 is ~5 min ago so healthy run passes 30m freshness SLA
        ts = ref_now - dt.timedelta(minutes=(39 - step) * 15 + 5)
        is_recent_gap_window = step >= 22  # ~4.5h dropout window
        for p in points_meta:
            if p["sensor_point_id"] in gap_points and is_recent_gap_window:
                continue
            for role in roles:
                telemetry_rows.append(
                    {
                        "reading_id": f"RD-{rid:06d}",
                        "sensor_point_id": p["sensor_point_id"],
                        "equipment_type": p["equipment_type"],
                        "sensor_role": role,
                        "collection_time": ts,
                        "poll_interval_ms": 60000,
                        "vibration_peak_g": round(max(0.1, p["pk_mean"] + rng.uniform(-0.22, 0.22)), 3),
                        "velocity_rms_mms": round(max(0.1, p["rms_mean"] + rng.uniform(-0.20, 0.20)), 3),
                        "bias_offset_g": round(p["bias_mean"] + rng.uniform(-0.005, 0.005), 4),
                        "housing_temp_c": round(p["temp_mean"] + rng.uniform(-1.5, 1.5), 2),
                        "batch_id": "clean-baseline-v1",
                    }
                )
                rid += 1

    if inject:
        # FR-1 Dirty Telemetry: 35 sentinel=32767, 15 future ts, 20 bad poll_interval_ms, 15 NULL equipment_type
        bad_ts = ref_now - dt.timedelta(minutes=5)
        for i in range(35):
            p = points_meta[i % len(points_meta)]
            telemetry_rows.append(
                {
                    "reading_id": f"RD-BAD-SENT-{i+1:03d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "equipment_type": p["equipment_type"],
                    "sensor_role": "VibrationX",
                    "collection_time": bad_ts,
                    "poll_interval_ms": 60000,
                    "vibration_peak_g": 32767.0,
                    "velocity_rms_mms": round(p["rms_mean"], 3),
                    "bias_offset_g": round(p["bias_mean"], 4),
                    "housing_temp_c": round(p["temp_mean"], 2),
                    "batch_id": "chaos-batch-01",
                }
            )
        defects["sentinel_32767_rows"] = 35

        for i in range(15):
            p = points_meta[i % len(points_meta)]
            telemetry_rows.append(
                {
                    "reading_id": f"RD-BAD-FUT-{i+1:03d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "equipment_type": p["equipment_type"],
                    "sensor_role": "VibrationX",
                    "collection_time": ref_now + dt.timedelta(hours=48),
                    "poll_interval_ms": 60000,
                    "vibration_peak_g": round(p["pk_mean"], 3),
                    "velocity_rms_mms": round(p["rms_mean"], 3),
                    "bias_offset_g": round(p["bias_mean"], 4),
                    "housing_temp_c": round(p["temp_mean"], 2),
                    "batch_id": "chaos-batch-01",
                }
            )
        defects["future_timestamp_rows"] = 15

        for i in range(20):
            p = points_meta[i % len(points_meta)]
            telemetry_rows.append(
                {
                    "reading_id": f"RD-BAD-INT-{i+1:03d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "equipment_type": p["equipment_type"],
                    "sensor_role": "HousingTemp",
                    "collection_time": bad_ts,
                    "poll_interval_ms": -5 if i % 2 == 0 else 950000,
                    "vibration_peak_g": round(p["pk_mean"], 3),
                    "velocity_rms_mms": round(p["rms_mean"], 3),
                    "bias_offset_g": round(p["bias_mean"], 4),
                    "housing_temp_c": round(p["temp_mean"], 2),
                    "batch_id": "chaos-batch-01",
                }
            )
        defects["bad_poll_interval_rows"] = 20

        for i in range(15):
            p = points_meta[i % len(points_meta)]
            telemetry_rows.append(
                {
                    "reading_id": f"RD-BAD-NULL-{i+1:03d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "equipment_type": None,
                    "sensor_role": "VibrationX",
                    "collection_time": bad_ts,
                    "poll_interval_ms": 60000,
                    "vibration_peak_g": round(p["pk_mean"], 3),
                    "velocity_rms_mms": round(p["rms_mean"], 3),
                    "bias_offset_g": round(p["bias_mean"], 4),
                    "housing_temp_c": round(p["temp_mean"], 2),
                    "batch_id": "chaos-batch-01",
                }
            )
        defects["null_equipment_type_rows"] = 15

    # 4. waveform_capture_events
    waveform_rows: list[dict[str, Any]] = []
    wid = 1
    for step in range(6):
        ts = ref_now - dt.timedelta(hours=5 - step, minutes=10)
        for p in points_meta[:18]:
            samples = [round(math_sin_val, 4) for math_sin_val in (rng.uniform(-0.8, 0.8) for _ in range(8))]
            waveform_rows.append(
                {
                    "waveform_id": f"WF-{wid:05d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "collection_time": ts,
                    "sampling_hz": 8192,
                    "sample_count": len(samples),
                    "raw_samples": samples,
                    "batch_id": "clean-baseline-v1",
                }
            )
            wid += 1

    if inject:
        for i in range(12):
            p = points_meta[i % len(points_meta)]
            waveform_rows.append(
                {
                    "waveform_id": f"WF-BAD-{i+1:04d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "collection_time": ref_now - dt.timedelta(minutes=5),
                    "sampling_hz": 8192,
                    "sample_count": 0,
                    "raw_samples": [],
                    "batch_id": "chaos-batch-01",
                }
            )
        defects["empty_waveform_array_rows"] = 12

    # 5. ml_feature_snapshots (FR-5: heterogeneous baselines + stealth compressor shift)
    feature_rows: list[dict[str, Any]] = []
    fid = 1
    for step in range(20):
        ts = ref_now - dt.timedelta(hours=19 - step, minutes=5)
        for p in points_meta:
            is_target_anom = inject and p["sensor_point_id"] == "SP-0088" and step >= 17
            if is_target_anom:
                pk_val, rms_val, bias_val = 1.85, 2.85, 0.6500
                defects["compressor_anomaly_rows"] += 1
            else:
                pk_val = round(max(0.1, p["pk_mean"] + rng.uniform(-0.15, 0.15)), 3)
                rms_val = round(max(0.1, p["rms_mean"] + rng.uniform(-0.12, 0.12)), 3)
                bias_val = round(p["bias_mean"] + rng.uniform(-0.004, 0.004), 4)
            feature_rows.append(
                {
                    "snapshot_id": f"FEAT-{fid:05d}",
                    "sensor_point_id": p["sensor_point_id"],
                    "asset_id": p["asset_id"],
                    "equipment_type": p["equipment_type"],
                    "sensor_role": "VibrationX",
                    "collection_time": ts,
                    "vibration_peak_g": pk_val,
                    "velocity_rms_mms": rms_val,
                    "bias_offset_g": bias_val,
                    "housing_temp_c": round(p["temp_mean"] + rng.uniform(-1.0, 1.0), 2),
                    "rolling_7d_p95": round(p["pk_mean"] * 1.15, 3),
                }
            )
            fid += 1

    # 6. signal_display_map (lookup map)
    all_signals = [
        ("vibration_peak_g", "Peak Acceleration", "g"),
        ("velocity_rms_mms", "RMS Velocity", "mm/s"),
        ("bias_offset_g", "Sensor Bias Offset", "g"),
        ("housing_temp_c", "Housing Temperature", "C"),
        ("high_freq_energy", "High-Frequency Band", "g-rms"),
        ("crest_factor", "Crest Factor", "ratio"),
    ]
    if inject:
        kept_signals = [s for s in all_signals if s[0] not in {"velocity_rms_mms", "bias_offset_g"}]
        defects["dropped_signal_map_rows"] = 2
    else:
        kept_signals = all_signals

    signal_rows = [
        {
            "signal_key": key,
            "display_label": label,
            "chart_unit": unit,
            "updated_at": ref_now - dt.timedelta(days=1),
        }
        for key, label, unit in kept_signals
    ]

    # 7. model_advisory_queue (FR-3 Schema drift + SLA check)
    severities = ("low", "moderate", "severe")
    faults = ("bearing_wear", "imbalance", "misalignment", "lubrication", "overheating")
    advisory_rows: list[dict[str, Any]] = []
    for i in range(40):
        p = points_meta[i % len(points_meta)]
        if inject:
            # Simulates drifted column/value contract & stale SLA (>4 hours old)
            advisory_rows.append(
                {
                    "advisory_id": f"ADV-{i+1:04d}",
                    "advisory_scope": "asset" if i % 2 == 0 else "sensor_point",
                    "asset_id": p["asset_id"],
                    "sensor_point_id": p["sensor_point_id"],
                    "health_status": "unhealthy" if i % 4 == 0 else "degraded",
                    "sev_level": "urgent_v2" if i < 8 else severities[i % 3],  # Drifted column name!
                    "fault_category": faults[i % len(faults)],
                    "model_version": None if i < 8 else "pfd-ensemble-2.1.0",
                    "leading_signals": "velocity_rms_mms",
                    "assessed_at_utc": ref_now - dt.timedelta(hours=5),
                }
            )
            defects["drifted_advisory_rows"] += 1
        else:
            advisory_rows.append(
                {
                    "advisory_id": f"ADV-{i+1:04d}",
                    "advisory_scope": "asset" if i % 2 == 0 else "sensor_point",
                    "asset_id": p["asset_id"],
                    "sensor_point_id": p["sensor_point_id"],
                    "health_status": "unhealthy" if i % 5 == 0 else "healthy",
                    "severity_tier": severities[i % 3],
                    "fault_category": faults[i % len(faults)],
                    "model_version": "pfd-ensemble-2.1.0",
                    "leading_signals": "vibration_peak_g",
                    "assessed_at_utc": ref_now - dt.timedelta(minutes=10),
                }
            )

    tables = {
        "account_publish_policy_dim": account_rows,
        "asset_topology_dim": topology_rows,
        "sensor_telemetry_readings": telemetry_rows,
        "waveform_capture_events": waveform_rows,
        "ml_feature_snapshots": feature_rows,
        "signal_display_map": signal_rows,
        "model_advisory_queue": advisory_rows,
    }
    return tables, defects


def _table_ddls(fq_prefix: str, *, drifted_advisory: bool = False) -> list[str]:
    advisory_sev_col = "sev_level STRING" if drifted_advisory else "severity_tier STRING"
    return [
        f"""CREATE OR REPLACE TABLE {fq_prefix}.account_publish_policy_dim (
            account_id STRING,
            account_tier STRING,
            auto_publish_enabled BOOLEAN,
            effective_from TIMESTAMP,
            effective_to TIMESTAMP
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.asset_topology_dim (
            topology_sk STRING,
            sensor_point_id STRING,
            asset_id STRING,
            asset_name STRING,
            equipment_type STRING,
            plant_zone STRING,
            account_id STRING,
            effective_from TIMESTAMP,
            effective_to TIMESTAMP,
            is_current BOOLEAN
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.sensor_telemetry_readings (
            reading_id STRING,
            sensor_point_id STRING,
            equipment_type STRING,
            sensor_role STRING,
            collection_time TIMESTAMP,
            poll_interval_ms BIGINT,
            vibration_peak_g DOUBLE,
            velocity_rms_mms DOUBLE,
            bias_offset_g DOUBLE,
            housing_temp_c DOUBLE,
            batch_id STRING
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.waveform_capture_events (
            waveform_id STRING,
            sensor_point_id STRING,
            collection_time TIMESTAMP,
            sampling_hz INT,
            sample_count INT,
            raw_samples ARRAY<DOUBLE>,
            batch_id STRING
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.ml_feature_snapshots (
            snapshot_id STRING,
            sensor_point_id STRING,
            asset_id STRING,
            equipment_type STRING,
            sensor_role STRING,
            collection_time TIMESTAMP,
            vibration_peak_g DOUBLE,
            velocity_rms_mms DOUBLE,
            bias_offset_g DOUBLE,
            housing_temp_c DOUBLE,
            rolling_7d_p95 DOUBLE
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.signal_display_map (
            signal_key STRING,
            display_label STRING,
            chart_unit STRING,
            updated_at TIMESTAMP
        ) USING DELTA""",
        f"""CREATE OR REPLACE TABLE {fq_prefix}.model_advisory_queue (
            advisory_id STRING,
            advisory_scope STRING,
            asset_id STRING,
            sensor_point_id STRING,
            health_status STRING,
            {advisory_sev_col},
            fault_category STRING,
            model_version STRING,
            leading_signals STRING,
            assessed_at_utc TIMESTAMP
        ) USING DELTA""",
    ]


def _format_row_sql(table_name: str, row: dict[str, Any]) -> str:
    if table_name == "account_publish_policy_dim":
        return f"({_sql_str(row['account_id'])}, {_sql_str(row['account_tier'])}, {_sql_bool(row['auto_publish_enabled'])}, {_sql_ts(row['effective_from'])}, {_sql_ts(row['effective_to'])})"
    if table_name == "asset_topology_dim":
        return (
            f"({_sql_str(row['topology_sk'])}, {_sql_str(row['sensor_point_id'])}, {_sql_str(row['asset_id'])}, "
            f"{_sql_str(row['asset_name'])}, {_sql_str(row['equipment_type'])}, {_sql_str(row['plant_zone'])}, "
            f"{_sql_str(row['account_id'])}, {_sql_ts(row['effective_from'])}, {_sql_ts(row['effective_to'])}, {_sql_bool(row['is_current'])})"
        )
    if table_name == "sensor_telemetry_readings":
        return (
            f"({_sql_str(row['reading_id'])}, {_sql_str(row['sensor_point_id'])}, {_sql_str(row['equipment_type'])}, "
            f"{_sql_str(row['sensor_role'])}, {_sql_ts(row['collection_time'])}, {_sql_num(row['poll_interval_ms'])}, "
            f"{_sql_num(row['vibration_peak_g'])}, {_sql_num(row['velocity_rms_mms'])}, {_sql_num(row['bias_offset_g'])}, "
            f"{_sql_num(row['housing_temp_c'])}, {_sql_str(row['batch_id'])})"
        )
    if table_name == "waveform_capture_events":
        return (
            f"({_sql_str(row['waveform_id'])}, {_sql_str(row['sensor_point_id'])}, {_sql_ts(row['collection_time'])}, "
            f"{_sql_num(row['sampling_hz'])}, {_sql_num(row['sample_count'])}, {_sql_double_array(row['raw_samples'])}, "
            f"{_sql_str(row['batch_id'])})"
        )
    if table_name == "ml_feature_snapshots":
        return (
            f"({_sql_str(row['snapshot_id'])}, {_sql_str(row['sensor_point_id'])}, {_sql_str(row['asset_id'])}, "
            f"{_sql_str(row['equipment_type'])}, {_sql_str(row['sensor_role'])}, {_sql_ts(row['collection_time'])}, "
            f"{_sql_num(row['vibration_peak_g'])}, {_sql_num(row['velocity_rms_mms'])}, {_sql_num(row['bias_offset_g'])}, "
            f"{_sql_num(row['housing_temp_c'])}, {_sql_num(row['rolling_7d_p95'])})"
        )
    if table_name == "signal_display_map":
        return f"({_sql_str(row['signal_key'])}, {_sql_str(row['display_label'])}, {_sql_str(row['chart_unit'])}, {_sql_ts(row['updated_at'])})"
    if table_name == "model_advisory_queue":
        sev = row.get("sev_level") if "sev_level" in row else row.get("severity_tier")
        return (
            f"({_sql_str(row['advisory_id'])}, {_sql_str(row['advisory_scope'])}, {_sql_str(row['asset_id'])}, "
            f"{_sql_str(row['sensor_point_id'])}, {_sql_str(row['health_status'])}, {_sql_str(sev)}, "
            f"{_sql_str(row['fault_category'])}, {_sql_str(row['model_version'])}, {_sql_str(row['leading_signals'])}, "
            f"{_sql_ts(row['assessed_at_utc'])})"
        )
    raise ValueError(f"Unknown table: {table_name}")


def _exec_sql(w: Any, warehouse_id: str, sql: str, *, profile: str = DEFAULT_PROFILE) -> None:
    if w is not None:
        from databricks.sdk.service.sql import StatementState

        resp = w.statement_execution.execute_statement(
            warehouse_id=warehouse_id,
            statement=sql,
            wait_timeout="50s",
        )
        sid = resp.statement_id
        status = resp.status
        while status and status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(1.0)
            resp = w.statement_execution.get_statement(statement_id=sid)
            status = resp.status
        if not status or status.state != StatementState.SUCCEEDED:
            err = getattr(status, "error", None)
            msg = getattr(err, "message", str(status))
            raise RuntimeError(f"SQL execution failed ({status.state if status else 'UNKNOWN'}): {msg}")
        return

    import json
    import subprocess
    import tempfile

    payload = json.dumps({"warehouse_id": warehouse_id, "statement": sql, "wait_timeout": "50s"})
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as tf:
        tf.write(payload)
        tmp_path = tf.name
    try:
        proc = subprocess.run(
            ["databricks", "api", "post", "/api/2.0/sql/statements", "--profile", profile, "--json", f"@{tmp_path}"],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    if proc.returncode != 0:
        raise RuntimeError(f"databricks api post failed: {proc.stderr.strip() or proc.stdout.strip()}")
    data = json.loads(proc.stdout)
    sid = data.get("statement_id")
    state = (data.get("status") or {}).get("state")
    while state in ("PENDING", "RUNNING") and sid:
        time.sleep(1.0)
        poll = subprocess.run(
            ["databricks", "api", "get", f"/api/2.0/sql/statements/{sid}", "--profile", profile],
            capture_output=True,
            text=True,
            check=False,
        )
        if poll.returncode != 0:
            raise RuntimeError(f"databricks api get failed: {poll.stderr.strip() or poll.stdout.strip()}")
        data = json.loads(poll.stdout)
        state = (data.get("status") or {}).get("state")
    if state != "SUCCEEDED":
        err_msg = ((data.get("status") or {}).get("error") or {}).get("message") or str(data.get("status"))
        raise RuntimeError(f"SQL execution failed ({state}): {err_msg}")


def run_seed(
    *,
    catalog: str,
    schema: str,
    mode: str,
    warehouse_id: str,
    profile: str,
    batch_size: int = 250,
    dry_run: bool = False,
) -> SeedSummary:
    tables, defects = build_synthetic_dataset(mode=mode)
    counts = {name: len(rows) for name, rows in tables.items()}
    fq_prefix = f"`{catalog}`.`{schema}`"

    if dry_run:
        logger.info("[DRY-RUN] mode=%s target=%s.%s counts=%s defects=%s", mode, catalog, schema, counts, defects)
        return SeedSummary(catalog=catalog, schema=schema, mode=mode, table_counts=counts, injected_defects=defects)

    w = None
    try:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient(profile=profile)
    except ImportError:
        logger.info("Using Databricks CLI statement execution fallback (profile=%s)...", profile)

    logger.info("Ensuring schema %s.%s via warehouse %s (profile=%s)...", catalog, schema, warehouse_id, profile)
    _exec_sql(w, warehouse_id, f"CREATE SCHEMA IF NOT EXISTS {fq_prefix}", profile=profile)

    for ddl in _table_ddls(fq_prefix, drifted_advisory=(mode == "inject-incidents")):
        _exec_sql(w, warehouse_id, ddl, profile=profile)

    for table_name, rows in tables.items():
        if not rows:
            continue
        for start in range(0, len(rows), batch_size):
            chunk = rows[start : start + batch_size]
            values_sql = ",\n".join(_format_row_sql(table_name, r) for r in chunk)
            stmt = f"INSERT INTO {fq_prefix}.{table_name} VALUES\n{values_sql}"
            _exec_sql(w, warehouse_id, stmt, profile=profile)
        logger.info("Seeded %s.%s.%s (%d rows)", catalog, schema, table_name, len(rows))

    return SeedSummary(catalog=catalog, schema=schema, mode=mode, table_counts=counts, injected_defects=defects)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed sanitized Industrial Telemetry replica into Databricks")
    parser.add_argument("--catalog", default=DEFAULT_CATALOG, help="Target Unity Catalog name")
    parser.add_argument("--schema", default=DEFAULT_SCHEMA, help="Target schema name")
    parser.add_argument("--warehouse-id", default=DEFAULT_WAREHOUSE_ID, help="Databricks SQL Warehouse ID")
    parser.add_argument("--profile", default=DEFAULT_PROFILE, help="Databricks CLI auth profile")
    parser.add_argument(
        "--mode",
        choices=["healthy", "inject-incidents", "reset"],
        default="healthy",
        help="Dataset mode: healthy baseline, inject-incidents (all 6 defects), or reset to clean baseline",
    )
    parser.add_argument("--batch-size", type=int, default=250, help="Rows per INSERT VALUES batch")
    parser.add_argument("--dry-run", action="store_true", help="Build synthetic dataset and print summary without DB calls")
    args = parser.parse_args()

    summary = run_seed(
        catalog=args.catalog,
        schema=args.schema,
        mode=args.mode,
        warehouse_id=args.warehouse_id,
        profile=args.profile,
        batch_size=args.batch_size,
        dry_run=args.dry_run,
    )
    logger.info("Completed mode=%s counts=%s defects=%s", summary.mode, summary.table_counts, summary.injected_defects)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
