# Databricks-Only Repository

This repository targets **Databricks Apps + Unity Catalog** only.

## Removed (legacy multi-cloud)

| Area | Removed |
|------|---------|
| GCP provider | `backend/app/providers/gcp/` |
| Firestore / BigQuery stores | `backend/app/services/gcp/` |
| GCP Pub/Sub workers | `backend/app/workers/` |
| BigQuery lineage extractors | `backend/app/services/lineage/extractors/bigquery_*` |
| Snowflake / BigQuery connectors | `integrations/snowflake.py`, `integrations/bigquery.py` |
| GCP requirements | `requirements-gcp.txt` |
| Snowflake Python deps | removed from `requirements-databricks.txt` |

## Runtime

- `PLATFORM=databricks` (required; other values raise at container init)
- Production: `deployment/app.yaml` profile (Delta-only, workflow scheduler, workspace identity)
- Dependencies: `pip install -r backend/requirements-databricks.txt`

## Frontend

- `INTEGRATION_DATASOURCES = ['databricks']` only
- `Datasource` type is `"databricks"` only

## Remaining GCP references

Some route handlers and lineage modules still mention `bigquery`/`gcp` in **dead branches** or comments. They are not loaded in the Databricks deployment path. Further cleanup can remove those API endpoints entirely.

## Validate

```bash
python deployment/validate_deployment.py --live
python backend/scripts/check_platform_boundaries.py
pytest backend/tests/test_platform_phase1.py backend/tests/test_platform_phase3.py
```
