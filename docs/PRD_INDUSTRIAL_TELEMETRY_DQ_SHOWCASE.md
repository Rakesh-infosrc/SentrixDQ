# Product Requirements Document (PRD): Industrial Telemetry & Predictive Fault Advisory Data Quality Showcase

| Field | Details |
| :--- | :--- |
| **Document Title** | PRD — Synthetic Industrial Telemetry Data Replica & SentrixDQ Showcase |
| **Product** | SentrixDQ (Data Quality & Observability Control Plane) |
| **Target Environment** | Databricks SQL Warehouse, Unity Catalog Delta Lake, AWS EMR Serverless (PySpark export), Multi-Engine Connectors |
| **Status** | Ready for Implementation |
| **Confidentiality Policy** | **Public / Shareable** — 100% sanitized domain model using generic industrial IoT terminology only |

---

## 1. Executive Summary

Modern industrial predictive maintenance pipelines ingest high-frequency equipment telemetry (vibration, temperature, waveform bursts), join it against slowly changing asset-hierarchy dimensions, compute rolling ML features, and stream automated fault advisories to operational issue-dispatch systems.

When upstream data glitches occur—such as sensor hardware error codes (`32767`), future timestamps, overlapping dimension history records, sudden schema changes, collector network dropouts, or uncalibrated thresholds across mixed equipment—downstream advisory engines either **miss real equipment failures** or **flood reliability teams with false alarms**.

This PRD defines the requirements for building a **reproducible, self-contained synthetic data replica** (`industrial_telemetry_poc`) and **automated showcase suite** in Databricks that:
1. Recreates all **6 major industrial predictive-maintenance pipeline pain points** deterministically.
2. Demonstrates **SentrixDQ** detecting, quarantining, alerting, circuit-breaking, and resolving every failure live in the UI and via PySpark EMR export.
3. Uses **strictly generic industry-standard terminology** so the demo, schema, code, and screenshots can be presented safely to any external or internal audience.

---

## 2. Goals, Non-Goals & Confidentiality Policy

### 2.1 Goals
- **Realistic Multi-Layer Replica:** Provide Bronze (raw sensor telemetry & waveforms), Silver (SCD Type 2 asset & policy dimensions), Gold (ML feature snapshots & signal mappings), and Advisory (model recommendation queue) Delta tables.
- **Deterministic Defect Injection:** Support single-command switching between a **Clean Baseline** (`--mode healthy`), **Multi-Failure Incident Simulation** (`--mode inject-incidents`), and **Clean Recovery** (`--mode reset`) for repeatable live demos and automated tests.
- **Full SentrixDQ Showcase Coverage:** Exercise Live Profiling, ODCS Data Contracts, Extended IoT/SCD2 SQL Rules, Inline Quarantine & Delta DLQ Materialization, AWS EMR PySpark Export, Schema Drift & Lineage Blast Radius, Grouped Anomaly Detection (`baseline_by`), `fail_pipeline` Circuit Breakers, Cooldown Alerting, and Incident V2 workflows.
- **Zero Custom Metastore Privilege Blockers:** Run cleanly inside an existing writable Unity Catalog catalog (e.g., `workspace.industrial_telemetry_poc`) without requiring top-level `CREATE CATALOG` metastore admin grants.

### 2.2 Non-Goals
- Does **not** run live FFT signal processing, binary packet deserialization, or real ML model training—those remain in compute pipelines while SentrixDQ governs inputs and outputs.
- Does **not** connect to any proprietary production storage buckets or copy real plant/customer data.

### 2.3 Sanitization & Naming Standard (Mandatory)
No proprietary platform names, internal pipeline project names, internal service names, or customer/plant names may appear anywhere in schemas, tables, columns, scripts, contracts, or UI rule labels. Only generic industrial IoT terms are permitted:

