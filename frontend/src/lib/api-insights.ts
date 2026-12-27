import { apiGet, apiPostJson } from "@/lib/api";
import type { SuggestedRule } from "@/features/suggest-rules/types";

export interface FreshnessReport {
  table_name: string;
  datasource: string;
  connection_id?: string | null;
  status: "FRESH" | "WARNING" | "STALE" | "UNKNOWN";
  max_age_hours: number;
  age_hours: number | null;
  last_updated_at: string | null;
  timestamp_column: string | null;
  signal_source: string;
  row_count?: number | null;
  size_bytes?: number | null;
  num_files?: number | null;
  sla_saved: boolean;
  message: string;
  note?: string | null;
}

export interface SchemaDriftTypeChange {
  column: string;
  baseline_type: string;
  current_type: string;
}

export interface SchemaDriftImpactedRule {
  rule_id: string;
  rule_name: string;
  expectation: string;
  enabled: boolean;
  missing_columns: string[];
}

export interface SchemaDriftReport {
  table_name: string;
  datasource: string;
  connection_id?: string | null;
  has_drift: boolean;
  severity: "NONE" | "MEDIUM" | "HIGH" | "CRITICAL";
  baseline_source: string;
  baseline_captured_at?: string | null;
  live_column_count: number;
  baseline_column_count: number;
  added_columns: string[];
  removed_columns: string[];
  type_changes: SchemaDriftTypeChange[];
  impacted_rules: SchemaDriftImpactedRule[];
  live_columns: string[];
  live_types: Record<string, string>;
  note?: string | null;
  baseline_saved?: boolean;
}

export interface TrendAnomalyItem {
  metric: string;
  timestamp_iso?: string;
  value: number;
  z_score?: number | null;
  severity: string;
  status: string;
  details?: Record<string, unknown>;
}

export interface TrendSummary {
  run_count: number;
  direction: "IMPROVING" | "STABLE" | "DEGRADING" | "INSUFFICIENT_DATA";
  latest_score: number | null;
  previous_score: number | null;
  delta_recent: number | null;
  moving_avg_7d: number | null;
  volatility_stdev: number;
  latest_failed_rules: number;
  open_anomalies_count: number;
  anomalies: TrendAnomalyItem[];
}

export interface LineageSummary {
  status: string;
  upstream_tables: string[];
  downstream_tables: string[];
  upstream_count: number;
  downstream_count: number;
  blast_radius: number;
  impact_level: "LOW" | "MEDIUM" | "HIGH";
  upstream_pipeline?: Record<string, unknown> | null;
  note?: string | null;
}

export interface AdvancedRecommendationItem {
  id: string;
  category: string;
  priority: string;
  title: string;
  detail: string;
  action: string;
}

export interface TableAdvancedInsightsResponse {
  table_name: string;
  datasource: string;
  connection_id?: string | null;
  evaluated_at: string;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  risk_reasons: string[];
  freshness: FreshnessReport;
  schema_drift: SchemaDriftReport;
  trends: TrendSummary;
  lineage: LineageSummary;
  recommendations: AdvancedRecommendationItem[];
  recommended_rules: SuggestedRule[];
}

export function getTableAdvancedInsights(params: {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  maxAgeHours?: number;
  timestampColumn?: string;
}): Promise<TableAdvancedInsightsResponse> {
  const qs = new URLSearchParams();
  if (params.connectionId) qs.set("connection_id", params.connectionId);
  if (params.maxAgeHours != null) qs.set("max_age_hours", String(params.maxAgeHours));
  if (params.timestampColumn) qs.set("timestamp_column", params.timestampColumn);
  const query = qs.toString();
  return apiGet<TableAdvancedInsightsResponse>(
    `/ai/insights/${params.datasource}/${encodeURIComponent(params.tableName)}${query ? `?${query}` : ""}`,
  );
}

export function checkOrSaveTableFreshness(params: {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  maxAgeHours: number;
  timestampColumn?: string;
  saveSla: boolean;
}): Promise<FreshnessReport> {
  return apiPostJson<FreshnessReport>(
    `/ai/freshness/${params.datasource}/${encodeURIComponent(params.tableName)}`,
    {
      connection_id: params.connectionId ?? undefined,
      max_age_hours: params.maxAgeHours,
      timestamp_column: params.timestampColumn || undefined,
      save_sla: params.saveSla,
    },
  );
}

export function captureTableSchemaBaseline(params: {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
}): Promise<SchemaDriftReport> {
  return apiPostJson<SchemaDriftReport>(
    `/ai/schema-drift/${params.datasource}/${encodeURIComponent(params.tableName)}`,
    {
      connection_id: params.connectionId ?? undefined,
      save_baseline: true,
    },
  );
}
