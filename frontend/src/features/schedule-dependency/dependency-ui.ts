export type TableDatasourceKey = "databricks" | "snowflake" | "bigquery" | "aws";

export function dependencyProviderForTable(ds: TableDatasourceKey): string {
  if (ds === "bigquery") return "gcp";
  return ds;
}

export const VALIDATION_WINDOW_LABELS: Record<number, string> = {
  1: "1 Hour",
  6: "6 Hours",
  12: "12 Hours",
  24: "24 Hours",
  48: "48 Hours",
  72: "72 Hours",
};

export function formatDependencyProviderLabel(provider: string): string {
  const p = provider.toLowerCase();
  if (p === "databricks") return "Databricks";
  if (p === "aws") return "AWS";
  if (p === "gcp") return "GCP";
  if (p === "snowflake") return "Snowflake";
  return provider;
}

export function formatDependencyTypeLabel(type: string): string {
  const labels: Record<string, string> = {
    job: "Job",
    pipeline: "Pipeline",
    glue_job: "Glue Job",
    composer_dag: "Composer DAG",
    dataflow_job: "Dataflow Job",
    cloud_run_job: "Cloud Run Job",
    snowflake_task: "Snowflake Task",
    bigquery_job: "BigQuery Job",
  };
  return labels[type] ?? type;
}
