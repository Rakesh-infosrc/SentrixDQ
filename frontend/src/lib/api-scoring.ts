/**
 * API client for enterprise DQ scoring endpoints.
 * GET /tables/{datasource}/{table_name}/score/latest
 * GET /tables/{datasource}/{table_name}/score/history?days=7
 * GET /tables/{datasource}/{table_name}/rules/scores/latest
 */

import type { QueryClient } from "@tanstack/react-query";

import { apiFetch, apiGet, apiPostJson, tablesScheduleUrl } from "@/lib/api";

export type Datasource = "snowflake" | "databricks" | "bigquery";

export interface ScoreLatestResponse {
  table_score: number;
  metric_scores: Record<string, number>;
  severity_scores: Record<string, number>;
  total_active_rules?: number;
  total_weight?: number;
  last_execution_ts: string | null;
}

export interface ScoreHistoryPoint {
  date: string;
  table_score: number;
  high_score: number;
  med_score: number;
  low_score: number;
  failed_high_count?: number;
  failed_total_count?: number;
}

export interface ScoreHistoryResponse {
  series: ScoreHistoryPoint[];
  days: number;
}

export interface RuleScoreItem {
  rule_id: string;
  rule_name?: string | null;
  rule_score: number | null;
  status: string | null;
  severity: string | null;
  metric_group: string | null;
  last_execution_ts: string | null;
  expected_value: Record<string, unknown> | null;
  actual_value: Record<string, unknown> | null;
  explanation: string | null;
}

export interface RulesScoresLatestResponse {
  rules: RuleScoreItem[];
  execution_id: string;
  last_execution_ts: string;
}

export interface DashboardDataResponse {
  latest_score: ScoreLatestResponse | null;
  history: ScoreHistoryResponse;
  rules: RulesScoresLatestResponse;
}

export interface GlobalSummaryResponse {
  total_tables: number;
  total_rules: number;
  avg_dq_score: number;
  total_fail_count_24h: number;
  total_fail_count_7d?: number;
  total_anomalies_open: number;
}

export interface LineageResponse {
  upstream: any[];
  downstream: any[];
  is_cached: boolean;
  table_name: string;
}

export interface LineageRefreshResponse {
  status: string;
  refresh_mode: "pubsub" | "queued" | "inline" | "skipped";
  message_id?: string | null;
  message?: string;
  table_name?: string;
  datasource?: string;
}

export interface JobSpecResponse {
  job_name: string;
  schedule: string;
  timezone: string;
  target: {
    type: string;
    topic?: string;
    payload?: any;
  };
  description?: string;
}

export interface RuleTrendPoint {
  date: string;
  passed: number;
  failed: number;
}

/** Canonical `_meta` for snapshot-first dashboard widgets (aligned with backend contract). */
export type DashboardWidgetServingMeta = {
  read_mode: "snapshot" | "live";
  snapshot_version: number;
  snapshot_age_ms?: number | null;
  /** Snapshot document `updated_at` when `read_mode` is `snapshot`; empty on `live`. */
  updated_at: string;
  ttl_seconds: number;
  connection_scope_key: string;
};

export interface RuleTrendsResponse {
  series: RuleTrendPoint[];
  days: number;
  /** Present when served via ``GET /dashboard/rule-trends`` (snapshot-first widget path). */
  _meta?: DashboardWidgetServingMeta;
}

export interface SummaryItem {
  datasource: string;
  table_name: string;
  connection_id: string | null;
  latest_execution_id: string | null;
  latest_ts: string | null;
  latest_dq_score: number | null;
  fail_count_24h: number | null;
  last_failure_at?: string | null;
  minutes_since_failure?: number | null;
  rules_total?: number | null;
  anomaly_open_count: number | null;
  trend_7d: Array<{ date: string; dq_score: number }> | null;
  updated_at: string | null;
}

export interface FailureItem {
  execution_id: string;
  ts: string;
  datasource: string;
  table_name: string;
  connection_id: string | null;
  rule_id: string;
  status: string;
  expectation?: string;
  unexpected_count?: number;
  total_count?: number;
  explanation?: string;
  details?: Record<string, unknown>;
}

