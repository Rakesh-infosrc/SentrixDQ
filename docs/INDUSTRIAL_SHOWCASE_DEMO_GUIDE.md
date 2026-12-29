# SentrixDQ Hands-On Demo & Setup Guide (Simple Step-by-Step)

> **Goal:** Wipe away any confusion by running a clean, self-contained **Industrial Telemetry & Fault Advisory** dataset in Databricks and walking through **every single SentrixDQ feature**—including **exactly how Lakebase Branching fits into the workflow**.

---

## 1. Plain-English Mental Model (Why Everything Exists Together)

Think of your Databricks workspace as having **two different brains** working together cleanly:

1. **Unity Catalog / Delta Lake (`industrial_telemetry.industrial_telemetry_poc`) = The Factory Warehouse (Heavy Sensor Data)**
   - Holds the actual industrial telemetry tables: vibration readings, waveform arrays, asset history, ML features, and fault advisories.
   - SentrixDQ **reads & checks** these tables using your Databricks SQL Warehouse (it never copies terabytes of sensor data into Postgres).

2. **Databricks Lakebase (`sentrixdq-control`) = The Safety Sandbox for Rules & Quality Gates ("Git for Rules")**
   - Stores SentrixDQ's **Data Quality Rules**, **ODCS Contracts**, **Alert & `fail_pipeline` Circuit Breakers**, and **Branch Audit Log**.
   - **Why Lakebase Branching matters here:** Suppose your engineering team wants to test stricter rules or protect a new ML advisory rollout. Instead of editing **`production`** live (which can immediately halt live pipelines or trigger alert floods), you switch or fork **`testing`** in SentrixDQ, test the strict rules against your Databricks tables, review the diff, and click **Promote to Production** only when ready.

---

## 2. What Gets Created (7 Simple Tables)

| Table Name | Plain-English Meaning | What Goes Wrong in Real Life (Simulated) |
| :--- | :--- | :--- |
| `sensor_telemetry_readings` | Raw vibration & temperature readings every 15 minutes | Broken sensors send `32767`, future dates, negative poll intervals, `NULL` equipment types, or go silent for 4 hours |
| `waveform_capture_events` | High-frequency burst sample arrays | Empty / broken waveform arrays (`[]`) |
| `asset_topology_dim` | Which plant/equipment each sensor belongs to (with history dates) | Two "currently active" rows overlap (`SP-0042`), or a sensor points to a nonexistent account (`ACCT-999`) |
| `account_publish_policy_dim` | Whether alerts auto-publish for each tenant account | Referenced by topology FK checks |
| `ml_feature_snapshots` | Hourly vibration & temperature averages per machine | Pumps cleanly run at `3.8g` while compressors run at `0.6g` — a compressor fault at `1.85g` hides below pump limits |
| `signal_display_map` | Signal-to-chart label dictionary | Dropped rows cause missing chart mappings downstream |
| `model_advisory_queue` | Fault recommendations ready to raise operational issues | Model renames column `severity_tier` → `sev_level`, leaves `model_version` blank, or stalls past its 60m SLA |

---

## 3. Complete Setup & Run Steps (5 Minutes Total)

### Step 1: Seed the Clean Baseline Data in Databricks (`healthy` mode)
Open PowerShell in the `DQ-databricks-main` repository root and run:

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\demo_industrial_replica\seed_industrial_replica.py `
  --catalog industrial_telemetry `
  --schema industrial_telemetry_poc `
  --mode healthy
```

**What just happened:** All 7 Delta tables are created inside `industrial_telemetry.industrial_telemetry_poc` with clean, 100% healthy data.

---

### Step 2: Check Databricks Integrations & Scope in SentrixDQ UI
1. Open **`https://sentrixdq-7474654903538554.aws.databricksapps.com`** and log in.
2. Go to **Integrations → Workspace Identity → Step 3 (Scope)**.
3. Click **Refresh**, select `industrial_telemetry` → check **`industrial_telemetry_poc`**, and click **Save Scope**.
4. Open **Asset Catalog** in the left sidebar — you will immediately see all 7 tables!

---

### Step 3: Turn On Lakebase Branching ("Safe Sandbox Mode")
Before adding or tightening strict rules, protect **`production`**:

1. Look at the **top-right header bar** in SentrixDQ and click the green **`production`** branch pill.
2. Switch to **`testing`** (or click **`+ Fork Branch`**, type `pilot-telemetry-rules`, and click **Create**).
3. Verify the **amber Sandbox Banner** appears at the top:
   > *"Sandbox Branch (testing) — Rule & quality gate changes are isolated from production."*

