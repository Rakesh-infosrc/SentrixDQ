# Databricks Connect — Infrastructure Readiness Checklist

**Status:** Pre-Phase 2 — do not implement Spark code until this checklist is signed off.  
**Strategy:** Databricks Connect from external FastAPI backend (Option A).

## 1. Workspace & compute

- [ ] Target Databricks workspace URL documented (`https://<workspace>.cloud.databricks.com`)
- [ ] DBR version confirmed (e.g. **15.4 LTS**) — required for `databricks-connect` pin
- [ ] Interactive cluster **or** serverless Spark compute provisioned for DQ workloads
- [ ] `cluster_id` recorded (format: `0123-456789-abcdef`)
- [ ] Cluster auto-termination policy acceptable for Connect session lifecycle
- [ ] Cluster node type sized for largest DQ tables (memory for `df.cache()`)

## 2. Credentials & permissions

Current connection model stores:

| Field | Present today | Required for Connect |
|-------|---------------|-------------------|
| `server_hostname` | Yes | Yes |
| `http_path` (SQL Warehouse) | Yes | Yes (still needed for QueryExpectations + Delta writes) |
| `access_token` | Yes | Yes |
| `cluster_id` | **No** | **Yes — new field** |

Token / service principal permissions:

- [ ] `CAN USE` on target cluster
- [ ] `CAN ATTACH TO` on target cluster
- [ ] Unity Catalog `USE CATALOG`, `USE SCHEMA`, `SELECT` on source tables
- [ ] Existing Delta `results.*` write permissions unchanged (SQL Warehouse path)

## 3. Network

- [ ] Backend host can reach Databricks control plane (`*.cloud.databricks.com`)
- [ ] Backend host can reach Spark driver endpoints (broader than SQL Warehouse HTTP path alone)
- [ ] Corporate firewall / VPN rules documented for dev (Windows) and production deploy targets
- [ ] TLS inspection proxies disabled or configured for Databricks endpoints

## 4. Runtime dependencies (backend)

- [ ] JVM installed on backend host (`java -version` ≥ 11)
- [ ] `databricks-connect==<match DBR>` added to `requirements.txt` (not started in Phase 1)
- [ ] `pyspark` version aligned with Connect package
- [ ] CI strategy: mock Spark session in unit tests; live Connect tests manual/staging only

## 5. Version matrix (example — confirm against your workspace)

| Workspace DBR | databricks-connect | pyspark |
|---------------|-------------------|---------|
| 15.4.x LTS | `databricks-connect>=15.4,<15.5` | Bundled with connect |

Run on cluster notebook: `spark.version` to confirm.

## 6. Validation steps (staging)

1. Install Connect locally: `pip install databricks-connect==<version>`
2. Configure: `databricks-connect configure --token ... --cluster-id ... --host ...`
3. Test: `python -c "from databricks.connect import DatabricksSession; spark = DatabricksSession.builder.getOrCreate(); print(spark.table('catalog.schema.table').count())"`
4. Confirm GE Spark validator smoke test (Phase 3 gate)

## 7. Dual-engine confirmation

After Connect is live:

| Workload | Engine |
|----------|--------|
| Standard GE rules (40 types) | Spark via Connect |
| QueryExpectations / parameterized SQL | SQL Warehouse (unchanged) |
| Delta persistence (results, config) | SQL Warehouse (unchanged) |
| Fallback when Connect fails | SQL (`DQ_SPARK_FALLBACK_SQL=true`) |

## 8. Sign-off

| Role | Name | Date | Approved |
|------|------|------|----------|
| Databricks platform admin | | | |
| Backend lead | | | |
| Security / network | | | |

**Phase 2 coding blocked until:** cluster_id available in staging connection + Connect smoke test passes.