| Domain Concept | Approved Generic Identifier |
| :--- | :--- |
| Advisory / ML Pipeline | Predictive Fault Detection (PFD) Pipeline / Advisory Engine |
| Raw Scalar Telemetry | `sensor_telemetry_readings` |
| Raw Waveform Arrays | `waveform_capture_events` |
| Sensor Location Identifier | `sensor_point_id` |
| Hierarchy SCD2 Dimension | `asset_topology_dim` (`effective_from`, `effective_to`) |
| Customer Dispatch Policy SCD2 | `account_publish_policy_dim` |
| Rolling ML Features | `ml_feature_snapshots` |
| Chart Label Lookup | `signal_display_map` |
| Fault Recommendation Output | `model_advisory_queue` |
| DLQ Quarantine Outputs | `*_quarantine` Delta tables |

---

## 3. Target Personas & Demo Narrative

| Persona | What They Care About | How This Showcase Helps |
| :--- | :--- | :--- |
| **Data Platform Engineer** | Stopping silent bad telemetry & SCD2 join explosions before ETL/Spark jobs waste compute | Sees inline Delta DLQ quarantine + 1-click EMR Serverless PySpark export (`apply_dq_and_split`) |
| **ML / Analytics Engineer** | Preventing silent nulls, broken mappings, and stale feature batches from corrupting fault advisories | Sees ODCS contracts, Schema Drift alerts, and grouped MAD anomaly attribution catching subtle drift |
| **Site Reliability / Ops Lead** | Avoiding false-positive alert floods and having clear ownership when pipelines break | Sees `fail_pipeline` circuit breaker halting bad batches, cooldown alerts, and Incident V2 audit logs |
| **Executive / Architect** | Unified governance across multi-engine data stacks without custom engineering overhead | Sees single-pane health trend scorecards, lineage blast radius, and time-to-detect metrics |

---

## 4. End-to-End Architecture & Workflow Diagrams

### 4.1 Pipeline Guardrail Architecture

```mermaid
flowchart LR
    subgraph SEED["Synthetic Telemetry Generator"]
        CLEAN["Clean Week Baseline"]
        CHAOS["Chaos Batch Injector"]
    end

    subgraph LAKE["Unity Catalog Delta Replica"]
        RAW["Bronze: sensor_telemetry_readings & waveform_capture_events"]
        DIM["Silver: asset_topology_dim & account_publish_policy_dim"]
        FEAT["Gold: ml_feature_snapshots & signal_display_map"]
        ADV["Advisory: model_advisory_queue"]
    end

    subgraph SDQ["SentrixDQ Control Plane"]
        PROF["Live Profiler & ODCS Contracts"]
        RULES["IoT + SCD2 + Freshness SQL Checks"]
        QUAR["Quarantine Split & DLQ Writer"]
        ANOM["Grouped Anomaly Engine"]
        DRIFT["Schema Drift & Lineage Radius"]
        GATE["Circuit Breaker & Cooldown Alerts"]
        INC["Incident V2 & Executive Dashboard"]
    end

    subgraph TARGETS["Protected Downstream"]
        DLQ["Delta DLQ Tables"]
        EMR["AWS EMR PySpark Script"]
        DISP["Advisory Issue Dispatcher"]
    end

    CLEAN --> RAW
    CHAOS --> RAW
    CHAOS --> DIM
    CHAOS --> ADV
    RAW --> FEAT
    DIM --> FEAT
    FEAT --> ADV

    RAW --> RULES
    DIM --> RULES
    FEAT --> ANOM
    ADV --> PROF
    ADV --> DRIFT

    RULES --> QUAR
    QUAR --> DLQ
    QUAR --> EMR
    RULES --> GATE
    DRIFT --> GATE
    ANOM --> INC
    GATE -->|"Pass"| DISP
    GATE -->|"Blocked (dq_score < 95)"| INC
```

### 4.2 Interactive Demo Execution Flow (Before → Chaos → Gate → Recovery)

