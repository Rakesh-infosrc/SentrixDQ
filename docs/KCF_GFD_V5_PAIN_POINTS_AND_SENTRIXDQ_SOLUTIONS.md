# How SentrixDQ Solves KCF GFD (v3/v4 → v5) Data Quality Pain Points

> **Audience:** Engineering, ML Ops, Data Platform, and Product teams  
> **Scope:** Practical, plain-English + technical guide showing how **SentrixDQ** maps onto the KCF industrial telemetry and **General Fault Detection (GFD v3 / v4 → v5)** architecture.  
> **Confidentiality:** No customer or plant names are included; examples use generic telemetry/asset identifiers.

---

## 1. The Big Picture (In Simple Terms)

Imagine running a hospital lab that uses blood tests to diagnose patients automatically:

- In **GFD v3 / v4**, the ML jobs themselves had to double as the janitor — removing duplicate rows, guessing missing measurements (`"Unknown"`), cleaning bad temperature intervals, and discovering broken sensors *after* analysts labeled bad waveforms in spreadsheets.
- In **GFD v5 (`gfdv5-ml-issue-dispatcher`)**, the pipeline runs a **Resolve** recommendation engine whose streaming output (`recommendations_path`) is joined with asset ownership and feature mappings, then sent directly to the **Issue Disposition Lambda** to raise customer-facing machine health issues (`severity_band`, `fault_type_ids`, `leading_features`, charts).

**The core problem:** Because GFD v5 directly turns model recommendations into live issues, **any silent upstream data glitch** (a stuck `32767` sensor reading, a future timestamp, an overlapping hierarchy history record, a missing feature-mapping row, or a delayed batch) can either **trigger false machine-fault alarms** or **silently drop real faults**.

**What SentrixDQ does:** SentrixDQ sits in front of (and monitors behind) your Delta, Athena, ClickHouse, PostgreSQL, and AWS EMR Serverless pipelines as a dedicated **Data Quality Control Plane** — inspecting data *before* GFD touches it, quarantining bad rows automatically, blocking corrupted batches with a circuit breaker, and alerting engineers with full root-cause context.

---

## 2. Quick Summary: Pain Points vs. SentrixDQ Solutions

| # | KCF GFD (v3/v4 → v5) Pain Point | Simple Analogy | SentrixDQ Solution |
| :-: | :--- | :--- | :--- |
| **1** | Bad sensor values & nulls patched silently inside ML jobs (`32767`, nulls → `"Unknown"`, manual invalid-waveform CSVs) | Cooking with spoiled ingredients and hiding the taste instead of throwing them out before cooking | Inline IoT Rules (`expect_scalar_sentinel_absent`, future timestamp check, bounds) + Delta **DLQ Quarantine** + **EMR PySpark Exporter** |
| **2** | SCD Type 2 history overlaps & broken dimension joins (`physical_hierarchy_dimension`, `ownership_dimension`) | A patient having two conflicting active addresses on file, causing test results to go to the wrong doctor | `expect_scd2_no_overlaps` + `expect_foreign_key_values_to_exist` checked before Spark joins |
| **3** | Schema drift & broken lookup tables in GFD v5 (`recommendations_path` & `feature_mapping_delta_path`) | Changing the lab report columns overnight without telling the doctor reading them | **ODCS Data Contracts** + **Schema Drift Detection** + Rule Impact & Lineage Blast Radius |
| **4** | Stalled telemetry collectors, missing time windows & late batches breaking checkpoints | Expecting hourly heart-rate updates, not noticing the monitor unplugged for 4 hours, and issuing an empty report | **Freshness SLA Monitor**, `expect_no_time_series_gaps`, and **`fail_pipeline` Circuit Breaker** with alert cooldowns |
| **5** | One static threshold failing across different asset types & axes (pumps vs. fans, X/Y vibration, multi-state machines) | Using the same normal heart-rate limit for an elephant and a hummingbird | Per-group & time-aware anomaly detection (`baseline_by` + `baseline_over_time` Median/MAD Z-scores) |
| **6** | Blind spots across 5 disconnected engines (S3 Delta, Athena, ClickHouse, PostgreSQL, EMR Serverless) | Checking 5 separate apps to figure out whether a pipeline problem started in the database or the ML job | **Unified Control Plane** connecting Databricks SQL, Athena/Glue, ClickHouse, Postgres + **Live Profiler** + **Incident V2** |

