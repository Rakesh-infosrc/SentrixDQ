import { apiGet, apiPostJson } from "@/lib/api";

export type CatalogReadMode = "inventory" | "legacy" | "inventory_with_legacy_fallback";

export type CatalogTableRow = {
  qualified_name: string;
  database?: string;
  schema?: string;
  table_name?: string;
  table_type?: string;
  owner?: string | null;
  source?: "inventory" | "config" | "both";
  is_active?: boolean;
  last_discovered_at?: string;
};

export type CatalogSummary = {
  datasource: string;
  connection_id: string;
  connection_name?: string | null;
  table_count: number;
  inventory_table_count?: number;
  last_discovered_at?: string | null;
  catalog_scan_status?: string;
  test_status?: string;
};

export type CatalogTablesResponse = {
  datasource: string;
  connection_id: string;
  tables: CatalogTableRow[];
  count: number;
  last_discovered_at?: string | null;
};

export type CatalogSettings = {
  catalog_read_mode: CatalogReadMode;
  catalog_stale_hours: number;
};

export function getCatalogSettings(): Promise<CatalogSettings> {
  return apiGet<CatalogSettings>("/catalog/settings");
}

export function getCatalogSummary(
  datasource: string,
  connectionId: string,
): Promise<CatalogSummary> {
  return apiGet<CatalogSummary>(
    `/catalog/connections/${encodeURIComponent(connectionId)}/summary?datasource=${encodeURIComponent(datasource)}`,
  );
}

export function getCatalogTables(
  datasource: string,
  connectionId: string,
  includeConfigured = true,
): Promise<CatalogTablesResponse> {
  const qs = new URLSearchParams({
    datasource,
    include_configured: String(includeConfigured),
  });
  return apiGet<CatalogTablesResponse>(
    `/catalog/connections/${encodeURIComponent(connectionId)}/tables?${qs.toString()}`,
  );
}

export function refreshCatalog(
  datasource: string,
  connectionId: string,
): Promise<{ message: string; status: string; scan_run_id?: string }> {
  return apiPostJson(
    `/catalog/connections/${encodeURIComponent(connectionId)}/refresh?datasource=${encodeURIComponent(datasource)}`,
    {},
  );
}

export function getCatalogScanRun(scanRunId: string): Promise<{
  scan_run_id: string;
  status: string;
  tables_upserted?: number;
  error_message?: string | null;
}> {
  return apiGet(`/catalog/scan-runs/${encodeURIComponent(scanRunId)}`);
}
