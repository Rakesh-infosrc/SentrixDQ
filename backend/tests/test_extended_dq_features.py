"""
Unit & behavioral tests for all extended DQX/IoT features in DQ-databricks-main.
Runnable with: python -m unittest tests/test_extended_dq_features.py
"""
from __future__ import annotations

import datetime
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from sqlalchemy import create_engine, text as sa_text

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.actions_engine import (
    DQActionConfig,
    evaluate_condition,
    evaluate_post_run_actions,
    PipelineGateFailedError,
    save_action,
    delete_action,
)
from app.services.execution.extended_sql_checks import (
    EXTENDED_NATIVE_SQL_EXPECTATIONS,
    execute_extended_native_sql,
)
from app.services.ge_rule_validator import GERuleValidator
from app.services.integrations.lakehouse_connectors import (
    normalize_athena_payload,
    normalize_clickhouse_payload,
    normalize_postgresql_payload,
    test_athena,
)
from app.services.integrations.registry import get_connector
from app.services.row_anomaly_service import score_dataframe_anomalies
from app.services.live_profiler_service import (
    profile_dataframe_columns,
    synthesize_rules_from_prompt,
)
from app.services.odcs_contract_service import parse_odcs_contract
from app.services.quarantine_service import generate_emr_pyspark_script
from app.services.rule_registry import get_expectation_schema, list_supported_expectations