---

## 3. Detailed Pain Point Breakdown (Simple Explanation + Real Examples)

---

### Pain Point 1: Dirty Sensor Data Gets Patched Silently Inside ML Code (Instead of Blocked Upstream)

#### Simple Layman Explanation
Suppose a thermometer breaks and keeps reporting `999°F` or leaves the temperature blank. Instead of flagging the broken thermometer at the front door, the chef fills in yesterday's temperature (`forward_fill`), writes `"Unknown"` on the machine label, and keeps cooking. Later, a human analyst has to look at weird dishes and manually write a spreadsheet list of which ingredients were bad.

#### What Happens in KCF's Codebase
- In `core/ml_ops/gfd_ml_inference_v4/preprocess_data.py`, Spark preprocessing silently fills missing `asset_type` values with `"Unknown"` and runs `forward_optimized_filling` / `back_optimized_filling` across vibration readings.
- In `core/ml_ops/gfd_ml_inference_v4/aggregate_features.py` (`prepare_temperature_readings`), each job has to defensively drop nulls and bad `update_interval` values (`<= 0` or `> 600_000`) inside the feature step itself.
- In `core/ml_ops/invalid_waveform_data_gold/__main__.py` and `core/doc/05_ml_ops/01_general_fault_detection/02_gfd_tagged_data_retrieval.md`, bad telemetry (`invalid_sensor_data`) is tracked retrospectively via manually curated CSV spreadsheets (`gfd_gold_labels.csv` / `invalid_waveform_csv_s3_uri`).
- Data lake locations define DLQ targets (`scalar_facts_dlq`, `waveform_facts_dlq`, `tag_scalar_facts_dlq`), requiring custom Spark boilerplate for every pipeline to split good vs. bad rows.

#### How SentrixDQ Solves It (With Example)
SentrixDQ validates rows *before* GFD reads them, separates bad rows into a Delta Dead-Letter Queue (DLQ) with exact failure reasons, and generates the exact PySpark code for AWS EMR Serverless.

**Example Rule Setup on `scalar_facts` / `gfd_ml_features`:**
1. **`expect_scalar_sentinel_absent`** (`column: "accel_peak"`, `sentinel_value: 32767`) → catches hardware error sentinel values.
2. **`expect_column_values_not_in_future`** (`column: "collection_time"`, `tolerance_minutes: 60`) → catches edge-node clock drift.
3. **`expect_column_values_to_be_between`** (`column: "update_interval"`, `min_value: 1`, `max_value: 600000`) → replaces ad-hoc job filters.
4. **`expect_array_elements_valid`** (`column: "waveform_samples"`, `min_length: 1`) → catches empty/corrupted burst arrays.

**What SentrixDQ Outputs Automatically (`quarantine_service.py`):**
- Good rows continue cleanly into GFD (`valid_df`).
- Bad rows are diverted to `<table_name>_quarantine` with audit columns:
  - `_dq_errors`: e.g. `["sentinel_32767_check", "future_timestamp_check"]`
  - `_dq_checked_at`: UTC timestamp of inspection
- One-click **Export PySpark EMR Script** produces a standalone `apply_dq_and_split(df)` script ready for AWS EMR Serverless (`Spark 3.5 + Delta Lake`) so engineering deploys zero hand-written validation glue.

---

### Pain Point 2: Overlapping SCD Type 2 History Breaks Dimension Joins & Issue Ownership