```mermaid
sequenceDiagram
    actor Demo as Presenter / Engineer
    participant Gen as Seed & Chaos CLI
    participant DB as Databricks Delta Replica
    participant SDQ as SentrixDQ Control Plane
    participant Gate as Circuit Breaker & Alerts

    Note over Demo,Gate: Stage 1 — Healthy Baseline
    Gen->>DB: Seed 7 days clean fleet data (--mode healthy)
    Demo->>SDQ: Run Profiler, ODCS Rules & Health Check
    SDQ-->>Demo: Score ~100% | Gate PASSED

    Note over Demo,Gate: Stage 2 — Pain Point Simulation
    Gen->>DB: Inject 6 defects (--mode inject-incidents)
    Demo->>SDQ: Execute Rule Suite, Drift Check & Anomaly Scan
    SDQ->>DB: Materialize *_quarantine Delta DLQ table
    SDQ->>Gate: Evaluate condition (dq_score < 95 or error_rules > 0)
    Gate-->>Demo: BLOCKED (fail_pipeline) + 1 Cooldown Alert + Incident V2 Opened
    Demo->>SDQ: Export AWS EMR PySpark Quarantine Script

    Note over Demo,Gate: Stage 3 — Remediation & Verification
    Gen->>DB: Apply clean batch (--mode reset)
    Demo->>SDQ: Re-run Checks & Gate
    Gate-->>SDQ: PASSED | Auto-close / Resolve Incident V2
```

---

## 5. Replicated Dataset Model & Specifications

### 5.1 Entity Relationship Diagram

```mermaid
erDiagram
    account_publish_policy_dim ||--o{ asset_topology_dim : "account_id (active SCD2)"
    asset_topology_dim ||--o{ sensor_telemetry_readings : "sensor_point_id"
    asset_topology_dim ||--o{ waveform_capture_events : "sensor_point_id"
    sensor_telemetry_readings ||--o{ ml_feature_snapshots : "aggregated windows"
    signal_display_map ||--o{ model_advisory_queue : "leading_signals mapping"
    ml_feature_snapshots ||--o{ model_advisory_queue : "asset_id / sensor_point_id"
```

### 5.2 Table Specifications

| Table Name | Grain | Approx Seed Volume | Key Columns |
| :--- | :--- | :--- | :--- |
| `sensor_telemetry_readings` | 1 row per `(sensor_point_id, sensor_role, collection_time)` | ~40,000 rows (7d @ 15m across 60 points + bursts) | `reading_id`, `sensor_point_id`, `equipment_type`, `sensor_role`, `collection_time`, `poll_interval_ms`, `vibration_peak_g`, `velocity_rms_mms`, `bias_offset_g`, `housing_temp_c`, `batch_id` |
| `waveform_capture_events` | 1 row per burst capture | ~4,000 rows | `waveform_id`, `sensor_point_id`, `collection_time`, `sampling_hz`, `sample_count`, `raw_samples` (`ARRAY<DOUBLE>`), `batch_id` |
| `asset_topology_dim` | SCD Type 2 history per sensor point | ~200 rows (150 active + historical closes) | `topology_sk`, `sensor_point_id`, `asset_id`, `asset_name`, `equipment_type`, `plant_zone`, `account_id`, `effective_from`, `effective_to`, `is_current` |
| `account_publish_policy_dim` | SCD Type 2 tenant publish rules | ~15 rows | `account_id`, `account_tier`, `auto_publish_enabled`, `effective_from`, `effective_to` |
| `ml_feature_snapshots` | Hourly/rolling feature matrix | ~10,000 rows | `snapshot_id`, `sensor_point_id`, `asset_id`, `equipment_type`, `sensor_role`, `collection_time`, `vibration_peak_g`, `velocity_rms_mms`, `bias_offset_g`, `housing_temp_c`, `rolling_7d_p95` |
| `signal_display_map` | Lookup dictionary | ~20 rows | `signal_key`, `display_label`, `chart_unit`, `updated_at` |
| `model_advisory_queue` | Downstream fault recommendations | ~300 rows | `advisory_id`, `advisory_scope`, `asset_id`, `sensor_point_id`, `health_status`, `severity_tier`, `fault_category`, `model_version`, `leading_signals`, `assessed_at_utc` |