export interface KPIItem {
  id: string;
  name: string;
  category: string;
  description: string;
  status: "Impacted" | "Potentially Impacted" | "Healthy";
  priority: "Critical" | "High" | "Medium" | "Low";
  related_columns: string[];
  last_refreshed: string;
}

export interface DashboardImpactItem {
  id: string;
  name: string;
  url: string;
  connection_name: string;
  widgets_count: number;
  impact_level: "LOW" | "MEDIUM" | "HIGH";
  widgets: WidgetImpactItem[];
}

export interface WidgetImpactItem {
  id: string;
  title: string;
  type: string;
  sql?: string;
}

export interface BusinessImpactResponse {
  datasource: string;
  table_name: string;
  dashboard_count: number;
  widget_count: number;
  impact_score: number;
  critical_impact: boolean;
  dashboards: DashboardImpactItem[];
  downstream_tables: string[];
  summary: string;
  lineage_cached: boolean;
  extraction_status: string;
  progress?: {
    current: number;
    total: number | string;
    percent: number;
  };
}

export interface SummariesResponse {
  datasource: string;
  summaries: SummaryItem[];
}

export interface GovernanceAsset extends SummaryItem {
    risk_score: number | null;
    incident?: any;
    has_active_incident: boolean;
    total_incidents: number;
    status?: "MONITORED" | "NOT_MONITORED";
}

export interface GovernanceSummary {
    fail_count_1d: number;
    fail_count_7d: number;
    fail_count_30d: number;
    active_incidents_count: number;
    total_tables?: number;
    monitored_tables?: number;
}

export interface GovernanceResponse {
    assets: GovernanceAsset[];
    summary: GovernanceSummary;
    scope: {
        applied_connection_ids: string[];
    };
}

const tablesPath = (datasource: string, tableName: string) =>
  `/tables/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}`;

export function getGlobalSummary(connectionId?: string): Promise<GlobalSummaryResponse> {
  let url = "/dashboard/global-summary";
  if (connectionId && connectionId !== "all") {
    url += `?connection_id=${encodeURIComponent(connectionId)}`;
  }
  return apiGet<GlobalSummaryResponse>(url);
}

export function getDashboardInit(connectionIds?: string[], days = 7): Promise<any> {
    const params = new URLSearchParams();
    params.append("days", days.toString());
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach(id => params.append("connection_ids", id));
    }
    return apiGet<any>(`/dashboard/init?${params.toString()}`);
}

/** Serving-layer v1: instant bootstrap (RBAC + snapshot contract stub). No heavy fan-out. */
export function getDashboardShell(connectionIds?: string[]): Promise<DashboardShellResponse> {
    const params = new URLSearchParams();
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    const q = params.toString();
    return apiGet<DashboardShellResponse>(`/dashboard/shell${q ? `?${q}` : ""}`);
}

export type DashboardShellResponse = {
    snapshot_version: number;
    updated_at: string;
    sources_freshness: Record<string, string>;
    shell: {
        environment: string;
        username: string;
        is_super_admin: boolean;
        active_scope_connection_ids: string[] | null;
    };
    widgets: {
        governance: unknown;
        incidents: unknown;
        risk: unknown;
        trends: unknown;
        "kpi-context"?: { storage: string; lazy_materialize: boolean; ttl_seconds: number };
        "priority-assets"?: { storage: string; lazy_materialize: boolean; ttl_seconds: number };
        "rule-trends"?: { storage: string; lazy_materialize: boolean; ttl_seconds: number };
        "feed-failures"?: { storage: string; lazy_materialize: boolean; ttl_seconds: number };
    };
};

export type DashboardKpiContextResponse = {
    metrics: Record<string, unknown>;
    active_incidents_count: number;
    p1_p2_incidents: number;
    impacted_apps_count: number;
    breach_count: number;
    total_incidents_7d: number;
    dq_health: number;
    /** Serving-layer: snapshot vs live (added Phase 2 KPI widget). */
    _meta?: DashboardWidgetServingMeta;
};

export function getDashboardWidgetKpiContext(connectionIds?: string[]): Promise<DashboardKpiContextResponse> {
    const params = new URLSearchParams();
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    const q = params.toString();
    return apiGet<DashboardKpiContextResponse>(`/dashboard/widgets/kpi-context${q ? `?${q}` : ""}`);
}

