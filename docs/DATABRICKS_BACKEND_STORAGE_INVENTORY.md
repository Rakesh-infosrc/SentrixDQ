# Databricks Backend Storage Inventory

## Catalog Strategy

Each Databricks connection provisions a DQ catalog derived from the connection name and `DATABRICKS_DQ_CATALOG_PREFIX`.

If the connection includes `s3_root`, the catalog is created with that managed location. Otherwise Databricks uses the workspace/default managed storage.

## Schemas And Responsibilities

| Schema | Responsibility |
|--------|----------------|
| `control` | Users, sessions, connection metadata, connection scopes, secret references |
| `config` | Table configs, DQ rules, rule parameters, schedules |
| `catalog` | Asset inventory and discovered visible tables |
| `results` | Rule results, table run summaries, incidents, anomaly outputs |
| `snapshots` | Dashboard widgets, KPI context, lineage, drilldown, upstream health |
| `scheduler` | Delta-backed queue and scheduler metadata |
| `audit` | Audit log events |
| `artifacts` | UC Volumes for failed samples and execution artifacts |

## Credential Model

Databricks workspace host, SQL warehouse HTTP path, and token are saved per connection through the Integrations UI. The backend uses those credentials only for that connection's provisioning and validation flow.

`.env` contains only non-secret backend defaults such as catalog prefix, secret scope prefix, and workflow name.

## Runtime Flow

1. User creates a Databricks connection.
2. User saves that connection's credentials.
3. Backend validates the credentials and provisions the catalog.
4. Delta tables and UC Volumes are created inside that catalog.
5. DQ runs write results, snapshots, queue messages, and audit logs to those Databricks objects.
