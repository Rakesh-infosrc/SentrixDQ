# DQ Demo Script

## Prerequisites

- Backend running on `http://localhost:8002`
- Frontend running on `http://localhost:8080`
- `PLATFORM=databricks` in `backend/.env`
- A Databricks workspace host, SQL warehouse HTTP path, and token ready for the connection flow

## Walkthrough

1. Open the UI at `http://localhost:8080`.
2. Go to Integrations.
3. Create a Databricks connection.
4. Save the Databricks connection credentials.
5. Optionally provide `s3_root` if the customer wants the DQ catalog to use external managed storage.
6. Confirm the backend provisions the DQ catalog, schemas, Delta tables, UC Volumes, and secret references.
7. Discover tables and select visible assets.
8. Configure a DQ rule.
9. Run the rule.
10. Open Dashboard and Results to show persisted Delta-backed outcomes.

## Talking Points

| Question | Answer |
|----------|--------|
| Where is metadata stored? | In Delta tables inside the provisioned Databricks DQ catalog. |
| Where are artifacts stored? | In Unity Catalog Volumes. |
| Where are credentials stored? | Per connection through the active Databricks-backed secret flow; `.env` does not contain workspace tokens. |
| What happens if `s3_root` is provided? | The provisioned DQ catalog uses that managed location. |
| What happens if `s3_root` is omitted? | Databricks uses the workspace/default managed storage. |

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Connection test fails | Verify host, HTTP path, token, warehouse status, and workspace permissions. |
| Provisioning fails | Verify Unity Catalog create catalog/schema/table/volume permissions. |
| Secret save fails | Verify Secret Scope permissions or pre-create an allowed scope. |
| Dashboard has no data | Run a DQ rule first and confirm result persistence completed. |