export type DashboardPriorityAssetsResponse = {
    assets: Record<string, unknown>[];
    count: number;
    _meta?: DashboardWidgetServingMeta;
};

export function getDashboardWidgetPriorityAssets(
    connectionIds?: string[],
    limit = 10
): Promise<DashboardPriorityAssetsResponse> {
    const params = new URLSearchParams();
    params.append("limit", String(limit));
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    return apiGet<DashboardPriorityAssetsResponse>(`/dashboard/widgets/priority-assets?${params.toString()}`);
}

export type DashboardFeedFailuresResponse = {
    items: FailureItem[];
    _meta?: DashboardWidgetServingMeta;
};

export function getDashboardWidgetFeedFailures(
    connectionIds?: string[],
    limit = 50
): Promise<DashboardFeedFailuresResponse> {
    const params = new URLSearchParams();
    params.append("limit", String(limit));
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    return apiGet<DashboardFeedFailuresResponse>(`/dashboard/widgets/feed-failures?${params.toString()}`);
}

export function getDashboardWidgetRuleTrends(
    connectionIds: string[] | undefined,
    days: number
): Promise<RuleTrendsResponse> {
    const params = new URLSearchParams();
    params.append("days", String(Math.min(90, Math.max(1, days))));
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    return apiGet<RuleTrendsResponse>(`/dashboard/rule-trends?${params.toString()}`);
}

export function getGovernanceData(
    connectionIds?: string[],
    mode: "monitored" | "all" = "monitored",
    failureHours?: number,
): Promise<GovernanceResponse> {
    const params = new URLSearchParams();
    params.append("mode", mode);
    if (typeof failureHours === "number" && failureHours > 0) {
        params.append("failure_hours", String(Math.min(2160, Math.max(1, Math.round(failureHours)))));
    }
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach(id => params.append("connection_ids", id));
    }
    return apiGet<GovernanceResponse>(`/dashboard/governance?${params.toString()}`, 90000);
}

export function rebuildSummaries(connectionId: string): Promise<any> {
    return apiPostJson(`/dashboard/rebuild-summaries?connection_id=${encodeURIComponent(connectionId)}`, {});
}

export type GovernanceWarmAssetsResponse = {
    status: string;
    queued: number;
    mode: string;
    redis_enabled: boolean;
    max_concurrent?: number;
    message: string;
    assets: { datasource: string; table_name: string; connection_id?: string | null }[];
};

export function warmGovernanceAssets(
    connectionIds?: string[],
    mode: "monitored" | "all" = "monitored",
    limit = 200,
): Promise<GovernanceWarmAssetsResponse> {
    const params = new URLSearchParams();
    params.append("mode", mode);
    params.append("limit", String(limit));
    if (connectionIds && connectionIds.length > 0) {
        connectionIds.forEach((id) => params.append("connection_ids", id));
    }
    return apiPostJson<GovernanceWarmAssetsResponse>(`/dashboard/governance/warm-assets?${params.toString()}`, {});
}

export function runRuleManual(datasource: string, tableName: string, ruleId: string, connectionId?: string): Promise<any> {
    return apiPostJson(`/tables/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}/rules/run`, {
        rule_id: ruleId,
        connection_id: connectionId
    });
}

export function triggerTableExecution(datasource: string, tableName: string, connectionId: string): Promise<any> {
    return apiPostJson(`/execute/table`, {
        datasource,
        table_name: tableName,
        connection_id: connectionId,
        run_mode: "manual",
    });
}

export function getRecentFailures(limit = 20, connectionId?: string): Promise<{ limit: number; items: FailureItem[] }> {
  let url = `/results/latest_failures?limit=${limit}`;
  if (connectionId && connectionId !== "all") {
    url += `&connection_id=${encodeURIComponent(connectionId)}`;
  }
  return apiGet<{ limit: number; items: FailureItem[] }>(url);
}

export function getSummaries(
  datasource: Datasource | string,
  limit = 100,
  connectionId?: string
): Promise<SummariesResponse> {
  let url = `/dashboard/summaries/${datasource}?limit=${limit}`;
  if (connectionId) {
    url += `&connection_id=${encodeURIComponent(connectionId)}`;
  }
  return apiGet<SummariesResponse>(url);
}