#### Simple Layman Explanation
Think of a company directory that keeps history (`Start Date` and `End Date` for who manages each machine). If a data bug forgets to close out the old record before opening a new one, Machine #42 suddenly has **two active managers at the same time**. When an alert fires, the join doubles the rows—either generating duplicate alarms or routing the alert to the wrong customer policy.

#### What Happens in KCF's Codebase
- KCF's Gold table and GFD v5 dispatcher both depend on SCD Type 2 tables (`physical_hierarchy_dimension`, `hardware_dimension`, `ownership_dimension`, `capture_characteristics_dimension`) filtered by `scd_end_time IS NULL` (for example in `core/issue_management/gfd_ml_issue_dispatcher/get_data.py` and `core/ml_ops/gfd_gold_v3/build_gfd_gold_table.py`).
- In `gfd_ml_issue_dispatcher`, `ml_results` joins `physical_hierarchy_dimension` (`external_mp_id -> ownership_id`) and then `ownership_dimension` (`ownership_id -> publish_model_issues`).
- If an SCD2 sync leaves overlapping `[scd_start_time, scd_end_time]` ranges or orphaned `ownership_id` / `mp_id` keys, issues can be duplicated, suppressed wrongly (`publish_model_issues`), or mapped to stale metadata.

#### How SentrixDQ Solves It (With Example)
SentrixDQ runs two native SQL integrity checks across Databricks SQL, Athena, and PostgreSQL before GFD or Issue Dispatcher executes:

1. **`expect_scd2_no_overlaps`** on `physical_hierarchy_dimension` & `ownership_dimension`:
   - Parameters: `key_columns: ["physical_external_id"]`, `start_col: "scd_start_time"`, `end_col: "scd_end_time"`.
   - **Result:** Instantly pinpoints the exact entity IDs whose validity windows overlap (including open-ended `NULL` end times).
2. **`expect_foreign_key_values_to_exist`** on GFD v5 inputs:
   - Verifies that every `ownership_id` in `physical_hierarchy_dimension` exists as an active key in `ownership_dimension`, and every `mp_id` exists in `physical_hierarchy_dimension`.

---

### Pain Point 3: Silent Schema Drift & Broken Mapping Tables in GFD v5 Dispatch

#### Simple Layman Explanation
Imagine two teams sharing an Excel sheet where Team A renames column `"Severity"` to `"sev_band"` or stops updating a lookup tab. Team B's automated emailer doesn't crash—instead, it silently falls back to generic default values (`0.5` severity and generic plots), sending unhelpful alerts to users until someone notices weeks later.

#### What Happens in KCF's Codebase
- In **GFD v5** (`core/issue_management/gfd_ml_issue_dispatcher/`):
  - `get_data.py` reads 16+ columns from Resolve's `recommendations_path` (`assessment_scope`, `severity_band`, `fault_type_ids`, `model_version`, `leading_features`, `plot_points`, `chart_annotations`).
  - `settings.py` falls back to `DEFAULT_SEVERITY = 0.5` and `DEFAULT_ML_ALGORITHM_ID = "gfd_resolve_0.0.1"` if bands/versions are missing or unrecognized.
  - `load_feature_mapping()` reads `feature_mapping_delta_path`; if unavailable or drifted, it quietly falls back to identity mapping and generic default plots (`CHANGELOG.md` 1.2.0 / 1.4.0 / 2.0.0).

#### How SentrixDQ Solves It (With Example)
SentrixDQ turns implicit schema assumptions into versioned contracts and proactively detects drift:

1. **ODCS Data Contracts (`odcs_contract_service.py`):**
   - Upload a clean YAML contract defining `recommendations` guarantees:
     - `severity_band` must be in `["low", "moderate", "severe"]`
     - `assessment_scope` must be in `["monitoring_point", "asset", "assembly"]`
     - `model_version` and `fault_type_ids` cannot be all-blank/null
     - `slaProperties`: max ingestion latency ≤ 60 minutes
   - SentrixDQ compiles the contract directly into executable rules.