> **Plain-English Check:** Anything you configure in Steps 4–5 now lives **only** inside this sandbox branch! Anyone viewing `production` sees zero disruption.

---

### Step 4: Configure Rules, ODCS Contracts & Circuit Breaker Gate
Option A — Run the setup script against your API (or click through manually in the UI):

- **Manual 2-Minute UI Setup (Recommended so you learn every button):**
  1. Open **Asset Catalog → `industrial_telemetry.industrial_telemetry_poc.sensor_telemetry_readings` → Live Profiler** → click **Profile Live Table** to see SentrixDQ auto-suggest sentinel (`32767`), timestamp, and bounds checks without any CSV export.
  2. Add rules to `sensor_telemetry_readings` (or click AI Rule Copilot):
     - Sentinel Check (`vibration_peak_g`, reject `32767`)
     - Future Timestamp Check (`collection_time`, tolerance `60m`)
     - Poll Interval Range (`poll_interval_ms`, `1` to `600000`)
     - Time-Series Gap Check (`collection_time`, grouped by `sensor_point_id`, max gap `60m`)
  3. On `asset_topology_dim`, add **SCD2 No Overlaps** (`sensor_point_id`, `effective_from`, `effective_to`) and **Foreign Key** (`account_id` → `account_publish_policy_dim`).
  4. On `model_advisory_queue`, go to **ODCS Contract Import** and paste the contents of `scripts/demo_industrial_replica/contracts/model_advisory_queue.odcs.yaml`, then click **Lock Schema Baseline** inside **Insights / Schema Drift**.
  5. Go to **Alerts & Gates → Create Gate (`fail_pipeline`)** on `sensor_telemetry_readings` with condition `dq_score < 95 or error_rules > 0`.

---

### Step 5: Inject All 6 Real-World Failures (`inject-incidents` mode)
Now simulate a bad production hour in Databricks:

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\demo_industrial_replica\seed_industrial_replica.py `
  --catalog industrial_telemetry `
  --schema industrial_telemetry_poc `
  --mode inject-incidents
```

**Now walk through SentrixDQ and watch every feature catch its defect live:**
1. **Sensor Hygiene & Quarantine (`sensor_telemetry_readings` / `waveform_capture_events`):**
   - Run rules → `32767` spikes, future timestamps, `-5` intervals, `NULL` equipment types, and `[]` waveforms immediately fail.
   - Open **Quarantine & Actions → Run Quarantine Split** → creates `sensor_telemetry_readings_quarantine` with `_dq_errors`.
   - Click **Export PySpark EMR Script** → downloads ready-to-run Spark quarantine code (`apply_dq_and_split`).
2. **SCD2 Overlaps (`asset_topology_dim`):**
   - Run rules → immediately catches duplicate active window on `SP-0042` and orphan `ACCT-999`.
3. **Schema Drift & Freshness SLA (`model_advisory_queue`):**
   - Open **Insights → Check Schema Drift** → flags missing `severity_tier` / added `sev_level` and marks downstream ODCS rules impacted, while Freshness SLA flags stale recommendations (`> 60m`).
4. **Grouped Anomaly Detection (`ml_feature_snapshots`):**
   - Open **Anomalies** tab → set `baseline_by = ["equipment_type", "sensor_role"]` and `baseline_over_time = "collection_time"` → flags compressor `SP-0088` (`bias_offset_g` jump) while leaving healthy `3.8g` pumps clean!
5. **Circuit Breaker & Incidents (`Alerts & Gates`):**
   - Evaluate Gate → returns **BLOCKED (`fail_pipeline`)**, stopping downstream advisory dispatch and suppressing duplicate alerts after the first trigger.

---

### Step 6: Promote Approved Rules to `production` & Recover Clean State
1. Now that your strict rules on **`testing`** caught all 6 bugs reliably, click **`Compare & Promote`** in the amber sandbox banner.
2. Inspect the Rule & Policy Diff (`testing` → `production`) and click **`Promote to Production`**.
3. Check **Governance & RBAC → Databricks Lakebase Branching** to see the new `PROMOTE_BRANCH` audit entry!
4. Reset the warehouse tables back to clean healthy state anytime:

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\demo_industrial_replica\seed_industrial_replica.py `
  --catalog industrial_telemetry `
  --schema industrial_telemetry_poc `
  --mode reset
```