---

## 6. Functional Requirements: The 6 Pain Points & Showcase Examples

---

### FR-1: Upstream Sensor Hygiene, Quarantine Split & PySpark EMR Export

- **Layman Problem:** Faulty sensors send hardware error codes (`32767`), timestamps from tomorrow, negative polling intervals, or empty burst arrays. Without an upstream gate, downstream ML jobs silently patch missing values as `"Unknown"` or corrupt averages.
- **Simulated Defect Example (`--mode inject-incidents`):**
  - `sensor_telemetry_readings`: 35 rows injected with `vibration_peak_g = 32767.0`, 15 rows with `collection_time = NOW() + 48 HOURS`, 20 rows with `poll_interval_ms = -5` or `950000`, and 15 rows with `equipment_type = NULL`.
  - `waveform_capture_events`: 12 rows injected with `raw_samples = []` (empty array).
- **SentrixDQ Solution Requirements:**
  1. Run native rules from [extended_sql_checks.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/execution/extended_sql_checks.py):
     - `expect_scalar_sentinel_absent` (`column="vibration_peak_g"`, `sentinel_value=32767`)
     - `expect_column_values_not_in_future` (`column="collection_time"`, `tolerance_minutes=60`)
     - `expect_column_values_to_be_between` (`column="poll_interval_ms"`, `min_value=1`, `max_value=600000`)
     - `expect_column_values_to_not_be_null` (`column="equipment_type"`)
     - `expect_array_elements_valid` (`column="raw_samples"`, `min_length=1`)
  2. Call **Quarantine Split** (`POST /tables/databricks/{table}/quarantine/run` in [quarantine_service.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/quarantine_service.py)) to write failing rows into `sensor_telemetry_readings_quarantine` with `_dq_errors` and `_dq_checked_at`.
  3. Export a standalone AWS EMR Serverless PySpark pipeline (`GET /tables/databricks/{table}/export/pyspark`).
- **Acceptance Criteria:**
  - `quarantined_rows` exactly equals the injected bad row count (`85` telemetry rows, `12` waveform rows) with zero false-quarantined healthy rows.
  - Exported PySpark script compiles cleanly (`python -m py_compile`) and contains `apply_dq_and_split(df)`.

---

### FR-2: SCD Type 2 Overlap & Foreign Key Integrity Enforcement

- **Layman Problem:** If an asset hierarchy table fails to close an old row before inserting a new one, one physical sensor has two "currently active" parent records (`effective_to IS NULL`). Joining recommendations against this table duplicates alarms or attaches the wrong customer notification rule.
- **Simulated Defect Example (`--mode inject-incidents`):**
  - Insert 2 overlapping `[effective_from, effective_to]` rows for `SP-0042` in `asset_topology_dim` (both open-ended `effective_to IS NULL`).
  - Insert 3 rows in `asset_topology_dim` referencing `account_id = 'ACCT-999'` which does not exist in `account_publish_policy_dim`.
- **SentrixDQ Solution Requirements:**
  1. Execute `expect_scd2_no_overlaps` (`key_columns=["sensor_point_id"]`, `start_col="effective_from"`, `end_col="effective_to"`).
  2. Execute `expect_foreign_key_values_to_exist` (`column="account_id"`, `reference_table="...account_publish_policy_dim"`, `reference_column="account_id"`).
- **Acceptance Criteria:**
  - Both rules report `FAILED`, return `unexpected_count > 0`, and surface `SP-0042` and `'ACCT-999'` in failed samples.

---

### FR-3: ODCS Data Contracts, Schema Drift & Lineage Blast Radius