2. **Schema Drift Detection & Impact Analysis (`advanced_dq_insights.py`):**
   - Compares current table columns/types against the saved baseline snapshot.
   - If Resolve changes a column type or drops `leading_features` / `mapped_output`, SentrixDQ surfaces a **Schema Drift Alert** listing **exact added/removed/type-changed columns** and **every affected DQ rule and downstream asset** via its Dependency/Lineage Blast Radius view.

---

### Pain Point 4: Collector Dropouts, Time-Series Gaps & Empty Batches Triggering Bad Runs

#### Simple Layman Explanation
If a factory loses Wi-Fi for 3 hours, no sensor readings arrive. A blind scheduled job still wakes up at the top of the hour, sees almost zero rows, advances its bookmark (`checkpoint`), or sends out alerts—or worse, sends 500 identical PagerDuty/Teams pages every 15 minutes until someone turns off notifications.

#### What Happens in KCF's Codebase
- Both `gfd_ml_spectrums_v4` and `gfd_ml_issue_dispatcher` (`WINDOW_LENGTH = "15 minutes"`, `startingTimestamp`, Delta `checkpointLocation`) process incremental time windows.
- In `core/ml_ops/eligible_health_ranges/types.py`, invalid retrieval windows occur when monitoring-point creation times conflict with retrieval windows.
- Without an upstream completeness and freshness gate, upstream stalls cause partial windows, delayed recommendations, or silent missed detections.

#### How SentrixDQ Solves It (With Example)
SentrixDQ pairs time-window rules with a pipeline **Circuit Breaker** and smart **Cooldown Alerting**:

1. **Freshness & Window Continuity Rules:**
   - **`expect_data_freshness`** (`column: "collection_time"`, `max_age_minutes: 30`) + Freshness SLA tracking (`DESCRIBE DETAIL` / `MAX(ts)`).
   - **`expect_data_fresh_per_time_window`** & **`expect_no_time_series_gaps`** (`group_col: "mp_id"`, `time_col: "collection_time"`, `max_gap_minutes: 60`) → immediately reveals *which* `mp_id` sensors stopped reporting.
2. **`fail_pipeline` Gate & Cooldown Suppression (`actions_engine.py`):**
   - Configure a gate: **`condition: "dq_score < 95 or error_rules > 0"`**.
   - If upstream telemetry is stale or broken, SentrixDQ returns a **FAILED gate status**, halting the Step Functions / EMR / Resolve dispatch run *before* incomplete data advances checkpoints or emits bogus customer issues.
   - Alerts to **Microsoft Teams, PagerDuty, Slack, or Webhook** use configurable `cooldown_minutes` (default `15m`) and `on_status_change_only` so engineers get **one clear actionable incident**, never an alert storm.

---

### Pain Point 5: One Static Threshold Doesn't Work Across Different Machines & Axes

#### Simple Layman Explanation
A giant industrial crusher naturally vibrates much harder than a small precision fan, and a sensor's X-axis behaves differently from its Y-axis or board temperature. If you set one rule like *"alert whenever vibration > 5g"*, you either drown in false alarms on big machines or miss subtle failures on quiet machines.

#### What Happens in KCF's Codebase
- KCF monitors diverse `asset_type` classes (pumps, fans, motors) and roles (`VibrationXAxis`, `VibrationYAxis`, temperature) across multi-state operating regimes (`multiple_operating_states`, `sampling_frequency_sensitivity`, and `on/off` shifts documented in `02_gfd_tagged_data_retrieval.md` and `01_baselining_gfd_prototype.md`).

#### How SentrixDQ Solves It (With Example)
SentrixDQ includes **group-conditioned, time-aware row anomaly detection** (`row_anomaly_service.py` — `score_dataframe_anomalies`) alongside `expect_no_rolling_aggr_outliers`:

