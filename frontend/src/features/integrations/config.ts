import type { Datasource } from "@/lib/api-integrations-connections";

export type IntegrationSection = "warehouse";

export type BiDatasource = never;

export type ActiveDatasource = Datasource;

export const WAREHOUSE_DATASOURCES: Datasource[] = ["databricks"];

export const WAREHOUSE_TAB_LABELS: Record<Datasource, string> = {
  databricks: "Databricks",
  bigquery: "BigQuery",
  snowflake: "Snowflake",
  aws: "AWS",
};

export const BI_TOOLS: BiDatasource[] = [];

export const BI_TOOL_LABELS = {} as Record<string, string>;

export const BI_CREDENTIAL_FIELDS = {} as Record<
  string,
  { name: string; fields: Array<{ key: string; label: string; placeholder: string; type?: string; secret?: boolean }> }
>;

export function isBiDatasource(_ds: string): _ds is BiDatasource {
  return false;
}

export function isComingSoonBiTool(_ds: never): boolean {
  return false;
}
