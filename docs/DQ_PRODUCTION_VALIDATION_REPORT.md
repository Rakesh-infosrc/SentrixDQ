# DQ Spark Production Validation Report

- **Started:** 2026-06-25T07:11:27.007417+00:00
- **Table:** `workspace.synthetic_data.user_session_summary`
- **Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`
- **Spark enabled:** True
- **Bulk persist:** True
- **Overall:** `passed_with_warnings`

## UI-equivalent API checks

| Check | Status | Detail |
|-------|--------|--------|
| dashboard_results_history | skipped | DATABRICKS_HOST is required for UC Volume artifacts. |
| rule_results_config | passed | 6 rules |
| execution_history | passed | 20 entries |
| scheduler_config | passed | no schedule (manual-only ok) |
| alerts_module | passed | app.services.alert_engine |
| exports_run_metadata | failed | delta rule_results rows=0 for execution_id |
| spark_session_cache | passed | cached_sessions=1 |

## Concurrent execution tests

### Parallelism: 1

- Success: 1/1
- Wall time: 250821.02 ms
- Avg run total: 95279.02 ms
- Avg persist: 0.0 ms
- Avg Delta statements/writes: 39.0 / 23.0
- Delta conflicts: 0
- Sessions before/after: 0 / 1

| Run | Route | Total ms | Spark session | DF load | Spark rules | Fallbacks | Speedup |
|-----|-------|----------|---------------|---------|-------------|-----------|---------|
| 0 | mixed | 95279.02 | 26276.59 | 7949.19 | 66601.36 | 1 | 0.41 |

### Parallelism: 5

- Success: 5/5
- Wall time: 160947.25 ms
- Avg run total: 44532.23 ms
- Avg persist: 0.0 ms
- Avg Delta statements/writes: 13.4 / 13.4
- Delta conflicts: 4
- Sessions before/after: 1 / 1

| Run | Route | Total ms | Spark session | DF load | Spark rules | Fallbacks | Speedup |
|-----|-------|----------|---------------|---------|-------------|-----------|---------|
| 0 | mixed | 45732.08 | 0.02 | 742.18 | 22275.31 | 1 | 0.85 |
| 1 | mixed | 43765.2 | 0.03 | 523.24 | 26368.23 | 1 | 0.89 |
| 2 | mixed | 44405.96 | 0.06 | 630.83 | 21127.87 | 1 | 0.88 |
| 3 | mixed | 40758.05 | 0.03 | 624.12 | 20109.28 | 1 | 0.96 |
| 4 | mixed | 47999.87 | 0.02 | 699.15 | 19981.88 | 1 | 0.81 |

### Parallelism: 10

- Success: 10/10
- Wall time: 250863.64 ms
- Avg run total: 74843.91 ms
- Avg persist: 0.0 ms
- Avg Delta statements/writes: 9.3 / 9.3
- Delta conflicts: 3
- Sessions before/after: 1 / 1

| Run | Route | Total ms | Spark session | DF load | Spark rules | Fallbacks | Speedup |
|-----|-------|----------|---------------|---------|-------------|-----------|---------|
| 0 | mixed | 49698.24 | 0.03 | 633.23 | 25243.27 | 1 | 0.78 |
| 1 | mixed | 131345.59 | 0.02 | 1127.17 | 22810.64 | 1 | 0.3 |
| 2 | mixed | 138939.85 | 0.02 | 1105.73 | 23241.01 | 1 | 0.28 |
| 3 | mixed | 39815.02 | 0.04 | 617.68 | 22098.0 | 1 | 0.98 |
| 4 | mixed | 43395.73 | 0.03 | 683.1 | 22210.29 | 1 | 0.9 |
| 5 | mixed | 51406.67 | 0.02 | 1138.8 | 23715.42 | 1 | 0.76 |
| 6 | mixed | 143606.42 | 0.03 | 614.73 | 21978.0 | 1 | 0.27 |
| 7 | mixed | 48309.55 | 0.03 | 878.42 | 25177.28 | 1 | 0.81 |
| 8 | mixed | 48580.53 | 0.02 | 997.7 | 24840.66 | 1 | 0.8 |
| 9 | mixed | 53341.5 | 0.03 | 686.32 | 25444.07 | 1 | 0.73 |

### Parallelism: 20

- Success: 20/20
- Wall time: 344068.71 ms
- Avg run total: 31248.35 ms
- Avg persist: 0.0 ms
- Avg Delta statements/writes: 6.85 / 6.85
- Delta conflicts: 8
- Sessions before/after: 1 / 1

| Run | Route | Total ms | Spark session | DF load | Spark rules | Fallbacks | Speedup |
|-----|-------|----------|---------------|---------|-------------|-----------|---------|
| 0 | mixed | 31925.82 | 0.02 | 551.71 | 18433.39 | 3 | 1.22 |
| 1 | mixed | 25908.37 | 0.04 | 525.99 | 12892.24 | 4 | 1.51 |
| 2 | mixed | 31878.71 | 0.02 | 548.82 | 18967.2 | 3 | 1.22 |
| 3 | mixed | 68953.14 | 0.02 | 998.76 | 14656.57 | 4 | 0.57 |
| 4 | mixed | 27064.61 | 0.04 | 1062.84 | 14071.17 | 4 | 1.44 |
| 5 | mixed | 35116.02 | 0.03 | 580.42 | 21301.25 | 3 | 1.11 |
| 6 | mixed | 27770.13 | 0.04 | 597.83 | 17367.55 | 3 | 1.4 |
| 7 | mixed | 26640.27 | 0.03 | 859.49 | 13416.01 | 4 | 1.46 |
| 8 | mixed | 33789.0 | 0.05 | 683.27 | 19761.07 | 3 | 1.15 |
| 9 | mixed | 39684.23 | 0.03 | 622.13 | 21731.61 | 3 | 0.98 |
| 10 | mixed | 27727.64 | 0.02 | 890.72 | 14563.46 | 4 | 1.41 |
| 11 | mixed | 27796.56 | 0.03 | 1855.72 | 14025.64 | 4 | 1.4 |
| 12 | mixed | 25800.22 | 0.03 | 1353.84 | 12847.13 | 4 | 1.51 |
| 13 | mixed | 25981.2 | 0.05 | 1198.02 | 13538.93 | 4 | 1.5 |
| 14 | mixed | 25901.62 | 0.04 | 640.47 | 12746.75 | 4 | 1.51 |
| 15 | mixed | 34336.45 | 0.05 | 1204.72 | 20937.87 | 3 | 1.14 |
| 16 | mixed | 24379.59 | 0.03 | 1474.17 | 11670.03 | 4 | 1.6 |
| 17 | mixed | 27573.82 | 0.02 | 1870.17 | 13613.37 | 4 | 1.41 |
| 18 | mixed | 27618.05 | 0.03 | 1291.39 | 13752.59 | 4 | 1.41 |
| 19 | mixed | 29121.53 | 0.03 | 1386.55 | 14397.49 | 4 | 1.34 |

## Manual UI checklist

Complete in the browser after this script passes:

- [ ] **Dashboard** — Governance Hub shows updated score after table run
- [ ] **Rule Results** — Execution tab reflects latest PASS/FAIL per rule
- [ ] **Execution History** — History tab lists the run with durations
- [ ] **Scheduler** — Scheduled trigger completes (if enabled for table)
- [ ] **Alerts** — Failure alert fires on intentional FAIL (optional)
- [ ] **Exports** — Failed-sample export / run JSON download works

## Operational notes

- Spark migration is **feature complete** (27 expectations). Do not expand allowlist without business approval.
- Kill switch: `DQ_SPARK_EXECUTION_ENABLED=false`
- See `docs/production/` for deployment, monitoring, and rollback guides.