- **Example Anomaly Check Configuration:**
  - Table: `gfd_ml_features_v4`
  - **`baseline_by`**: `["asset_type", "sensor_role_type_code"]` (or `["mp_id", "sensor_role_type_code"]`)
  - **`baseline_over_time`**: `"collection_time"`
  - Metrics scored: `accel_peak`, `vel_rms`, `accel_dc_offset`, `temperature`
- **What Happens:**
  - Instead of comparing a pump to a fan, SentrixDQ calculates robust **Median + MAD Z-scores inside each peer group** and removes normal time-trend drift.
  - Each anomalous row receives a **0–100 anomaly score** plus **per-feature attribution percentages** (e.g., `accel_dc_offset: 74%`, `vel_rms: 26%`), making it immediately obvious *why* a monitoring point drifted (for example, sensor movement / DC offset jump vs. broad vibration spike).

---

### Pain Point 6: Data Quality Blind Spots Across 5 Separate Storage & Compute Engines

#### Simple Layman Explanation
When customer data flows from Postgres metadata into S3 Delta tables, gets queried via Athena, served in ClickHouse, and processed by Spark on EMR Serverless, spotting *where* data broke feels like playing detective across five disconnected rooms with no shared security camera.

#### What Happens in KCF's Codebase
- KCF's production architecture spans **S3 Delta Lake**, **AWS Athena/Glue**, **ClickHouse**, **Aurora/RDS PostgreSQL**, and **AWS EMR Serverless** (`core/doc/01_data_platform/01_data_platform_overview.md`).
- Engineers have no single web interface to profile live tables, test SQL rules across engines, track open DQ incidents, or audit who changed a quality gate.

#### How SentrixDQ Solves It (With Example)
- **Multi-Engine Connectors (`lakehouse_connectors.py`):** Query and validate Databricks SQL / Unity Catalog, AWS Athena/Glue, ClickHouse Cloud, and Aurora/RDS PostgreSQL from one control plane.
- **Live Warehouse Profiler (`live_profiler_service.py`):** Point SentrixDQ at a live table (no CSV download needed); it inspects null rates, min/max distributions, sentinel spikes (`32767`), UUIDs, timestamps, and SCD2 columns, then **auto-generates ready-to-activate rules**.
- **Incident V2 & Governance (`incident_service_v2.py` + RBAC):** When a rule fails on `recommendations` or `scalar_facts`, SentrixDQ opens a tracked incident, assigns an owner, records remediation notes, preserves a full audit trail, and graphs table quality trends over time.

---

## 4. Practical Integration Pattern for KCF (Where SentrixDQ Fits Without Disrupting Compute)

SentrixDQ is designed to **protect** KCF's pipelines without replacing specialized signal-processing code:

1. **Keep in KCF Spark / Rust / Python pipelines:** Binary FlatBuffers deserialization (`collector_packet_spark_udfs.py`), FFT burst spectral math (`gfd_ml_spectrums_v4/burst_transforms.py`), 120s unchanged-reading deduplication, and stateful `detect_sensor_movement` lag flags.
2. **Move to SentrixDQ Control Plane:**
   - **Pre-GFD Gate (Before `gfd_ml_features_v4` / Resolve):** Export SentrixDQ's PySpark quarantine script into EMR Serverless + run SCD2 overlap & FK checks on `physical_hierarchy_dimension` / `ownership_dimension`.
   - **GFD v5 Output Contract (On Resolve `recommendations` & `feature_mapping`):** Run ODCS contract checks, Schema Drift monitoring, Freshness SLAs, and `fail_pipeline` gating before `gfdv5-ml-issue-dispatcher` triggers the `issue_disposition` Lambda.
   - **Cross-Engine Observability:** Monitor Databricks Delta, Athena, ClickHouse, and Aurora PostgreSQL health scores, failed-row samples, and Incident V2 resolution workflows in one unified dashboard.
