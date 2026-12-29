#!/usr/bin/env python3
"""
Configure SentrixDQ rules, ODCS contract checks, anomaly settings, and a fail_pipeline
circuit breaker on an isolated Lakebase sandbox branch for the Industrial Telemetry Demo.

Usage examples:
  # Preview generated configs locally without calling a server
  python scripts/demo_industrial_replica/setup_sentrixdq_showcase.py --dry-run

  # Apply configs via SentrixDQ API into an isolated Lakebase branch (recommended)
  python scripts/demo_industrial_replica/setup_sentrixdq_showcase.py ^
      --api-url https://sentrixdq-7474654903538554.aws.databricksapps.com ^
      --token <bearer_or_session_cookie_token> ^
      --branch testing
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("setup_sentrixdq_showcase")

CONTRACT_PATH = Path(__file__).resolve().parent / "contracts" / "model_advisory_queue.odcs.yaml"


def build_showcase_table_specs(
    *,
    catalog: str = "industrial_telemetry",
    schema: str = "industrial_telemetry_poc",
) -> dict[str, list[dict[str, Any]]]:
    """Return validated RuleConfig-compatible rule definitions per replica table."""
    fq = lambda tbl: f"{catalog}.{schema}.{tbl}"

    odcs_text = CONTRACT_PATH.read_text(encoding="utf-8")
    from app.services.odcs_contract_service import parse_odcs_contract

    parsed_odcs = parse_odcs_contract(odcs_text, target_table=fq("model_advisory_queue"))
    odcs_rules: list[dict[str, Any]] = []
    for idx, r in enumerate(parsed_odcs["rules"], 1):
        params = dict(r.get("parameters") or r.get("kwargs") or {})
        rule_obj: dict[str, Any] = {
            "rule_id": r["rule_id"],
            "rule_name": r["rule_name"],
            "rule_source": "config",
            "expectation": r["expectation_type"],
            "kwargs": params,
            "severity": r.get("severity", "HIGH"),
            "metric_group": r.get("metric_group", "validity_pattern"),
            "lifecycle_status": "ACTIVE",
            "enabled": True,
        }
        if "columns" in r and r["columns"] is not None:
            rule_obj["columns"] = r["columns"]
        elif "column" in r and r["column"] is not None:
            rule_obj["column"] = r["column"]
        odcs_rules.append(rule_obj)

    specs: dict[str, list[dict[str, Any]]] = {
        fq("sensor_telemetry_readings"): [
            {
                "rule_id": "ind-fr1-sentinel-32767",
                "rule_name": "Reject Hardware Sentinel (32767) on Peak Vibration",
                "rule_source": "config",
                "expectation": "expect_scalar_sentinel_absent",
                "column": "vibration_peak_g",
                "kwargs": {"column": "vibration_peak_g", "sentinel_value": 32767},
                "severity": "CRITICAL",
                "metric_group": "validity_pattern",
            },
            {
                "rule_id": "ind-fr1-no-future-ts",
                "rule_name": "Reject Future Sensor Timestamps (>60m Skew)",
                "rule_source": "config",
                "expectation": "expect_column_values_not_in_future",
                "column": "collection_time",
                "kwargs": {"column": "collection_time", "tolerance_minutes": 60},
                "severity": "CRITICAL",
                "metric_group": "validity_pattern",
            },
            {
                "rule_id": "ind-fr1-poll-bounds",
                "rule_name": "Valid Poll Interval (1ms - 600,000ms)",
                "rule_source": "config",
                "expectation": "expect_column_values_to_be_between",
                "column": "poll_interval_ms",
                "kwargs": {"column": "poll_interval_ms", "min_value": 1, "max_value": 600000},
                "severity": "HIGH",
                "metric_group": "numeric_distribution",
            },
            {
                "rule_id": "ind-fr1-equipment-not-null",
                "rule_name": "Equipment Type Must Not Be Null",
                "rule_source": "config",
                "expectation": "expect_column_values_to_not_be_null",
                "column": "equipment_type",
                "kwargs": {"column": "equipment_type"},
                "severity": "HIGH",
                "metric_group": "completeness",
            },
            {
                "rule_id": "ind-fr4-freshness-30m",
                "rule_name": "Telemetry Freshness SLA (<= 30m)",
                "rule_source": "config",
                "expectation": "expect_data_freshness",
                "column": "collection_time",
                "kwargs": {"column": "collection_time", "max_age_minutes": 30},
                "severity": "HIGH",
                "metric_group": "validity_pattern",
            },
            {
                "rule_id": "ind-fr4-no-sensor-gaps",
                "rule_name": "No Collector Dropouts > 60m per Sensor Point",
                "rule_source": "config",
                "expectation": "expect_no_time_series_gaps",
                "column": "collection_time",
                "kwargs": {
                    "column": "collection_time",
                    "group_col": "sensor_point_id",
                    "max_gap_minutes": 60,
                },
                "severity": "HIGH",
                "metric_group": "completeness",
            },
        ],
        fq("waveform_capture_events"): [
            {
                "rule_id": "ind-fr1-waveform-nonempty",
                "rule_name": "Waveform Sample Array Must Be Non-Empty",
                "rule_source": "config",
                "expectation": "expect_array_elements_valid",
                "column": "raw_samples",
                "kwargs": {"column": "raw_samples", "min_length": 1},
                "severity": "CRITICAL",
                "metric_group": "completeness",
            }
        ],
        fq("asset_topology_dim"): [
            {
                "rule_id": "ind-fr2-scd2-no-overlaps",
                "rule_name": "No Overlapping SCD2 Windows per Sensor Point",
                "rule_source": "config",
                "expectation": "expect_scd2_no_overlaps",
                "column": "sensor_point_id",
                "kwargs": {
                    "key_columns": ["sensor_point_id"],
                    "start_col": "effective_from",
                    "end_col": "effective_to",
                },
                "severity": "CRITICAL",
                "metric_group": "uniqueness",
            },
            {
                "rule_id": "ind-fr2-account-fk",
                "rule_name": "Account ID Must Exist in Publish Policy Dimension",
                "rule_source": "config",
                "expectation": "expect_foreign_key_values_to_exist",
                "column": "account_id",
                "kwargs": {
                    "column": "account_id",
                    "reference_table": fq("account_publish_policy_dim"),
                    "reference_column": "account_id",
                },
                "severity": "CRITICAL",
                "metric_group": "validity_pattern",
            },
        ],
        fq("ml_feature_snapshots"): [
            {
                "rule_id": "ind-fr5-rolling-outliers",
                "rule_name": "Rolling Vibration Peak Spike Guard",
                "rule_source": "config",
                "expectation": "expect_no_rolling_aggr_outliers",
                "column": "vibration_peak_g",
                "kwargs": {"column": "vibration_peak_g", "group_col": "equipment_type"},
                "severity": "MEDIUM",
                "metric_group": "numeric_distribution",
            }
        ],
        fq("model_advisory_queue"): odcs_rules
        + [
            {
                "rule_id": "ind-fr3-signal-fk",
                "rule_name": "Leading Signal Must Exist in Display Mapping Table",
                "rule_source": "config",
                "expectation": "expect_foreign_key_values_to_exist",
                "column": "leading_signals",
                "kwargs": {
                    "column": "leading_signals",
                    "reference_table": fq("signal_display_map"),
                    "reference_column": "signal_key",
                },
                "severity": "HIGH",
                "metric_group": "validity_pattern",
            }
        ],
    }
    return specs


def build_showcase_action_policy(*, catalog: str, schema: str) -> dict[str, Any]:
    return {
        "name": "Industrial Advisory Pre-Dispatch Circuit Breaker",
        "action_type": "fail_pipeline",
        "enabled": True,
        "datasource": "databricks",
        "table_name": f"{catalog}.{schema}.sensor_telemetry_readings",
        "condition": "dq_score < 95 or error_rules > 0",
        "cooldown_minutes": 15,
        "on_status_change_only": True,
        "message_prefix": "[Industrial DQ Gate]",
    }


def apply_via_api(
    *,
    api_url: str,
    token: str | None,
    branch: str,
    catalog: str,
    schema: str,
    create_branch_if_missing: bool = False,
) -> None:
    import httpx

    base = api_url.rstrip("/")
    headers: dict[str, str] = {"X-Lakebase-Branch": branch}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    with httpx.Client(timeout=30.0, headers=headers) as client:
        if create_branch_if_missing and branch != "production":
            br_resp = client.get(f"{base}/api/lakebase/branches")
            br_resp.raise_for_status()
            existing = {b["branch_id"] for b in br_resp.json().get("branches", [])}
            if branch not in existing:
                cr = client.post(
                    f"{base}/api/lakebase/branches",
                    json={"branch_id": branch, "source_branch": "production", "ttl_seconds": 86400},
                )
                cr.raise_for_status()
                logger.info("Created sandbox Lakebase branch '%s' from production", branch)

        specs = build_showcase_table_specs(catalog=catalog, schema=schema)
        for tbl, rules in specs.items():
            for rule in rules:
                r = client.post(f"{base}/api/tables/databricks/{tbl}/rules", json=rule)
                if r.status_code not in (200, 201, 409):
                    logger.warning("Rule %s on %s returned %s: %s", rule["rule_id"], tbl, r.status_code, r.text)
            logger.info("Configured %d rule(s) on %s (branch=%s)", len(rules), tbl, branch)

        gate = build_showcase_action_policy(catalog=catalog, schema=schema)
        ar = client.post(f"{base}/api/actions", json=gate)
        if ar.status_code in (200, 201):
            logger.info("Created circuit-breaker gate '%s' on branch=%s", gate["name"], branch)
        else:
            logger.warning("Action create returned %s: %s", ar.status_code, ar.text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure SentrixDQ rules & Lakebase sandbox for Industrial Showcase")
    parser.add_argument("--catalog", default=os.getenv("DEMO_TARGET_CATALOG", "industrial_telemetry"))
    parser.add_argument("--schema", default=os.getenv("DEMO_TARGET_SCHEMA", "industrial_telemetry_poc"))
    parser.add_argument("--branch", default="testing", help="Target Lakebase sandbox branch (default: testing)")
    parser.add_argument("--create-branch", action="store_true", help="Fork target branch from production if missing")
    parser.add_argument("--api-url", default="", help="SentrixDQ base URL (omit for dry-run)")
    parser.add_argument("--token", default=os.getenv("SENTRIXDQ_API_TOKEN", ""), help="Bearer token if required")
    parser.add_argument("--dry-run", action="store_true", help="Print rules & policy summary without HTTP calls")
    args = parser.parse_args()

    specs = build_showcase_table_specs(catalog=args.catalog, schema=args.schema)
    gate = build_showcase_action_policy(catalog=args.catalog, schema=args.schema)

    if args.dry_run or not args.api_url:
        summary = {
            "target_schema": f"{args.catalog}.{args.schema}",
            "sandbox_branch": args.branch,
            "tables": {k: len(v) for k, v in specs.items()},
            "total_rules": sum(len(v) for v in specs.values()),
            "circuit_breaker": gate,
            "anomaly_preset": {
                "table": f"{args.catalog}.{args.schema}.ml_feature_snapshots",
                "baseline_by": ["equipment_type", "sensor_role"],
                "baseline_over_time": "collection_time",
                "columns": ["vibration_peak_g", "velocity_rms_mms", "bias_offset_g", "housing_temp_c"],
            },
        }
        print(json.dumps(summary, indent=2))
        return 0

    apply_via_api(
        api_url=args.api_url,
        token=args.token or None,
        branch=args.branch,
        catalog=args.catalog,
        schema=args.schema,
        create_branch_if_missing=args.create_branch,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