- **Layman Problem:** Upstream advisory models add, rename, or drop fields (`severity_tier` → `sev_level`) or lose lookup dictionary entries (`signal_display_map`). Downstream dispatchers silently fall back to defaults instead of failing fast, degrading customer-facing alerts.
- **Simulated Defect Example (`--mode inject-incidents`):**
  - Recreate/alter `model_advisory_queue` batch with column `severity_tier` replaced/renamed, 8 rows missing `model_version`, and invalid `severity_tier = 'urgent_v2'`.
  - Remove 2 active signal keys from `signal_display_map`.
- **SentrixDQ Solution Requirements:**
  1. Import `model_advisory_queue.odcs.yaml` via **ODCS Contract Importer** (`POST /contracts/odcs/import` in [odcs_contract_service.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/odcs_contract_service.py)), auto-generating enum, non-null, and latency SLA rules.
  2. Register lineage graph edges (`sensor_telemetry_readings` → `ml_feature_snapshots` → `model_advisory_queue`; `asset_topology_dim` → `model_advisory_queue`) via [routes_lineage.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/api/routes_lineage.py).
  3. Run **Schema Drift Detection** (`POST /schema-drift/{datasource}/{table}` in [advanced_dq_insights.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/advanced_dq_insights.py)).
- **Acceptance Criteria:**
  - Drift check explicitly lists removed/added/changed columns and maps them to broken rules and downstream blast-radius impact.

---

### FR-4: Freshness SLAs, Gap Continuity, Pipeline Gate & Alert Cooldowns

- **Layman Problem:** A gateway loses connectivity for 4 hours, leaving silent holes in the time series. Meanwhile, a 15-minute scheduled job advances its checkpoint on empty/incomplete data or spams PagerDuty/Teams every 15 minutes with identical failure alerts.
- **Simulated Defect Example (`--mode inject-incidents`):**
  - Omit telemetry rows for sensor points `SP-0010`..`SP-0018` across a 4-hour gap while keeping the remaining fleet active (so total table row count still looks "mostly normal"), and hold `model_advisory_queue` stale past its 60-minute SLA.
- **SentrixDQ Solution Requirements:**
  1. Execute `expect_data_freshness` (`max_age_minutes=30`), `expect_data_fresh_per_time_window`, and `expect_no_time_series_gaps` (`group_col="sensor_point_id"`, `time_col="collection_time"`, `max_gap_minutes=60`).
  2. Configure a `fail_pipeline` circuit breaker (`condition="dq_score < 95 or error_rules > 0"`, `cooldown_minutes=15`, `on_status_change_only=true`) in [actions_engine.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/actions_engine.py).
  3. Evaluate Gate via `POST /actions/gate/{datasource}/{table}`.
- **Acceptance Criteria:**
  - Gap check flags `SP-0010`..`SP-0018` specifically despite healthy fleet volume elsewhere.
  - Gate returns `gate_passed = false` (`BLOCKED`) on the defective batch; running the gate twice within 15 minutes produces `FIRED` once and `SUPPRESSED` on the duplicate trigger.

---

### FR-5: Per-Asset / Per-Axis Grouped Anomaly Detection (Beyond Static Thresholds)

- **Layman Problem:** Heavy centrifugal pumps normally vibrate at `3.5g–4.2g`, whereas precision compressors operate near `0.5g`. A single static limit (`vibration > 5.0g`) misses a compressor jumping 3x to `1.8g`—or triggers constant false alarms if lowered to `1.5g`.
- **Simulated Defect Example (`--mode inject-incidents`):**
  - Healthy pumps continue operating cleanly around `3.8g`.
  - Compressor `SP-0088` experiences a sudden mounting shift: `bias_offset_g` jumps from `0.02` to `0.65` and `velocity_rms_mms` triples from `0.9` to `2.8` (still well below normal pump levels!).
- **SentrixDQ Solution Requirements:**
  1. Run `POST /tables/databricks/{ml_feature_snapshots}/anomalies/detect` ([row_anomaly_service.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/row_anomaly_service.py)) with:
     - `baseline_by = ["equipment_type", "sensor_role"]`
     - `baseline_over_time = "collection_time"`
     - `columns = ["vibration_peak_g", "velocity_rms_mms", "bias_offset_g", "housing_temp_c"]`