function appendConnectionQuery(
  url: string,
  connectionId?: string | null
): string {
  if (!connectionId || connectionId === "all") return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}connection_id=${encodeURIComponent(connectionId)}`;
}

export function getTableScoreLatest(
  datasource: Datasource | string,
  tableName: string,
  connectionId?: string | null
): Promise<ScoreLatestResponse> {
  return apiGet<ScoreLatestResponse>(
    appendConnectionQuery(`${tablesPath(datasource, tableName)}/score/latest`, connectionId)
  );
}

export function getTableScoreHistory(
  datasource: Datasource | string,
  tableName: string,
  days = 7,
  connectionId?: string | null
): Promise<ScoreHistoryResponse> {
  return apiGet<ScoreHistoryResponse>(
    appendConnectionQuery(
      `${tablesPath(datasource, tableName)}/score/history?days=${days}`,
      connectionId
    )
  );
}

export function getRulesScoresLatest(
  datasource: Datasource | string,
  tableName: string,
  connectionId?: string | null
): Promise<RulesScoresLatestResponse> {
  return apiGet<RulesScoresLatestResponse>(
    appendConnectionQuery(
      `${tablesPath(datasource, tableName)}/rules/scores/latest`,
      connectionId
    )
  );
}

export function getDashboardData(
  datasource: Datasource | string,
  tableName: string,
  days = 7,
  connectionId?: string | null
): Promise<DashboardDataResponse> {
  return apiGet<DashboardDataResponse>(
    appendConnectionQuery(
      `${tablesPath(datasource, tableName)}/dashboard-data?days=${days}`,
      connectionId
    )
  );
}

export function getGlobalRuleTrends(days = 7, connectionId?: string): Promise<RuleTrendsResponse> {
  let url = `/dashboard/rule-trends?days=${days}`;
  if (connectionId && connectionId !== "all") {
    url += `&connection_id=${encodeURIComponent(connectionId)}`;
  }
  return apiGet<RuleTrendsResponse>(url);
}

export function getTableLineage(
  datasource: string,
  connectionId: string,
  tableName: string
): Promise<LineageResponse> {
  return apiGet<LineageResponse>(
    `/kpi/lineage?datasource=${datasource}&connection_id=${connectionId}&table_name=${encodeURIComponent(tableName)}`
  );
}

export function refreshTableLineage(
  datasource: string,
  tableName: string,
  connectionId?: string | null,
  wait = false,
): Promise<LineageRefreshResponse> {
  let url = `/lineage/refresh-table/${datasource}/${encodeURIComponent(tableName)}`;
  const params = new URLSearchParams();
  if (connectionId) params.set("connection_id", connectionId);
  if (wait) params.set("wait", "true");
  const q = params.toString();
  if (q) url += `?${q}`;
  return apiFetch<LineageRefreshResponse>(url, { method: "POST", timeoutMs: wait ? 300_000 : 30_000 });
}

/** Poll GET lineage after POST refresh until snapshot is materialized or timeout. */
export async function pollTableLineageUntilReady(
  datasource: string,
  connectionId: string,
  tableName: string,
  options?: { maxAttempts?: number; intervalMs?: number }
): Promise<LineageResponse> {
  const maxAttempts = options?.maxAttempts ?? 30;
  const intervalMs = options?.intervalMs ?? 2000;
  let last: LineageResponse | null = null;
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    last = await getTableLineage(datasource, connectionId, tableName);
    const hasLists =
      (last.upstream?.length ?? 0) > 0 || (last.downstream?.length ?? 0) > 0;
    if (last.is_cached || hasLists) {
      return last;
    }
    if (attempt < maxAttempts - 1) {
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
  }
  return last ?? getTableLineage(datasource, connectionId, tableName);
}

export function getJobSpec(
  datasource: string,
  tableName: string
): Promise<JobSpecResponse> {
  return apiGet<JobSpecResponse>(`/scheduler/jobspec/${datasource}/${encodeURIComponent(tableName)}`);
}

export function getExecutionRun(executionId: string): Promise<any> {
  return apiGet<any>(`/results/run/${executionId}`);
}

export function getFailedSamples(datasource: string, tableName: string, ruleId: string, executionId: string): Promise<any> {
    return apiGet<any>(
        `/tables/${datasource}/${encodeURIComponent(tableName)}/rules/${encodeURIComponent(ruleId)}/failed-samples?execution_id=${encodeURIComponent(executionId)}`
    );
}

export function getTableSchedule(datasource: string, tableName: string): Promise<any> {
    return apiGet<any>(tablesScheduleUrl(datasource, tableName));
}

export interface NodeStats {
    passed: number;
    failed: number;
    skipped: number;
    last_run: string;
}

export function getTableStats(datasource: string, tableName: string): Promise<NodeStats> {
    // This is a helper to get latest DQ stats for any table
    return apiGet<NodeStats>(`/tables/${datasource}/${encodeURIComponent(tableName)}/stats/latest`);
}

export function getBusinessImpact(datasource: string, tableName: string, connectionId?: string): Promise<BusinessImpactResponse> {
    let url = `/business/impact/${datasource}/${encodeURIComponent(tableName)}`;
    if (connectionId) {
        url += `?connection_id=${encodeURIComponent(connectionId)}`;
    }
    return apiGet<BusinessImpactResponse>(url);
}

export function refreshBusinessImpact(
    datasource: string,
    tableName: string,
    connectionId?: string | null,
): Promise<{ status: string; message: string }> {
    let url = `/business/impact/${datasource}/${encodeURIComponent(tableName)}/refresh`;
    if (connectionId) {
        url += `?connection_id=${encodeURIComponent(connectionId)}`;
    }
    return apiFetch<{ status: string; message: string }>(url, { method: "POST" });
}

/** Poll GET business impact while extraction_status is running. */
export async function pollBusinessImpactUntilReady(
    datasource: string,
    tableName: string,
    connectionId?: string | null,
    options?: { maxAttempts?: number; intervalMs?: number },
): Promise<BusinessImpactResponse> {
    const maxAttempts = options?.maxAttempts ?? 60;
    const intervalMs = options?.intervalMs ?? 3000;
    let last: BusinessImpactResponse | null = null;
    for (let attempt = 0; attempt < maxAttempts; attempt++) {
        last = await getBusinessImpact(datasource, tableName, connectionId || undefined);
        const status = (last.extraction_status || "").toLowerCase();
        if (status !== "running") {
            return last;
        }
        if (attempt < maxAttempts - 1) {
            await new Promise((resolve) => setTimeout(resolve, intervalMs));
        }
    }
    return last ?? getBusinessImpact(datasource, tableName, connectionId || undefined);
}

export function getKPIById(kpiId: string): Promise<KPIItem> {
    return apiGet<KPIItem>(`/business/kpis/${kpiId}`);
}

export interface AssetServingMeta {
    read_mode?: string;
    snapshot_version?: number;
    snapshot_age_ms?: number | null;
    ttl_seconds?: number;
    updated_at?: string;
    connection_scope_key?: string;
    endpoint?: string;
    stale_while_revalidate?: boolean;
    widget?: string;
}

export interface AssetSummaryResponse {
    datasource: string;
    table_name: string;
    failure_snapshot: {
        "1d": number;
        "7d": number;
        "15d": number;
        "30d": number;
    };
    failure_streak: number;
    config: any | null;
    history: any[];
    latest_stats: NodeStats;
    rule_wise_failures: any[];
    incident?: any;
    all_incidents: any[];
    explanation_summary: string;
    dq_score?: number;
    _meta?: AssetServingMeta;
}

export function getAssetSummary(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: { bypassSnapshot?: boolean; staleWhileRevalidate?: boolean },
): Promise<AssetSummaryResponse> {
    const params = new URLSearchParams();
    if (connectionId) params.set("connection_id", connectionId);
    if (opts?.bypassSnapshot) params.set("bypass_snapshot", "true");
    if (opts?.staleWhileRevalidate === false) params.set("stale_while_revalidate", "false");
    const q = params.toString();
    const suffix = q ? `?${q}` : "";
    return apiGet<AssetSummaryResponse>(
        `/dashboard/asset-summary/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

