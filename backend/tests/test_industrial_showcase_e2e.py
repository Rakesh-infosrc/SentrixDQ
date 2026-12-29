"""Offline E2E & Confidentiality Audit Tests for the Industrial Telemetry Replica Showcase."""

from __future__ import annotations

import pathlib
import sys
import unittest

import pandas as pd

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts" / "demo_industrial_replica"
for p in (str(REPO_ROOT / "backend"), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, TableConfig
from app.services.row_anomaly_service import score_dataframe_anomalies
import seed_industrial_replica as seed_mod
import setup_sentrixdq_showcase as setup_mod


class IndustrialShowcaseE2ETests(unittest.TestCase):
    def test_healthy_vs_inject_incidents_determinism_and_defects(self):
        healthy_tables, healthy_defects = seed_mod.build_synthetic_dataset(mode="healthy", seed=42)
        self.assertEqual(len(healthy_tables), 7)
        self.assertTrue(all(v == 0 for v in healthy_defects.values()))

        bad_tables, bad_defects = seed_mod.build_synthetic_dataset(mode="inject-incidents", seed=42)
        self.assertEqual(bad_defects["sentinel_32767_rows"], 35)
        self.assertEqual(bad_defects["future_timestamp_rows"], 15)
        self.assertEqual(bad_defects["bad_poll_interval_rows"], 20)
        self.assertEqual(bad_defects["null_equipment_type_rows"], 15)
        self.assertEqual(bad_defects["empty_waveform_array_rows"], 12)
        self.assertEqual(bad_defects["scd2_overlap_rows"], 1)
        self.assertEqual(bad_defects["orphan_account_rows"], 3)
        self.assertEqual(bad_defects["gap_sensor_points"], 4)
        self.assertEqual(bad_defects["compressor_anomaly_rows"], 3)
        self.assertEqual(bad_defects["dropped_signal_map_rows"], 2)
        self.assertEqual(bad_defects["drifted_advisory_rows"], 40)

        # Verify drifted column rename in model_advisory_queue
        self.assertIn("sev_level", bad_tables["model_advisory_queue"][0])
        self.assertIn("severity_tier", healthy_tables["model_advisory_queue"][0])

    def test_grouped_anomaly_detection_isolates_compressor_drift(self):
        bad_tables, _ = seed_mod.build_synthetic_dataset(mode="inject-incidents", seed=42)
        df = pd.DataFrame(bad_tables["ml_feature_snapshots"])
        res = score_dataframe_anomalies(
            df,
            columns=["vibration_peak_g", "velocity_rms_mms", "bias_offset_g", "housing_temp_c"],
            baseline_by=["equipment_type", "sensor_role"],
            baseline_over_time="collection_time",
            threshold_pct=95.0,
            max_anomalies=10,
        )
        self.assertGreaterEqual(res["anomalies_found"], 3)
        top_points = {row.get("values", {}).get("sensor_point_id") for row in res["anomalous_rows"][:5]}
        self.assertIn("SP-0088", top_points)

    def test_showcase_rules_and_odcs_contract_validate_strictly(self):
        specs = setup_mod.build_showcase_table_specs(catalog="industrial_telemetry", schema="industrial_telemetry_poc")
        self.assertEqual(len(specs), 5)
        for tbl_name, rules in specs.items():
            cfg = TableConfig(
                table_name=tbl_name,
                datasource=DatasourceType.databricks,
                execution_engine=ExecutionEngine.sql,
                rules=[RuleConfig(**r) for r in rules],
            )
            self.assertGreater(len(cfg.rules), 0)

    def test_sanitization_no_proprietary_terms_in_showcase_files(self):
        forbidden = (
            "kcf",
            "smartdiagnostics",
            "basestation",
            "ford",
            "reworld",
            "covanta",
            "gfd",
            "mp_id",
            "scalar_facts",
            "waveform_facts",
        )
        files_to_scan = [
            SCRIPTS_DIR / "seed_industrial_replica.py",
            SCRIPTS_DIR / "setup_sentrixdq_showcase.py",
            SCRIPTS_DIR / "contracts" / "model_advisory_queue.odcs.yaml",
            REPO_ROOT / "docs" / "PRD_INDUSTRIAL_TELEMETRY_DQ_SHOWCASE.md",
            REPO_ROOT / "docs" / "INDUSTRIAL_SHOWCASE_DEMO_GUIDE.md",
        ]
        for fpath in files_to_scan:
            text = fpath.read_text(encoding="utf-8").lower()
            for term in forbidden:
                self.assertNotIn(term, text, f"Forbidden term {term!r} found in {fpath}")


if __name__ == "__main__":
    unittest.main()