- **Acceptance Criteria:**
  - Anomaly engine surfaces `SP-0088` near the top of `anomalous_rows` with dominant feature attribution on `bias_offset_g` and `velocity_rms_mms`, while healthy `3.8g` pumps remain unflagged.

---

### FR-6: Live Profiling, Unified Dashboard & Incident V2 Resolution Lifecycle

- **Layman Problem:** Engineers bounce across separate query consoles to inspect schemas, write rules manually, and track fixes in ad-hoc chat threads with no audit history.
- **SentrixDQ Solution Requirements:**
  1. Run **Live Warehouse Profiler** (`POST /rules/profile-live/{datasource}/{table}` in [live_profiler_service.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/services/live_profiler_service.py)) directly against Databricks Delta tables—auto-proposing rules for sentinel spikes, timestamps, nulls, and SCD2 keys with zero CSV export.
  2. Create and manage **Incident V2** records ([routes_incidents.py](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/app/api/routes_incidents.py)) tied to the chaos batch, assign an owner, transition status (`OPEN` → `INVESTIGATING` → `RESOLVED`) after clean re-seed, and view trend scorecards on the Dashboard.

---

## 7. Non-Functional Requirements

| Category | Requirement |
| :--- | :--- |
| **Zero Sensitive Leakage** | Automated CI/test check asserts none of the forbidden proprietary/client strings appear anywhere in the generator, seed rows, contracts, or docs. |
| **Determinism & Idempotency** | Using a fixed random seed (`seed=42`), `--mode healthy`, `--mode inject-incidents`, and `--mode reset` always produce exact reproducible row counts and failure signatures. |
| **Runtime Speed** | Full seed generation takes under 90 seconds on a Databricks Starter/2XS SQL Warehouse; live demo rule + quarantine + gate pass runs in under 20 seconds. |
| **Permission Safety** | Targets a configurable `<catalog>.<schema>` (default `workspace.industrial_telemetry_poc`) so it works on Databricks Free Edition and enterprise Unity Catalog alike without metastore-admin rights. |
| **Zero Production Disruption** | Showcase runs strictly inside its isolated schema and leaves `sentrixdq` control-plane metadata/Lakebase projects untouched except for showcase table entries that can be cleanly toggled in scope. |

---

## 8. Deliverables & Acceptance Milestones

| Milestone | Deliverable | Verification Method |
| :--- | :--- | :--- |
| **M1 — Data Generator** | `scripts/demo_industrial_replica/seed_industrial_replica.py` | Creates all 7 tables cleanly in Databricks + reproduces all 6 defect scenarios deterministically |
| **M2 — Showcase Config & Contracts** | `scripts/demo_industrial_replica/contracts/model_advisory_queue.odcs.yaml` + `setup_sentrixdq_showcase.py` | Imports ODCS contract, registers lineage edges, creates rule suite, anomaly config, and circuit-breaker gate |
| **M3 — E2E Automated Verification** | `backend/tests/test_industrial_showcase_e2e.py` | Unit + integration suite verifying all 6 FR assertions + automated zero-sensitive-string audit passes 100% |
| **M4 — Presenter Runbook** | `docs/INDUSTRIAL_SHOWCASE_DEMO_GUIDE.md` | Annotated 10-minute step-by-step live demo walkthrough for engineering & leadership reviews |

---

## 9. Implementation Sign-Off Prerequisites

Before M1–M4 code generation begins, confirm:
1. **Target Databricks Catalog & Schema:** e.g., `workspace.industrial_telemetry_poc` (or specify an existing catalog with `CREATE SCHEMA` / `CREATE TABLE` permission).
2. **Optional Secondary Engine Demo:** Confirm whether Databricks Delta-only is sufficient for v1 of the showcase, or whether to also seed a mirror lookup table in PostgreSQL / Lakebase for multi-engine comparison.