/** Phase 1 split drilldown: shared query prefix for invalidation (`["asset_drill", ds, conn, table]`). */
export function assetDrilldownQueryKey(
    datasource: string,
    tableName: string,
    connectionId: string | undefined,
    slice: "header" | "summary" | "rules" | "history" | "metrics" | "bundle",
) {
    return ["asset_drill", datasource.toLowerCase(), connectionId || "", tableName, slice] as const;
}

export type AssetDrillFetchOpts = {
    bypassSnapshot?: boolean;
    staleWhileRevalidate?: boolean;
};

function assetDrillQuerySuffix(connectionId?: string, opts?: AssetDrillFetchOpts): string {
    const params = new URLSearchParams();
    if (connectionId) params.set("connection_id", connectionId);
    if (opts?.bypassSnapshot) params.set("bypass_snapshot", "true");
    if (opts?.staleWhileRevalidate === false) params.set("stale_while_revalidate", "false");
    const q = params.toString();
    return q ? `?${q}` : "";
}

/** Lightweight sheet header (Phase 1). */
export interface AssetDrillHeaderResponse {
    datasource: string;
    table_name: string;
    failure_streak: number;
    dq_score?: number;
    explanation_summary: string;
    incident?: unknown;
    latest_stats: Partial<NodeStats>;
    _meta?: AssetServingMeta;
}