class TestExtendedDqFeatures(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        old = now - datetime.timedelta(hours=5)
        future = now + datetime.timedelta(hours=3)
        t1 = (now - datetime.timedelta(hours=3)).isoformat(sep=" ")
        t2 = (now - datetime.timedelta(hours=2)).isoformat(sep=" ")
        t3 = (now - datetime.timedelta(hours=1)).isoformat(sep=" ")
        with self.engine.begin() as conn:
            conn.execute(
                sa_text(
                    "CREATE TABLE sensor_events ("
                    "id INTEGER, hardware_id TEXT, collection_time TEXT, "
                    "scalar_value REAL, payload_json TEXT)"
                )
            )
            conn.execute(
                sa_text(
                    "CREATE TABLE hardware_dim (hardware_id TEXT, scd_start_time TEXT, scd_end_time TEXT)"
                )
            )
            # Valid reference table
            conn.execute(
                sa_text(
                    "INSERT INTO hardware_dim VALUES "
                    "('hw-1', '2026-01-01 00:00:00', '2026-06-01 00:00:00'),"
                    "('hw-1', '2026-06-01 00:00:00', NULL),"
                    "('hw-2', '2026-01-01 00:00:00', '2026-05-01 00:00:00'),"
                    "('hw-2', '2026-04-01 00:00:00', NULL)"
                )
            )
            conn.execute(
                sa_text(
                    "INSERT INTO sensor_events VALUES "
                    f"(1, 'hw-1', '{now.isoformat(sep=' ')}', 42.5, '{{\"rms\": 0.4, \"unit\": \"g\"}}'),"
                    f"(2, 'hw-1', '{t2}', 32767, '{{\"rms\": 0.5}}'),"
                    f"(3, 'hw-99', '{future.isoformat(sep=' ')}', 18.0, 'not-json')"
                )
            )

    def test_01_registry_and_validator_include_all_extended_rules(self) -> None:
        cats = {c["category"]: [e["id"] for e in c["expectations"]] for c in list_supported_expectations()}
        self.assertIn("Time-Series & Freshness", cats)
        self.assertIn("Cross-Table & Referential", cats)
        self.assertIn("SCD Type 2 & IoT Signal", cats)
        for exp in EXTENDED_NATIVE_SQL_EXPECTATIONS:
            schema = get_expectation_schema(exp)
            self.assertTrue(schema["ok"], f"Schema missing for {exp}")

    def test_02_native_sql_checks_against_sqlite(self) -> None:
        # 1. Sentinel check catches 32767
        res_sent = execute_extended_native_sql(
            self.engine,
            "expect_scalar_sentinel_absent",
            "scalar_value",
            "SELECT * FROM sensor_events",
            {"sentinel_value": 32767},
        )
        self.assertFalse(res_sent["success"])
        self.assertEqual(res_sent["result"]["unexpected_count"], 1)

        # 2. Future timestamp check catches +3h > +1h tolerance
        res_fut = execute_extended_native_sql(
            self.engine,
            "expect_column_values_not_in_future",
            "collection_time",
            "SELECT * FROM sensor_events",
            {"tolerance_minutes": 60},
        )
        self.assertFalse(res_fut["success"])
        self.assertEqual(res_fut["result"]["unexpected_count"], 1)

        # 3. Foreign key check catches hw-99 orphan
        res_fk = execute_extended_native_sql(
            self.engine,
            "expect_foreign_key_values_to_exist",
            "hardware_id",
            "SELECT * FROM sensor_events",
            {"ref_table": "hardware_dim", "ref_column": "hardware_id"},
        )
        self.assertFalse(res_fk["success"])
        self.assertEqual(res_fk["result"]["unexpected_count"], 1)

        # 4. SCD Type 2 overlap check catches hw-2 overlap (2026-04-01 < 2026-05-01)
        res_scd = execute_extended_native_sql(
            self.engine,
            "expect_scd2_no_overlaps",
            None,
            "SELECT * FROM hardware_dim",
            {"key_columns": ["hardware_id"], "start_column": "scd_start_time", "end_column": "scd_end_time"},
        )
        self.assertFalse(res_scd["success"])
        self.assertGreaterEqual(res_scd["result"]["unexpected_count"], 1)

        # 5. JSON keys check catches missing 'unit' & invalid JSON
        res_json = execute_extended_native_sql(
            self.engine,
            "expect_json_to_have_keys",
            "payload_json",
            "SELECT * FROM sensor_events",
            {"required_keys": ["rms", "unit"]},
        )
        self.assertFalse(res_json["success"])
        self.assertEqual(res_json["result"]["unexpected_count"], 2)

        # 6. Schema match check
        res_schema = execute_extended_native_sql(
            self.engine,
            "expect_table_schema_to_match",
            None,
            "SELECT * FROM sensor_events",
            {"expected_columns": ["id", "hardware_id", "scalar_value"]},
        )
        self.assertTrue(res_schema["success"])

    def test_03_live_profiler_nlp_and_odcs(self) -> None:
        rules, _ = profile_dataframe_columns(
            row_count=1000,
            col_stats={
                "hardware_id": {"dtype": "string", "null_pct": 0.0, "non_null_count": 1000, "distinct_count": 50},
                "scd_start_time": {"dtype": "timestamp", "null_pct": 0.0, "non_null_count": 1000, "distinct_count": 900},
                "scd_end_time": {"dtype": "timestamp", "null_pct": 0.1, "non_null_count": 900, "distinct_count": 900},
                "waveform_data": {"dtype": "array<float>", "null_pct": 0.0, "non_null_count": 1000, "distinct_count": 1000},
                "scalar_value": {"dtype": "double", "is_numeric": True, "null_pct": 0.0, "non_null_count": 1000, "distinct_count": 400, "numeric_min": 1.0, "numeric_max": 95.0},
            },
            table_name="raw_data.scalar_facts",
        )
        exps = {r["expectation_type"] for r in rules}
        self.assertIn("expect_scd2_no_overlaps", exps)
        self.assertIn("expect_array_elements_valid", exps)
        self.assertIn("expect_scalar_sentinel_absent", exps)

        nlp_rules = synthesize_rules_from_prompt(
            prompt="Ensure hardware_id is never null. collection_time must be fresh within 30 minutes and have no gaps per hardware_id. scalar_value no 32767 sentinel.",
            columns=["hardware_id", "collection_time", "scalar_value"],
            table_name="raw_data.scalar_facts",
        )
        nlp_exps = {r["expectation_type"] for r in nlp_rules}
        self.assertIn("expect_column_values_to_not_be_null", nlp_exps)
        self.assertIn("expect_data_freshness", nlp_exps)
        self.assertIn("expect_no_time_series_gaps", nlp_exps)
        self.assertIn("expect_scalar_sentinel_absent", nlp_exps)

        odcs_yaml = """
version: "3.0.0"
name: Telemetry Indicator Contract
schema:
  - name: indicator_facts
    properties:
      - name: indicator_id
        primaryKey: true
      - name: value
        minimum: 0
        maximum: 500
slaProperties:
  - property: latency
    value: 15
    unit: min
    element: indicator_facts.root_observation_time
"""
        odcs_res = parse_odcs_contract(odcs_yaml)
        odcs_exps = {r["expectation_type"] for r in odcs_res["rules"]}
        self.assertIn("expect_column_values_to_be_unique", odcs_exps)
        self.assertIn("expect_data_freshness", odcs_exps)
        self.assertIn("expect_table_schema_to_match", odcs_exps)

    def test_04_grouped_anomaly_detection(self) -> None:
        rows = []
        base_dt = datetime.datetime(2026, 12, 1, 0, 0, 0)
        for i in range(40):
            rows.append({"hardware_id": "motor_a", "ts": base_dt + datetime.timedelta(hours=i), "temp": 50.0 + (i % 3)})
            rows.append({"hardware_id": "motor_b", "ts": base_dt + datetime.timedelta(hours=i), "temp": 120.0 + (i % 3)})
        # Inject subtle per-group spike on motor_a (85 looks lower than motor_b's 120, but is abnormal for motor_a!)
        rows[4]["temp"] = 85.0
        df = pd.DataFrame(rows)
        res = score_dataframe_anomalies(df, columns=["temp"], baseline_by=["hardware_id"], baseline_over_time="ts", threshold_pct=90.0)
        self.assertGreaterEqual(res["anomalies_found"], 1)
        self.assertEqual(res["anomalous_rows"][0]["values"]["hardware_id"], "motor_a")
        self.assertGreater(res["anomalous_rows"][0]["values"]["temp"], 80.0)

    def test_05_actions_suppression_and_gate(self) -> None:
        self.assertTrue(evaluate_condition("failed_rules > 0 and dq_score < 90", {"failed_rules": 1, "dq_score": 80}))
        self.assertFalse(evaluate_condition("failed_rules > 0", {"failed_rules": 0}))

        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.actions_engine._state_dir", return_value=Path(tmp)):
                gate = DQActionConfig(
                    action_id="gate-test",
                    name="Test Fail Gate",
                    action_type="fail_pipeline",
                    table_name="demo.tbl",
                    condition="failed_rules > 0",
                    cooldown_minutes=10,
                )
                save_action(gate)
                with self.assertRaises(PipelineGateFailedError):
                    evaluate_post_run_actions(
                        datasource="databricks",
                        table_name="demo.tbl",
                        metrics={"dq_score": 50.0, "failed_rules": 1, "error_rules": 1, "total_rules": 2, "unexpected_rows": 5},
                        raise_on_fail_pipeline=True,
                    )
                # Second call within cooldown should suppress instead of raising
                rep2 = evaluate_post_run_actions(
                    datasource="databricks",
                    table_name="demo.tbl",
                    metrics={"dq_score": 50.0, "failed_rules": 1, "error_rules": 1, "total_rules": 2, "unexpected_rows": 5},
                    raise_on_fail_pipeline=True,
                )
                self.assertEqual(len(rep2["suppressed_or_skipped"]), 1)
                self.assertEqual(rep2["suppressed_or_skipped"][0]["status"], "SUPPRESSED")
                delete_action("gate-test")

    def test_06_connectors_and_pyspark_export(self) -> None:
        for name in ("databricks", "aws_athena", "clickhouse", "postgresql"):
            self.assertIsNotNone(get_connector(name), f"Connector {name} missing")
        athena_res = test_athena({"aws_region": "us-west-2", "s3_staging_dir": "s3://your-athena-staging/"})
        self.assertIn(athena_res.status, ("success", "failed"))

        with patch("app.services.quarantine_service.load_table_config") as mock_load:
            mock_load.return_value = TableConfig(
                table_name="raw_data.scalar_facts",
                datasource=DatasourceType.databricks,
                execution_engine=ExecutionEngine.sql,
                rules=[
                    RuleConfig(
                        rule_id="r1",
                        rule_name="No Sentinel 32767",
                        expectation="expect_scalar_sentinel_absent",
                        column="scalar_value",
                        kwargs={"sentinel_value": 32767},
                        severity=Severity.CRITICAL,
                    )
                ],
            )
            exported = generate_emr_pyspark_script(datasource="databricks", table_name="raw_data.scalar_facts", connection_id="c1")
            self.assertIn("apply_dq_and_split", exported["pyspark_code"])
            self.assertIn("32767", exported["pyspark_code"])

    def test_07_fastapi_app_boots_with_new_routes(self) -> None:
        from app.main import app

        paths = set((app.openapi().get("paths") or {}).keys())
        self.assertIn("/api/ai/rules/profile-live", paths)
        self.assertIn("/api/ai/rules/from-prompt", paths)
        self.assertIn("/api/ai/contracts/odcs/import", paths)
        self.assertIn("/api/actions", paths)
        self.assertIn("/api/actions/gate/{datasource}/{table_name}", paths)
        self.assertIn("/api/tables/{datasource}/{table_name}/quarantine/run", paths)
        self.assertIn("/api/tables/{datasource}/{table_name}/export/pyspark", paths)
        self.assertIn("/api/tables/{datasource}/{table_name}/anomalies/detect", paths)


if __name__ == "__main__":
    unittest.main()