export interface AssetDrillSummaryResponse {
    datasource: string;
    table_name: string;
    failure_snapshot?: AssetSummaryResponse["failure_snapshot"];
    failure_streak?: number;
    latest_stats?: Partial<NodeStats>;
    explanation_summary?: string;
    dq_score?: number;
    _meta?: AssetServingMeta;
}

export interface AssetDrillRulesResponse {
    datasource: string;
    table_name: string;
    rule_wise_failures: unknown[];
    config: unknown;
    _meta?: AssetServingMeta;
}

export interface AssetDrillHistoryResponse {
    datasource: string;
    table_name: string;
    history: unknown[];
    _meta?: AssetServingMeta;
}

export interface AssetDrillMetricsResponse {
    datasource: string;
    table_name: string;
    failure_snapshot?: AssetSummaryResponse["failure_snapshot"];
    dq_score?: number;
    latest_stats?: Partial<NodeStats>;
    _meta?: AssetServingMeta;
}

export function getAssetDrillHeader(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillHeaderResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillHeaderResponse>(
        `/dashboard/asset-drill/header/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

export function getAssetDrillSummary(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillSummaryResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillSummaryResponse>(
        `/dashboard/asset-drill/summary/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

export function getAssetDrillRules(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillRulesResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillRulesResponse>(
        `/dashboard/asset-drill/rules/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

export function getAssetDrillHistory(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillHistoryResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillHistoryResponse>(
        `/dashboard/asset-drill/history/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

export interface AssetExecutionDetailsResponse {
    datasource: string;
    table_name: string;
    connection_id?: string | null;
    last_execution?: {
        execution_id?: string;
        execution_ts?: string;
        status?: string;
        total_rules?: number;
        passed_rules?: number;
        failed_rules?: number;
    } | null;
    dq_score?: number | null;
    failed_rules: Array<{
        rule_id?: string;
        status?: string;
        expectation?: string;
        column?: string;
        execution_ts?: string;
    }>;
    failed_rules_count: number;
    schedule: {
        enabled: boolean;
        frequency: string;
        time: string;
        timezone: string;
        cron_expression?: string | null;
        day_of_week?: string;
        updated_at?: string;
    };
    run_duration_ms?: number | null;
    failure_trend: Array<{ date: string; failed_count: number }>;
    execution_events_count: number;
}

export function getAssetExecutionDetails(
    datasource: string,
    tableName: string,
    connectionId?: string,
): Promise<AssetExecutionDetailsResponse> {
    const params = new URLSearchParams();
    if (connectionId) params.set("connection_id", connectionId);
    const q = params.toString();
    return apiGet<AssetExecutionDetailsResponse>(
        `/dashboard/asset-drill/execution/${datasource}/${encodeURIComponent(tableName)}${q ? `?${q}` : ""}`,
    );
}

export function getAssetDrillMetrics(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillMetricsResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillMetricsResponse>(
        `/dashboard/asset-drill/metrics/${datasource}/${encodeURIComponent(tableName)}${suffix}`,
    );
}

/** Phase 6: one HTTP round-trip for Summary / Rules / History drilldown slices. */
export interface AssetDrillBundleResponse {
    header: AssetDrillHeaderResponse;
    summary: AssetDrillSummaryResponse;
    rules: AssetDrillRulesResponse;
    history: AssetDrillHistoryResponse;
    metrics: AssetDrillMetricsResponse;
    execution?: AssetExecutionDetailsResponse;
    lineage_preview?: {
        upstream?: string[];
        downstream?: string[];
        is_cached?: boolean;
        freshness_status?: string;
    };
    _meta?: AssetServingMeta;
}

export function getAssetDrillBundle(
    datasource: string,
    tableName: string,
    connectionId?: string,
    opts?: AssetDrillFetchOpts,
): Promise<AssetDrillBundleResponse> {
    const suffix = assetDrillQuerySuffix(connectionId, opts);
    return apiGet<AssetDrillBundleResponse>(
        `/dashboard/assets/${datasource}/${encodeURIComponent(tableName)}/bundle${suffix}`,
    );
}

/** Seed per-slice React Query caches so tab switches do not refetch. */
export function hydrateAssetDrilldownCacheFromBundle(
    client: QueryClient,
    datasource: string,
    tableName: string,
    connectionId: string | undefined,
    bundle: AssetDrillBundleResponse,
    _staleTimeMs: number = ASSET_DRILL_PREFETCH_STALE_MS,
): void {
    const ds = datasource.toLowerCase();
    const slices: Array<["header" | "summary" | "rules" | "history" | "metrics", unknown]> = [
        ["header", bundle.header],
        ["summary", bundle.summary],
        ["rules", bundle.rules],
        ["history", bundle.history],
        ["metrics", bundle.metrics],
    ];
    for (const [slice, data] of slices) {
        client.setQueryData(assetDrilldownQueryKey(ds, tableName, connectionId, slice), data);
    }
    if (bundle.execution) {
        client.setQueryData(["asset_execution", ds, connectionId, tableName], bundle.execution);
    }
    if (bundle.lineage_preview) {
        client.setQueryData(["lineage_preview", ds, connectionId, tableName], bundle.lineage_preview);
    }
    client.setQueryData(assetDrilldownQueryKey(ds, tableName, connectionId, "bundle"), bundle);
}

const ASSET_DRILL_PREFETCH_STALE_MS = 120_000;
const ASSET_DRILL_PREFETCH_GC_MS = 30 * 60_000;

/** Prefetch drilldown bundle (hydrates slice caches) for hover / viewport / governance click. */
export function prefetchAssetDrilldownForRow(
    client: QueryClient,
    datasource: string,
    tableName: string,
    connectionId?: string,
): Promise<void> {
    const ds = datasource.toLowerCase();
    const base = { staleTime: ASSET_DRILL_PREFETCH_STALE_MS, gcTime: ASSET_DRILL_PREFETCH_GC_MS } as const;
    return client
        .prefetchQuery({
            queryKey: assetDrilldownQueryKey(ds, tableName, connectionId, "bundle"),
            queryFn: async () => {
                const bundle = await getAssetDrillBundle(ds, tableName, connectionId);
                hydrateAssetDrilldownCacheFromBundle(client, ds, tableName, connectionId, bundle);
                return bundle;
            },
            ...base,
        })
        .then(() => undefined);
}

export interface UpstreamPipelineResponse {
    found: boolean;
    label?: string;
    url?: string;
    type?: string;
    id?: string;
    job_id?: string;
    state?: string;
    statement_type?: string;
    project_id?: string;
    run_id?: string;
    event_time?: string;
    schedule?: string;
    timezone?: string;
    message?: string;
    notebook_id?: string;
    notebook_path?: string;
    downstream_pipelines?: any[];
}

export function getUpstreamPipeline(datasource: string, tableName: string, connectionId?: string): Promise<UpstreamPipelineResponse> {
    let url = `/business/pipeline/${datasource}/${encodeURIComponent(tableName)}`;
    if (connectionId) {
        url += `?connection_id=${encodeURIComponent(connectionId)}`;
    }
    return apiGet<UpstreamPipelineResponse>(url);
}
