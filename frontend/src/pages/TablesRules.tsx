import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "@/hooks/use-toast";
import { formatDistanceToNow } from "date-fns";
import {
  ChevronDown, ChevronRight, Download, Pencil, Plus, RefreshCw, Trash2, Upload, Play, Calendar, BarChart3, AlertCircle, Lightbulb, Layers, Loader2, Timer,
  CheckCircle2, Circle, Database, Activity, Zap, Search, Check, X, ShieldAlert as LucideShieldAlert
} from "lucide-react";
import { Progress } from "@/components/ui/progress";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";

// Use a stable alias for ShieldAlert to avoid any potential shadowing issues
const ShieldAlert = LucideShieldAlert;
import { LineChart, Line, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from "recharts";
import type { RuleEditorResult } from "@/components/rules/RuleEditorModal";
import { OverviewTab } from "@/components/tables/OverviewTab";
import { triggerTableExecution } from "@/lib/api-scoring";
import { DownloadMicroIcon, RefreshMicroIcon } from "@/components/icons/CustomIcons";
import { useConnectionContext, type Datasource } from "@/contexts/ConnectionContext";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueries,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { buildDefaultDependencyFields } from "@/features/schedule-dependency/ScheduleDependencySection";

const RuleEditorModal = React.lazy(() =>
  import("@/components/rules/RuleEditorModal").then((m) => ({ default: m.RuleEditorModal })),
);
const HistoryTab = React.lazy(() =>
  import("@/components/history/HistoryTab").then((m) => ({ default: m.HistoryTab })),
);
const QuarantineActionsTab = React.lazy(() =>
  import("@/components/tables/QuarantineActionsTab").then((m) => ({ default: m.QuarantineActionsTab })),
);
const RowAnomaliesTab = React.lazy(() =>
  import("@/components/tables/RowAnomaliesTab").then((m) => ({ default: m.RowAnomaliesTab })),
);
const AdvancedInsightsTab = React.lazy(() =>
  import("@/components/tables/AdvancedInsightsTab").then((m) => ({ default: m.AdvancedInsightsTab })),
);
const SuggestRulesPanel = React.lazy(() =>
  import("@/features/suggest-rules").then((m) => ({ default: m.SuggestRulesPanel })),
);
const ScheduleDependencySection = React.lazy(() =>
  import("@/features/schedule-dependency/ScheduleDependencySection").then((m) => ({
    default: m.ScheduleDependencySection,
  })),
);

const TabLoadingFallback = (
  <div className="p-4 text-sm text-muted-foreground">Loading...</div>
);
import { buildDependencyIdentifier } from "@/features/schedule-dependency/dependency-field-config";
import type { ScheduleDependencyFields } from "@/features/schedule-dependency/types";
import {
  ApiError,
  apiDelete,
  apiGet,
  apiPatchJson,
  apiPostJson,
  apiPostJsonWithTimeout,
  apiPutJson,
  tablesExecutionSummaryUrl,
  tablesRuleFailedSamplesUrl,
  tablesRuleHistoryUrl,
  tablesScheduleUrl,
  tablesTrendUrl,
  tablesUpstreamHealthUrl,
  schedulerJobsUrl,
} from "@/lib/api";
import {
  ensureDynamicSqlMetaDefaults,
  extractMetaFromParams,
  mergeMetaIntoEditorParams,
} from "@/lib/dynamicRuleSqlMeta";
import { getVisibleTables, listConnections } from "@/lib/api-integrations-connections";
import {
  getCatalogSettings,
  getCatalogSummary,
  getCatalogTables,
  refreshCatalog,
  type CatalogSettings,
  type CatalogTablesResponse,
} from "@/lib/api-catalog";
import { useAuth } from "@/contexts/AuthContext";
import { isConnectionAllowed, isTableAllowed } from "@/lib/auth-utils";
import { DATABRICKS_ONLY_DEMO, DEFAULT_DATASOURCE, INTEGRATION_DATASOURCES } from "@/lib/demo-config";
import { displayRuleName, ruleSearchHaystack } from "@/lib/rule-display";
import { RuleExecutionMetrics } from "@/features/rules/RuleExecutionMetrics";
import { isSchemaDisplayMode } from "@/features/rules/ruleResultDisplay";

type DatasourceKey = "databricks" | "snowflake" | "bigquery" | "aws";

function isEnabledDatasource(ds: DatasourceKey): boolean {
  return (INTEGRATION_DATASOURCES as readonly string[]).includes(ds);
}

/** Sentinel for "no connection" in Radix Select (empty string is not allowed as SelectItem value). */
const CONNECTION_NONE = "__none__";

const CATALOG_TABLES_CACHE_KEY = "dq_catalog_tables_cache_v1";

function loadCatalogTablesCache(
  datasource: string,
  connectionId: string,
): CatalogTablesResponse | undefined {
  try {
    const raw = sessionStorage.getItem(CATALOG_TABLES_CACHE_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as Record<string, CatalogTablesResponse>;
    return parsed[`${datasource}:${connectionId}`];
  } catch {
    return undefined;
  }
}

function saveCatalogTablesCache(
  datasource: string,
  connectionId: string,
  data: CatalogTablesResponse,
) {
  try {
    const raw = sessionStorage.getItem(CATALOG_TABLES_CACHE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, CatalogTablesResponse>) : {};
    parsed[`${datasource}:${connectionId}`] = data;
    sessionStorage.setItem(CATALOG_TABLES_CACHE_KEY, JSON.stringify(parsed));
  } catch {
    /* ignore */
  }
}

function fetchCatalogTablesCached(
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
    VISIBLE_TABLES_TIMEOUT_MS,
  ).then((data) => {
    saveCatalogTablesCache(datasource, connectionId, data);
    return data;
  });
}

const VISIBLE_TABLES_CACHE_KEY = "dq_visible_tables_cache_v1";
/** Unity Catalog discovery can take 30–90s on wide scope; allow headroom beyond default 60s API timeout. */
const VISIBLE_TABLES_TIMEOUT_MS = 120_000;

const CONFIGURED_TABLES_CACHE_KEY = "dq_configured_tables_cache_v1";
/** Delta list_tables can take 50–90s on cold start; match visible-tables timeout budget. */
const CONFIGURED_TABLES_TIMEOUT_MS = 120_000;

const CATALOG_SETTINGS_CACHE_KEY = "dq_catalog_settings_cache_v1";

type ConfiguredTablesPayload = { datasource: string; tables: Array<{ table_name?: string; config_json?: Record<string, unknown> }> };

function loadConfiguredTablesCache(datasource: string): ConfiguredTablesPayload | undefined {
  try {
    const raw = sessionStorage.getItem(CONFIGURED_TABLES_CACHE_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as Record<string, ListTablesPayload>;
    return parsed[datasource];
  } catch {
    return undefined;
  }
}

function saveConfiguredTablesCache(datasource: string, data: ConfiguredTablesPayload) {
  try {
    const raw = sessionStorage.getItem(CONFIGURED_TABLES_CACHE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, ConfiguredTablesPayload>) : {};
    parsed[datasource] = data;
    sessionStorage.setItem(CONFIGURED_TABLES_CACHE_KEY, JSON.stringify(parsed));
  } catch {
    /* ignore */
  }
}

function fetchConfiguredTablesCached(datasource: string): Promise<ConfiguredTablesPayload> {
  return apiGet<ConfiguredTablesPayload>(`/tables/${datasource}/list`, CONFIGURED_TABLES_TIMEOUT_MS)
    .then((data) => {
      saveConfiguredTablesCache(datasource, data);
      return data;
    })
    .catch(() => {
      const cached = loadConfiguredTablesCache(datasource);
      if (cached) return cached;
      return { datasource, tables: [] };
    });
}

function loadCatalogSettingsCache(): CatalogSettings | undefined {
  try {
    const raw = sessionStorage.getItem(CATALOG_SETTINGS_CACHE_KEY);
    if (!raw) return undefined;
    return JSON.parse(raw) as CatalogSettings;
  } catch {
    return undefined;
  }
}

function saveCatalogSettingsCache(data: CatalogSettings) {
  try {
    sessionStorage.setItem(CATALOG_SETTINGS_CACHE_KEY, JSON.stringify(data));
  } catch {
    /* ignore */
  }
}

function fetchCatalogSettingsCached(): Promise<CatalogSettings> {
  return getCatalogSettings()
    .then((data) => {
      saveCatalogSettingsCache(data);
      return data;
    })
    .catch(() => {
      const cached = loadCatalogSettingsCache();
      if (cached) return cached;
      // Match backend .env.example default — never assume inventory when API is unreachable.
      return { catalog_read_mode: "legacy", catalog_stale_hours: 24 };
    });
}

type VisibleTablesPayload = Awaited<ReturnType<typeof getVisibleTables>>;

function loadVisibleTablesCache(datasource: string, connectionId: string): VisibleTablesPayload | undefined {
  try {
    const raw = sessionStorage.getItem(VISIBLE_TABLES_CACHE_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as Record<string, VisibleTablesPayload>;
    return parsed[`${datasource}:${connectionId}`];
  } catch {
    return undefined;
  }
}

function saveVisibleTablesCache(
  datasource: string,
  connectionId: string,
  data: VisibleTablesPayload,
) {
  try {
    const raw = sessionStorage.getItem(VISIBLE_TABLES_CACHE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, VisibleTablesPayload>) : {};
    parsed[`${datasource}:${connectionId}`] = data;
    sessionStorage.setItem(VISIBLE_TABLES_CACHE_KEY, JSON.stringify(parsed));
  } catch {
    /* ignore */
  }
}

function fetchVisibleTablesCached(datasource: string, connectionId: string): Promise<VisibleTablesPayload> {
  return getVisibleTables(datasource, connectionId, VISIBLE_TABLES_TIMEOUT_MS).then((data) => {
    saveVisibleTablesCache(datasource, connectionId, data);
    return data;
  });
}

/**
 * Lightweight React Query polling for tables with schedule enabled.
 * The APScheduler runs on the server without notifying the browser (unlike manual "Run now");
 * polling refreshes Last run / Status / trends / history without window.location.reload.
 */
const SCHEDULED_TABLE_POLL_MS = {
  executionSummary: 30_000,
  tableRules: 30_000,
  tableTrend: 60_000,
  runHistory: 30_000,
} as const;

const scheduledPollQueryOptions = {
  refetchIntervalInBackground: false,
  // Polling already refreshes on an interval; refetch on tab focus caused full UI reload storms.
  refetchOnWindowFocus: false,
} as const;

function scheduledPollInterval(intervalMs: number, active: boolean): number | false {
  return active ? intervalMs : false;
}

function normalizeRuleStatus(status: string | null | undefined): string | null {
  if (!status) return null;
  const s = String(status).toUpperCase().replace("RULESTATUS.", "").trim();
  if (s === "SUCCESS" || s === "PASSED") return "PASS";
  if (s === "FAILED") return "FAIL";
  return s;
}

/** Mark related queries stale after manual run; refetch summary in background. */
function invalidateTableExecutionQueries(
  qc: ReturnType<typeof useQueryClient>,
  params: {
    datasource: string;
    tableName: string;
    connectionId?: string | null;
    rulesConnectionId?: string | null;
  },
) {
  const { datasource, tableName, connectionId, rulesConnectionId } = params;
  const connIds = new Set<string>();
  if (connectionId) connIds.add(connectionId);
  if (rulesConnectionId) connIds.add(rulesConnectionId);
  connIds.add("");

  for (const cid of connIds) {
    qc.invalidateQueries({
      queryKey: ["table-trend", datasource, tableName, cid],
      refetchType: "none",
    });
    qc.invalidateQueries({
      queryKey: ["history", tableName, datasource, cid || undefined],
      refetchType: "active",
    });
  }
  qc.invalidateQueries({
    queryKey: ["execution-summary", datasource, tableName],
    refetchType: "active",
  });
  qc.invalidateQueries({ queryKey: ["rule-history"], refetchType: "none" });
}

/** Update rules list cache immediately after create/update/delete (no wait for Delta refetch). */
function patchRulesQueryCache(
  qc: ReturnType<typeof useQueryClient>,
  datasource: string,
  tableName: string,
  connectionId: string | null | undefined,
  patch: { mode: "add" | "update" | "delete"; rule?: BackendRule; ruleId?: string },
) {
  const key = ["table_rules", datasource, tableName, connectionId] as const;
  qc.setQueryData<ListRulesResp>(key, (prev) => {
    if (!prev) return prev;
    const rules = [...(prev.rules ?? [])];
    if (patch.mode === "add" && patch.rule) {
      const exists = rules.some((r) => r.rule_id === patch.rule?.rule_id);
      if (!exists) rules.push(patch.rule);
    } else if (patch.mode === "update" && patch.rule) {
      const idx = rules.findIndex((r) => r.rule_id === patch.rule?.rule_id);
      if (idx >= 0) rules[idx] = patch.rule;
    } else if (patch.mode === "delete" && patch.ruleId) {
      return { ...prev, rules: rules.filter((r) => r.rule_id !== patch.ruleId) };
    }
    return { ...prev, rules };
  });
}

/** Apply manual run result to React Query cache so Rules tab updates immediately. */
function applyManualRunToQueryCache(
  qc: ReturnType<typeof useQueryClient>,
  params: {
    datasource: string;
    tableName: string;
    connectionId?: string | null;
    rulesConnectionId?: string | null;
    ruleId: string;
    status?: string | null;
    executionTs?: string;
    executionId?: string;
  },
) {
  const {
    datasource,
    tableName,
    connectionId,
    rulesConnectionId,
    ruleId,
    status,
    executionTs,
    executionId,
  } = params;
  const normalizedStatus = normalizeRuleStatus(status) || null;
  const ts = executionTs || new Date().toISOString();

  qc.setQueriesData<ExecutionSummaryResp>(
    { queryKey: ["execution-summary", datasource, tableName] },
    (prev) => {
      const rules = [...(prev?.rules ?? [])];
      const idx = rules.findIndex((r) => r.rule_id === ruleId);
      const row: ExecutionSummaryRule = {
        rule_id: ruleId,
        status: normalizedStatus || null,
        execution_ts: ts,
        execution_id: executionId,
      };
      if (idx >= 0) {
        rules[idx] = { ...rules[idx], ...row };
      } else {
        rules.push(row);
      }
      return {
        datasource,
        table_name: tableName,
        rules,
        ...(prev ?? {}),
      };
    },
  );

  qc.setQueriesData<ListRulesResp>(
    { queryKey: ["table_rules", datasource, tableName] },
    (prev) => {
      if (!prev?.rules) return prev;
      return {
        ...prev,
        rules: prev.rules.map((rule) =>
          rule.rule_id === ruleId
            ? {
                ...rule,
                last_status: normalizedStatus,
                last_run: ts,
              }
            : rule,
        ),
      };
    },
  );

  const historyStatus =
    normalizedStatus === "PASS"
      ? "success"
      : normalizedStatus === "FAIL"
        ? "failed"
        : normalizedStatus === "SKIPPED"
          ? "skipped"
          : normalizedStatus === "ERROR"
            ? "failed"
            : "failed";
  const historyConnIds = new Set<string | undefined>();
  historyConnIds.add(connectionId ?? undefined);
  historyConnIds.add(rulesConnectionId ?? undefined);
  if (executionId) {
    for (const cid of historyConnIds) {
      qc.setQueryData<any[]>(["history", tableName, datasource, cid], (prev) => {
        const prior = prev ?? [];
        const without = prior.filter((e) => e.run_id !== executionId);
        return [
          {
            run_id: executionId,
            rule_id: ruleId,
            status: historyStatus,
            start_time: ts,
            duration_seconds: null,
            launch_type: "manual",
            run_as: "system",
          },
          ...without,
        ];
      });
    }
  }
}

const DS_LABEL: Record<DatasourceKey, string> = {
  databricks: "Databricks",
  snowflake: "Snowflake",
  bigquery: "BigQuery",
  aws: "AWS S3 / Glue",
};

type CatalogConnTarget = { ds: DatasourceKey; connectionId: string };

/** Poll connection summary until background catalog scan finishes. */
async function waitForCatalogScans(
  targets: CatalogConnTarget[],
  options?: { intervalMs?: number; maxAttempts?: number },
): Promise<"success" | "failed" | "timeout"> {
  if (!targets.length) return "success";
  const intervalMs = options?.intervalMs ?? 4000;
  const maxAttempts = options?.maxAttempts ?? 90;
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
    const summaries = await Promise.all(
      targets.map((t) =>
        getCatalogSummary(t.ds, t.connectionId).catch(() => null),
      ),
    );
    if (summaries.some((s) => s?.catalog_scan_status === "running")) {
      continue;
    }
    if (summaries.some((s) => s?.catalog_scan_status === "failed")) {
      return "failed";
    }
    return "success";
  }
  return "timeout";
}

type TableNode = {
  datasource: DatasourceKey;
  connectionId: string;
  connectionName: string;
  database: string;
  schema: string;
  tables: Array<{ name: string; fullName: string }>
};

function findTableNodeInTree(tableTree: TableNode[], fullName: string): TableNode | undefined {
  for (const node of tableTree) {
    if (node.tables.some((t) => t.fullName === fullName)) return node;
  }
  return undefined;
}

function urlTableSelectionKey(
  table: string | null,
  datasource: string | null,
  connectionId: string | null,
): string {
  return `${table ?? ""}\0${datasource ?? ""}\0${connectionId ?? ""}`;
}

type BackendRule = {
  rule_id?: string;
  rule_name?: string;
  rule_source?: string;
  expectation?: string;
  category?: string;
  column?: string;
  columns?: string[];
  kwargs?: Record<string, unknown>;
  severity?: string;
  weight?: number;
  enabled?: boolean;
  lifecycle_status?: "DRAFT" | "ACTIVE" | "DISABLED" | "DEPRECATED";
  version?: number;
  updated_at?: string | null;
  updated_by?: string | null;
  meta?: Record<string, unknown>;
  created_by?: string | null;
  /** When false, only the creator (or elevated role) may edit/toggle/delete; run may still be allowed. */
  is_editable?: boolean;
  last_run?: string;
  last_status?: string;
  last_unexpected_count?: number;
  last_total_count?: number;
  last_actual_value?: any;
  explanation?: string;
};

type GeCategory = RuleEditorResult["category"];

type Rule = {
  id: string;
  name: string;
  expectation: string;
  column: string;
  severity: "Low" | "Medium" | "High";
  enabled: boolean;
  category?: GeCategory;
  weight?: number;
  params?: Record<string, unknown>;
  raw: BackendRule;
};

const normalizeIsoTs = (ts: string): string => {
  if (ts.includes("T") && !ts.includes("Z") && !ts.includes("+") && !/[-+]\d{2}:\d{2}$/.test(ts)) {
    return `${ts}Z`;
  }
  return ts;
};

const formatLastRun = (ts: string | null | undefined): string => {
  if (!ts) return "N/A";
  try {
    const d = new Date(normalizeIsoTs(ts));
    if (isNaN(d.getTime())) return "N/A";
    return formatDistanceToNow(d, { addSuffix: true });
  } catch (e) {
    return "N/A";
  }
};

/** Prefer the newest timestamp between execution store and config ``last_run``. */
const resolveLastRunTs = (
  executionTs?: string | null,
  configLastRun?: string | null,
): string | undefined => {
  const candidates = [executionTs, configLastRun].filter((x): x is string => Boolean(x && String(x).trim()));
  if (!candidates.length) return undefined;
  let best = candidates[0];
  let bestMs = new Date(normalizeIsoTs(best)).getTime();
  for (const c of candidates.slice(1)) {
    const ms = new Date(normalizeIsoTs(c)).getTime();
    if (!Number.isNaN(ms) && (Number.isNaN(bestMs) || ms > bestMs)) {
      best = c;
      bestMs = ms;
    }
  }
  return best;
};

type ListTablesResp = {
  datasource: string;
  tables: Array<{
    table_name?: string | null;
    version?: number | null;
    updated_at?: string | null;
    config_json?: { connection_id?: string | null } | null;
  }>;
};

type ListRulesResp = {
  table_name: string;
  datasource: string;
  connection_id?: string | null;
  rules: BackendRule[];
};

interface ColumnMetadata {
  name: string;
  type: string;
  is_partition?: boolean;
  is_cluster?: boolean;
}

interface ColumnsResp {
  columns: string[];
  columns_details?: ColumnMetadata[];
  partition_cols?: string[];
  cluster_cols?: string[];
  error?: string;
  details?: string;
}

type DiscoverTablesResp = {
  datasource: string;
  schema_filter: string | null;
  tables: Array<{ table_name: string; schema: string; name: string }>;
  count: number;
};

type SyncTablesResp = DiscoverTablesResp & {
  configs_created?: number | null;
};

//Rule execution & scheduler API types
type ExecutionSummaryRule = {
  rule_id: string;
  rule_name?: string | null;
  status?: string | null;
  execution_ts?: string | null;
  execution_id?: string;
  unexpected_count?: number | null;
  message?: string;
  /** Backend stores error/exception/traceback here when status is ERROR */
  details?: Record<string, unknown> | null;
  explanation?: string | null;
};
type ExecutionSummaryResp = { datasource: string; table_name: string; rules: ExecutionSummaryRule[] };

type RuleHistoryTrendItem = { date: string | null; status: string; unexpected: number; actual_value?: unknown; execution_id?: string };
type RuleHistoryResp = { rule_id: string; datasource: string; table_name: string; days: number; trend: RuleHistoryTrendItem[] };

type FailedSamplesResp = {
  execution_id: string;
  rule_id: string;
  count: number;
  sample_failed_rows: Record<string, unknown>[];
  actual_value?: Record<string, unknown> | null;
  expected_value?: Record<string, unknown> | null;
  unexpected_count?: number | null;
  total_count?: number | null;
  execution_ts?: string | null;
};

export type TableTrendResp = {
  datasource: string;
  table_name: string;
  days: number;
  dq_score_trend: { date: string; dq_score: number }[];
  stats_trend?: { 
    date: string; 
    pass_count: number; 
    fail_count: number; 
    skip_count: number; 
    untracked_count: number;
    total_rules: number;
    dq_score: number;
  }[];
};

type ScheduleDependencyConfig = {
  enabled?: boolean;
  job_enabled?: boolean;
  job_id?: string;
  dependency_provider?: string;
  dependency_type?: string;
  dependency_identifier?: string;
  validation_window_hours?: number;
  composer_airflow_uri?: string;
  airflow_uri?: string;
  dataflow_region?: string;
  cloud_run_location?: string;
};

type UpstreamTableHealthRow = {
  table_name: string;
  failed: number;
  total: number;
  missing_run: boolean;
  last_run_ts?: string | null;
};

type UpstreamHealthResp = {
  target_table: string;
  datasource: string;
  connection_id?: string;
  upstream: UpstreamTableHealthRow[];
  lineage_empty: boolean;
  lineage_truncated?: boolean;
  upstream_max_shown?: number;
};

type ScheduleResp = {
  table_name?: string;
  datasource?: string;
  configured?: boolean;
  enabled?: boolean;
  frequency?: string;
  time?: string;
  timezone?: string;
  day_of_week?: string;
  cron_expression?: string | null;
  dependency_config?: ScheduleDependencyConfig | null;
  updated_at?: string | null;
};
type SchedulerJobsResp = { 
  jobs: { 
    job_id: string; 
    datasource: string; 
    table_name: string; 
    next_run_time: string | null;
    enabled: boolean;
    type?: 'dq' | 'anomaly';
    real_table_name?: string;
    connection_id?: string | null;
    frequency?: string;
    schedule_time?: string;
    timezone?: string;
    dependency_job?: boolean;
  }[]; 
  count: number;
  scheduler_enabled: boolean;
};

function scheduleDocumentSaved(data: ScheduleResp | null | undefined): boolean {
  if (!data) return false;
  const u = data.updated_at;
  return typeof u === "string" && !!u.trim();
}

function safeFormatDistanceToNow(iso: string | null | undefined): string | null {
  if (!iso || typeof iso !== "string") return null;
  try {
    const d = new Date(iso.includes("T") ? iso.replace(/Z$/, "+00:00") : iso);
    if (Number.isNaN(d.getTime())) return null;
    return formatDistanceToNow(d, { addSuffix: true });
  } catch {
    return null;
  }
}

function summarizeScheduleDependencies(dep: ScheduleDependencyConfig | null | undefined) {
  const d = dep ?? {};
  const identifier = String(d.dependency_identifier ?? d.job_id ?? "").trim();
  const jobActive = d.job_enabled !== false && !!identifier;
  return {
    jobActive,
    jobId: identifier || undefined,
    provider: d.dependency_provider,
    depType: d.dependency_type,
    windowHours: d.validation_window_hours ?? 24,
  };
}

function toUiSeverity(v: string): "Low" | "Medium" | "High" {
  const x = String(v ?? "").toUpperCase();
  if (x === "LOW") return "Low";
  if (x === "MEDIUM") return "Medium";
  return "High";
}

function toApiSeverity(v: "Low" | "Medium" | "High") {
  if (v === "Low") return "LOW";
  if (v === "Medium") return "MEDIUM";
  return "HIGH";
}

function isStringArray(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function errMsg(e: unknown) {
  if (e instanceof ApiError) {
    const details = e.details as any;
    if (details?.message && details?.errors) {
      const errs = Array.isArray(details.errors)
        ? details.errors.map((err: any) => `${err.loc?.join(".")}:${err.msg} `).join("; ")
        : "";
      return `${details.message} ${errs} `;
    }
    return e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

function ruleToUi(r: BackendRule): Rule {
  const columnSummary =
    (typeof r.column === "string" && r.column) || (Array.isArray(r.columns) && (r.columns as string[]).join(", ")) || "-";
  const params: Record<string, unknown> = { ...(r.kwargs ?? {}) };
  const legacyKwargsMeta = params["meta"];
  delete params["meta"];
  if (typeof r.column === "string") params.column = r.column;
  if (Array.isArray(r.columns)) params.columns = r.columns;
  mergeMetaIntoEditorParams(params, isRecord(r.meta) ? r.meta : undefined, legacyKwargsMeta);
  return {
    id: String(r.rule_id ?? ""),
    name: displayRuleName(r),
    expectation: String(r.expectation ?? ""),
    column: columnSummary,
    severity: toUiSeverity(r.severity),
    enabled: !!r.enabled,
    category: (r.category as unknown as GeCategory | undefined) ?? undefined,
    weight: typeof r.weight === "number" ? r.weight : undefined,
    params,
    raw: r,
  };
}

function editorResultToRuleConfig(
  result: RuleEditorResult,
  existingRuleId?: string,
  columnMetadata?: ColumnMetadata[],
) {
  const params: Record<string, unknown> = { ...(result.params ?? {}) };
  const column = typeof params["column"] === "string" ? (params["column"] as string) : undefined;
  const columns = isStringArray(params["columns"]) ? (params["columns"] as string[]) : undefined;
  if (column) delete params["column"];
  if (columns) delete params["columns"];

  let meta = extractMetaFromParams(params);
  const sqlText = typeof params["sql"] === "string" ? params["sql"] : undefined;
  meta = ensureDynamicSqlMetaDefaults(meta, result.ruleId, sqlText, columnMetadata);

  return {
    rule_id: existingRuleId ?? "",
    expectation: result.ruleId,
    category: result.category ?? undefined,
    column,
    columns,
    weight: result.weight ?? 1,
    enabled: !!result.enabled,
    lifecycle_status: result.lifecycle_status ?? "ACTIVE",
    kwargs: {
      ...params,
      scan_limit: result.scan_limit,
    },
    severity: toApiSeverity(result.severity),
    meta,
  };
}

const SCHEMA_ONLY_EXPECTATIONS = new Set([
  "expect_column_to_exist",
  "expect_table_column_count_to_be_between",
  "expect_table_column_count_to_equal",
]);

function isSchemaOnlyExpectation(expectation?: string | null, explanation?: string | null, details?: Record<string, unknown> | null): boolean {
  return isSchemaDisplayMode(expectation, details, explanation);
}

function formatRunDurationSeconds(result: {
  duration_seconds?: number | null;
  details?: Record<string, unknown>;
} | null): string | null {
  if (!result) return null;
  const top = result.duration_seconds;
  if (typeof top === "number" && Number.isFinite(top)) return `${top.toFixed(2)}s`;
  const details = result.details || {};
  const ms = details.execution_duration_ms;
  if (typeof ms === "number" && Number.isFinite(ms)) return `${(ms / 1000).toFixed(2)}s`;
  return null;
}

function getErrorTip(result: any) {
  if (!result || !result.error) return null;
  const errorMsg = String(result.error).toLowerCase();
  const details = JSON.stringify(result.details || {}).toLowerCase();

  const fullText = (errorMsg + " " + details).toLowerCase();

  if (fullText.includes("condition_parser unexpected value") || fullText.includes("condition_parser")) {
    return "It looks like the 'Row Condition' or 'Condition Parser' was passed as an empty string, which Great Expectations does not allow. I have updated the backend to clean this up, but you may want to ensure these fields are either valid or completely empty in the Rule Editor.";
  }
  if (fullText.includes("field required") && fullText.includes("column")) {
    return "This rule is missing a target column. Open the rule in the editor, select the column (e.g. PROGRAM_ID), save, and run again.";
  }
  if (fullText.includes("extra fields not permitted") && fullText.includes("columns")) {
    return "The rule passed 'columns' (plural) to Great Expectations, which expects a single 'column' parameter. Re-save the rule from the editor — the backend now normalizes this automatically.";
  }
  if (fullText.includes("extra fields not permitted")) {
    return "It looks like some parameters (like 'mostly') are not supported by this specific rule. I've updated the Rule Registry to prevent this for new rules, but you may need to check this rule's custom configuration.";
  }
  if (fullText.includes("metricresolutionerror")) {
    return "This often means the rule is being run on a column with an incompatible data type or the expectation is misconfigured (e.g., performing a value check on a column containing mixed types).";
  }
  if (fullText.includes("column") && fullText.includes("does not exist")) {
    return "The column name specified in the rule was not found in the table. Please verify the column name for typos or case-sensitivity.";
  }
  if (fullText.includes("connection") && fullText.includes("failed")) {
    return "The connection to the data source failed. Please check your integration settings and credentials in the Integrations tab.";
  }
  if (fullText.includes("table_or_view_not_found") || fullText.includes("object does not exist")) {
    return "The table path could not be resolved by Databricks/Snowflake. This usually means the Catalog or Schema name is spelling differently in this account, or the connection lacks permissions to see it. Verify the 3-part name (catalog.schema.table) in the Integrations tab.";
  }
  return "Review the technical details below. If the error is unclear, try validating the rule syntax or checking if the source table schema has changed.";
}

const CATALOG_TABS = ["overview", "rules", "suggest", "quarantine", "anomalies", "insights", "history", "execution", "add"] as const;

export default function TablesRules() {
  const {
    activeConnectionId,
    setActiveConnectionId,
    selectedTable,
    setSelectedTable,
    selectedDs: globalSelectedDs,
    setSelectedDs: setGlobalSelectedDs,
    connections,
    isLoading,
    refreshConnections
  } = useConnectionContext();

  const selectedDs = (globalSelectedDs as DatasourceKey) || DEFAULT_DATASOURCE;
  const setSelectedDs = React.useCallback(
    (ds: DatasourceKey) => setGlobalSelectedDs(ds),
    [setGlobalSelectedDs],
  );

  React.useEffect(() => {
    if (!isEnabledDatasource(selectedDs)) {
      setSelectedDs(DEFAULT_DATASOURCE);
    }
  }, [selectedDs, setSelectedDs]);

  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const onTablesRoute = location.pathname === "/tables";
  /** Tracks last applied `?table=` deep link so tree clicks are not overwritten on every render. */
  const appliedUrlTableKeyRef = React.useRef("");
  const appliedUrlTabKeyRef = React.useRef("");

  const [selectedConnectionId, setSelectedConnectionId] = React.useState<string | null>(null);
  const [activeTab, setActiveTab] = React.useState("overview");

  /** Deep link: datasource / connection / tab from URL (Applications → Catalog). */
  React.useEffect(() => {
    if (!onTablesRoute) return;
    const dsRaw = searchParams.get("datasource");
    const conn = searchParams.get("connection_id");
    const tab = searchParams.get("tab");
    const urlTable = searchParams.get("table");
    if (!dsRaw) return;
    const dk = dsRaw.toLowerCase();
    if (dk !== "snowflake" && dk !== "databricks" && dk !== "bigquery") return;
    setSelectedDs(dk as DatasourceKey);
    if (conn) {
      setActiveConnectionId(dk as Datasource, conn);
      setSelectedConnectionId(conn);
    }
    const tabNorm = tab === "ai" ? "suggest" : tab;
    if (tabNorm && (CATALOG_TABS as readonly string[]).includes(tabNorm)) {
      const tabKey = `${urlTableSelectionKey(urlTable, dsRaw, conn)}\0${tabNorm}`;
      if (appliedUrlTabKeyRef.current !== tabKey) {
        appliedUrlTabKeyRef.current = tabKey;
        setActiveTab(tabNorm);
      }
    }
  }, [searchParams, setSelectedDs, setActiveConnectionId, onTablesRoute]);

  const handleCatalogTabChange = React.useCallback(
    (value: string) => {
      setActiveTab(value);
      if (window.location.pathname !== "/tables") return;
      const next = new URLSearchParams(searchParams);
      next.set("tab", value);
      setSearchParams(next, { replace: true });
      appliedUrlTabKeyRef.current = `${urlTableSelectionKey(
        next.get("table"),
        next.get("datasource"),
        next.get("connection_id"),
      )}\0${value}`;
    },
    [searchParams, setSearchParams],
  );

  const [search, setSearch] = React.useState("");
  const [rulesSearch, setRulesSearch] = React.useState("");
  const [filterDs, setFilterDs] = React.useState<DatasourceKey | "all">(
    DATABRICKS_ONLY_DEMO ? DEFAULT_DATASOURCE : "all",
  );
  const [expandedRules, setExpandedRules] = React.useState<Record<string, boolean>>({});

  const [editorOpen, setEditorOpen] = React.useState(false);
  const [editorMode, setEditorMode] = React.useState<"create" | "edit">("create");
  const [editingRule, setEditingRule] = React.useState<Rule | null>(null);

  const [editorInitialTab, setEditorInitialTab] = React.useState<"form" | "import">("form");
  const [editorImportSeed, setEditorImportSeed] = React.useState<{
    text: string;
    format: "yaml" | "json";
  } | null>(null);

  const [runRuleResult, setRunRuleResult] = React.useState<{
    success: boolean;
    expectation: string;
    result: any;
    error: string | null;
    details: Record<string, unknown>;
    status?: string | null;
    explanation?: string | null;
    duration_seconds?: number | null;
    execution_ts?: string | null;
  } | null>(null);
  const [runRuleDialogOpen, setRunRuleDialogOpen] = React.useState(false);

  const [ruleHistoryOpen, setRuleHistoryOpen] = React.useState(false);
  const [ruleHistoryRuleId, setRuleHistoryRuleId] = React.useState<string | null>(null);
  const [failedSamplesOpen, setFailedSamplesOpen] = React.useState(false);
  const [failedSamplesRuleId, setFailedSamplesRuleId] = React.useState<string | null>(null);
  const [failedSamplesExecutionId, setFailedSamplesExecutionId] = React.useState<string | null>(null);
  const [errorDetailsRuleId, setErrorDetailsRuleId] = React.useState<string | null>(null);
  const [schedulerJobsOpen, setSchedulerJobsOpen] = React.useState(false);
  const [executionTabRuleId, setExecutionTabRuleId] = React.useState<string>("");

  //Track rule running progress
  const [runningStartTime, setRunningStartTime] = React.useState<number | null>(null);
  const [runningRuleId, setRunningRuleId] = React.useState<string | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = React.useState(0);

  const qc = useQueryClient();
  const { user, isSuperAdmin } = useAuth();

  const selectedCount = React.useMemo(() =>
    Object.values(activeConnectionId).reduce((acc, ids) => acc + (ids?.length || 0), 0)
    , [activeConnectionId]);

  const dbrConnections = React.useMemo(() => connections.filter(c => c.datasource.toLowerCase() === "databricks"), [connections]);
  const snowConnections = React.useMemo(() => connections.filter(c => c.datasource.toLowerCase() === "snowflake"), [connections]);
  const bqConnections = React.useMemo(() => connections.filter(c => c.datasource.toLowerCase() === "bigquery"), [connections]);


  //Get current connection names for display labels
  const activeSnowName = snowConnections.find((c) => activeConnectionId?.snowflake?.includes(c.id))?.connection_name;
  const activeDbrName = dbrConnections.find((c) => activeConnectionId?.databricks?.includes(c.id))?.connection_name;
  const activeBqName = bqConnections.find((c) => activeConnectionId?.bigquery?.includes(c.id))?.connection_name;

  const catalogSettingsQuery = useQuery({
    queryKey: ["catalog-settings"],
    queryFn: fetchCatalogSettingsCached,
    staleTime: 600_000,
    gcTime: 1200_000,
    placeholderData: () => loadCatalogSettingsCache(),
  });
  const catalogReadMode =
    catalogSettingsQuery.data?.catalog_read_mode ??
    loadCatalogSettingsCache()?.catalog_read_mode ??
    "legacy";
  /** Mode is always known from API, cache, or legacy default — do not block the table tree. */
  const catalogSettingsReady = true;
  const catalogSettingsFetched =
    catalogSettingsQuery.isFetched || catalogSettingsQuery.isError;
  const useInventoryBrowse =
    catalogSettingsFetched && catalogReadMode !== "legacy";
  const useLegacyFallback =
    catalogSettingsFetched && catalogReadMode === "inventory_with_legacy_fallback";

  const bqTables = useQuery({
    queryKey: ["tables_list", "bigquery"],
    queryFn: () => fetchConfiguredTablesCached("bigquery"),
    staleTime: 600_000,
    gcTime: 1200_000,
    placeholderData: () => loadConfiguredTablesCache("bigquery"),
    enabled: isEnabledDatasource("bigquery"),
  });
  const snowTables = useQuery({
    queryKey: ["tables_list", "snowflake"],
    queryFn: () => fetchConfiguredTablesCached("snowflake"),
    staleTime: 600_000,
    gcTime: 1200_000,
    placeholderData: () => loadConfiguredTablesCache("snowflake"),
    enabled: isEnabledDatasource("snowflake"),
  });
  const dbrTables = useQuery({
    queryKey: ["tables_list", "databricks"],
    queryFn: () => fetchConfiguredTablesCached("databricks"),
    staleTime: 600_000,
    gcTime: 1200_000,
    placeholderData: () => loadConfiguredTablesCache("databricks"),
    enabled: true,
  });

  const rbacScope = React.useMemo(
    () => ({
      allowedDatasources: user?.allowedDatasources || [],
      allowedConnections: user?.allowedConnections || [],
      allowedTables: user?.allowedTables || [],
    }),
    [user?.allowedDatasources, user?.allowedConnections, user?.allowedTables],
  );

  const catalogSnow = useQueries({
    queries: isEnabledDatasource("snowflake")
      ? (activeConnectionId?.snowflake ?? []).map((id) => {
      const connName = snowConnections.find((c) => c.id === id)?.connection_name || id;
      return {
        queryKey: ["catalog_tables", "snowflake", id],
        queryFn: () => fetchCatalogTablesCached("snowflake", id, true),
        staleTime: 300_000,
        gcTime: 600_000,
        refetchOnWindowFocus: false,
        placeholderData: () => loadCatalogTablesCache("snowflake", id),
        enabled:
          useInventoryBrowse &&
          !!id &&
          isConnectionAllowed(rbacScope, "snowflake", connName, id, isSuperAdmin),
      };
    })
      : [],
  });
  const catalogBq = useQueries({
    queries: isEnabledDatasource("bigquery")
      ? (activeConnectionId?.bigquery ?? []).map((id) => {
      const connName = bqConnections.find((c) => c.id === id)?.connection_name || id;
      return {
        queryKey: ["catalog_tables", "bigquery", id],
        queryFn: () => fetchCatalogTablesCached("bigquery", id, true),
        staleTime: 300_000,
        gcTime: 600_000,
        refetchOnWindowFocus: false,
        placeholderData: () => loadCatalogTablesCache("bigquery", id),
        enabled:
          useInventoryBrowse &&
          !!id &&
          isConnectionAllowed(rbacScope, "bigquery", connName, id, isSuperAdmin),
      };
    })
      : [],
  });
  const catalogDbr = useQueries({
    queries: (activeConnectionId?.databricks ?? []).map((id) => {
      const connName = dbrConnections.find((c) => c.id === id)?.connection_name || id;
      return {
        queryKey: ["catalog_tables", "databricks", id],
        queryFn: () => fetchCatalogTablesCached("databricks", id, true),
        staleTime: 300_000,
        gcTime: 600_000,
        refetchOnWindowFocus: false,
        placeholderData: () => loadCatalogTablesCache("databricks", id),
        enabled:
          useInventoryBrowse &&
          !!id &&
          isConnectionAllowed(rbacScope, "databricks", connName, id, isSuperAdmin),
      };
    }),
  });

  const catalogHasRows =
    catalogSnow.some((q) => (q.data?.count ?? 0) > 0) ||
    catalogDbr.some((q) => (q.data?.count ?? 0) > 0) ||
    catalogBq.some((q) => (q.data?.count ?? 0) > 0);

  const catalogQueriesSettled =
    catalogSnow.every((q) => !q.isLoading) &&
    catalogDbr.every((q) => !q.isLoading) &&
    catalogBq.every((q) => !q.isLoading);

  const useVisibleFallback =
    useLegacyFallback && useInventoryBrowse && !catalogHasRows && catalogQueriesSettled;

  const visibleFallbackEnabled =
    catalogSettingsReady && (!useInventoryBrowse || useVisibleFallback);

  // Legacy live discovery (only when not using inventory browse, or empty inventory fallback)
  const visibleSnow = useQueries({
    queries: isEnabledDatasource("snowflake")
      ? (activeConnectionId?.snowflake ?? []).map((id) => ({
      queryKey: ["visible_tables", "snowflake", id],
      queryFn: () => fetchVisibleTablesCached("snowflake", id),
      staleTime: 300_000,
      gcTime: 600_000,
      refetchOnWindowFocus: false,
      placeholderData: () => loadVisibleTablesCache("snowflake", id),
      enabled: visibleFallbackEnabled,
    }))
      : [],
  });
  const visibleBq = useQueries({
    queries: isEnabledDatasource("bigquery")
      ? (activeConnectionId?.bigquery ?? []).map((id) => ({
      queryKey: ["visible_tables", "bigquery", id],
      queryFn: () => fetchVisibleTablesCached("bigquery", id),
      staleTime: 300_000,
      gcTime: 600_000,
      refetchOnWindowFocus: false,
      placeholderData: () => loadVisibleTablesCache("bigquery", id),
      enabled: visibleFallbackEnabled,
    }))
      : [],
  });
  const visibleDbr = useQueries({
    queries: (activeConnectionId?.databricks ?? []).map((id) => ({
      queryKey: ["visible_tables", "databricks", id],
      queryFn: () => fetchVisibleTablesCached("databricks", id),
      staleTime: 300_000,
      gcTime: 600_000,
      refetchOnWindowFocus: false,
      placeholderData: () => loadVisibleTablesCache("databricks", id),
      enabled: visibleFallbackEnabled,
    })),
  });

  //Manual sync/discovery - user clicks "Sync Tables" button to discover
  const [isAutoDiscovering, setIsAutoDiscovering] = React.useState(false);
  const [catalogRefreshing, setCatalogRefreshing] = React.useState(false);
  const [catalogScanPhase, setCatalogScanPhase] = React.useState<
    "idle" | "running" | "success" | "failed" | "timeout"
  >("idle");

  const catalogSummaryQuery = useQuery({
    queryKey: ["catalog-summary", selectedDs, selectedConnectionId],
    queryFn: () =>
      getCatalogSummary(selectedDs as DatasourceKey, selectedConnectionId!),
    enabled:
      useInventoryBrowse &&
      !!selectedDs &&
      !!selectedConnectionId &&
      (selectedDs === "snowflake" || selectedDs === "databricks" || selectedDs === "bigquery"),
    staleTime: 30_000,
    refetchInterval:
      catalogScanPhase === "running" || catalogRefreshing ? 4000 : false,
  });

  const warehouseDiscoveryFetching =
    visibleSnow.some((q) => q.isFetching) ||
    visibleDbr.some((q) => q.isFetching) ||
    visibleBq.some((q) => q.isFetching) ||
    catalogSnow.some((q) => q.isFetching) ||
    catalogDbr.some((q) => q.isFetching) ||
    catalogBq.some((q) => q.isFetching);

  const hasConfiguredTableRows =
    (snowTables.data?.tables?.length ?? 0) > 0 ||
    (dbrTables.data?.tables?.length ?? 0) > 0 ||
    (bqTables.data?.tables?.length ?? 0) > 0;

  const hasDiscoveredTableRows =
    visibleSnow.some((q) => (q.data?.tables?.length ?? 0) > 0) ||
    visibleDbr.some((q) => (q.data?.tables?.length ?? 0) > 0) ||
    visibleBq.some((q) => (q.data?.tables?.length ?? 0) > 0) ||
    catalogSnow.some((q) => (q.data?.count ?? 0) > 0) ||
    catalogDbr.some((q) => (q.data?.count ?? 0) > 0) ||
    catalogBq.some((q) => (q.data?.count ?? 0) > 0);

  const tablesLoading =
    isAutoDiscovering ||
    catalogRefreshing ||
    catalogScanPhase === "running" ||
    (useVisibleFallback &&
      (visibleSnow.some((q) => q.isLoading) ||
        visibleDbr.some((q) => q.isLoading) ||
        visibleBq.some((q) => q.isLoading))) ||
    (useInventoryBrowse && !useVisibleFallback
      ? !hasConfiguredTableRows &&
        (catalogSnow.some((q) => q.isLoading) ||
          catalogDbr.some((q) => q.isLoading) ||
          catalogBq.some((q) => q.isLoading))
      : !hasConfiguredTableRows &&
        !hasDiscoveredTableRows &&
        (snowTables.isLoading ||
          dbrTables.isLoading ||
          bqTables.isLoading ||
          visibleSnow.some((q) => q.isLoading) ||
          visibleDbr.some((q) => q.isLoading) ||
          visibleBq.some((q) => q.isLoading)));

  const tableTree: TableNode[] = React.useMemo(() => {
    const items: Array<{ ds: DatasourceKey; connId: string; connName: string; table_name: string }> = [];

    const scope = rbacScope;

    const visibleRowFqn = (t: { table_name?: string | null; name?: string | null }) =>
      String(t.table_name || t.name || "").trim();

    const isTableInConnScope = (
      conn: (typeof snowConnections)[number] | undefined,
      tableFqn: string,
    ): boolean => {
      if (!conn || conn.scope_enabled === false) return true;
      const dbs = (conn.allowed_databases || []).map((d) => String(d).trim().toLowerCase()).filter(Boolean);
      const schs = (conn.allowed_schemas || []).map((s) => String(s).trim().toLowerCase()).filter(Boolean);
      const tbls = (conn.allowed_tables || []).map((t) => String(t).trim().toLowerCase()).filter(Boolean);
      if (!dbs.length && !schs.length && !tbls.length) {
        return conn.id !== "workspace-native";
      }
      const fqn = tableFqn.trim().toLowerCase();
      const parts = fqn.split(".");
      const db = parts[0] || "";
      const sch = parts.length >= 2 ? `${parts[0]}.${parts[1]}` : "";
      const leafSch = parts.length >= 2 ? parts[1] : "";
      if (dbs.includes(db)) return true;
      if (schs.includes(sch) || (leafSch && schs.includes(leafSch))) return true;
      if (tbls.includes(fqn)) return true;
      return false;
    };

    const pushCatalogRows = (
      ds: DatasourceKey,
      queries: Array<{ data?: CatalogTablesResponse }>,
      activeIds: string[] | undefined,
      conns: typeof snowConnections,
    ) => {
      queries.forEach((q, idx) => {
        const connId = activeIds?.[idx];
        if (!connId || !q.data?.tables) return;
        const connObj = conns.find((c) => c.id === connId);
        const connName = connObj?.connection_name || connId;
        q.data.tables.forEach((t) => {
          const fqn = String(t.qualified_name || "").trim();
          if (
            fqn &&
            isTableInConnScope(connObj, fqn) &&
            isTableAllowed(scope, ds, connName, fqn, connId, isSuperAdmin)
          ) {
            items.push({ ds, connId, connName, table_name: fqn });
          }
        });
      });
    };

    if (useInventoryBrowse && !useVisibleFallback) {
      pushCatalogRows("snowflake", catalogSnow, activeConnectionId?.snowflake, snowConnections);
      pushCatalogRows("databricks", catalogDbr, activeConnectionId?.databricks, dbrConnections);
      pushCatalogRows("bigquery", catalogBq, activeConnectionId?.bigquery, bqConnections);
    } else {
      //Snowflake
      visibleSnow.forEach((q, idx) => {
        const connId = activeConnectionId?.snowflake?.[idx];
        if (!connId || !q.data?.tables) return;
        const connObj = snowConnections.find(c => c.id === connId);
        const connName = connObj?.connection_name || connId;
        q.data.tables.forEach(t => {
          const fqn = visibleRowFqn(t);
          if (fqn && isTableInConnScope(connObj, fqn) && isTableAllowed(scope, "snowflake", connName, fqn, connId, isSuperAdmin)) {
            items.push({ ds: "snowflake", connId, connName, table_name: fqn });
          }
        });
      });

      //Databricks
      visibleDbr.forEach((q, idx) => {
        const connId = activeConnectionId?.databricks?.[idx];
        if (!connId || !q.data?.tables) return;
        const connObj = dbrConnections.find(c => c.id === connId);
        const connName = connObj?.connection_name || connId;
        q.data.tables.forEach(t => {
          const fqn = visibleRowFqn(t);
          if (fqn && isTableInConnScope(connObj, fqn) && isTableAllowed(scope, "databricks", connName, fqn, connId, isSuperAdmin)) {
            items.push({ ds: "databricks", connId, connName, table_name: fqn });
          }
        });
      });

      //BigQuery
      visibleBq.forEach((q, idx) => {
        const connId = activeConnectionId?.bigquery?.[idx];
        if (!connId || !q.data?.tables) return;
        const connObj = bqConnections.find(c => c.id === connId);
        const connName = connObj?.connection_name || connId;
        q.data.tables.forEach(t => {
          const fqn = visibleRowFqn(t);
          if (fqn && isTableInConnScope(connObj, fqn) && isTableAllowed(scope, "bigquery", connName, fqn, connId, isSuperAdmin)) {
            items.push({ ds: "bigquery", connId, connName, table_name: fqn });
          }
        });
      });
    }

    // Tables with stored configs (after Sync) — filter strictly by connection scope & RBAC
    const mergeStoredForDs = (
      ds: DatasourceKey,
      activeIds: string[] | undefined,
      conns: typeof snowConnections,
      rows: ListTablesResp["tables"] | undefined,
    ) => {
      if (!activeIds?.length || !rows?.length) return;
      for (const connId of activeIds) {
        const connObj = conns.find((c) => c.id === connId);
        const connName = connObj?.connection_name || connId;
        for (const row of rows) {
          const tname = String(row.table_name || "").trim();
          if (!tname) continue;
          const cidRaw = row.config_json?.connection_id;
          const cidStr = typeof cidRaw === "string" && cidRaw ? cidRaw : "";
          if (cidStr) {
            if (cidStr !== connId) continue;
          } else if (activeIds.length !== 1 || activeIds[0] !== connId) {
            continue;
          }
          if (!isTableInConnScope(connObj, tname)) continue;
          if (!isTableAllowed(scope, ds, connName, tname, connId, isSuperAdmin)) continue;
          items.push({ ds, connId, connName, table_name: tname });
        }
      }
    };

    // Always merge Delta-configured tables so the sidebar stays populated even when
    // inventory browse is empty or live discovery is still running.
    mergeStoredForDs("snowflake", activeConnectionId?.snowflake, snowConnections, snowTables.data?.tables);
    mergeStoredForDs("databricks", activeConnectionId?.databricks, dbrConnections, dbrTables.data?.tables);
    mergeStoredForDs("bigquery", activeConnectionId?.bigquery, bqConnections, bqTables.data?.tables);

    const seenKeys = new Set<string>();
    const uniqueItems = items.filter((it) => {
      const k = `${it.ds}\0${it.connId}\0${it.table_name}`;
      if (seenKeys.has(k)) return false;
      seenKeys.add(k);
      return true;
    });

    //Build three-level hierarchy:database -> schema -> tables
    const dbMap = new Map<string, Map<string, TableNode>>();

    for (const it of uniqueItems) {
      const parts = it.table_name.split(".");
      let database: string;
      let schema: string;
      let tableName: string;

      if (parts.length === 3) {
        //database.schema.table
        [database, schema, tableName] = parts;
      } else if (parts.length === 2) {
        //schema.table (default database)
        database = "default";
        [schema, tableName] = parts;
      } else {
        //table only (default database and schema)
        database = "default";
        schema = "default";
        tableName = parts[0];
      }

      const dbKey = `${it.connId}:${database} `;
      const schemaKey = `${dbKey}:${schema} `;

      if (!dbMap.has(dbKey)) {
        dbMap.set(dbKey, new Map());
      }

      const schemaMap = dbMap.get(dbKey)!;
      if (!schemaMap.has(schemaKey)) {
        schemaMap.set(schemaKey, {
          datasource: it.ds,
          connectionId: it.connId,
          connectionName: it.connName,
          database,
          schema,
          tables: [],
        });
      }

      const node = schemaMap.get(schemaKey)!;
      node.tables.push({
        name: tableName,
        fullName: it.table_name,
      });
    }

    //Flatten to array and sort
    const result: TableNode[] = [];
    for (const schemaMap of dbMap.values()) {
      for (const node of schemaMap.values()) {
        result.push(node);
      }
    }

    return result.sort((a, b) => {
      const aKey = `${a.datasource}.${a.database}.${a.schema} `;
      const bKey = `${b.datasource}.${b.database}.${b.schema} `;
      return aKey.localeCompare(bKey);
    });
  }, [
    activeConnectionId?.databricks,
    activeConnectionId?.snowflake,
    activeConnectionId?.bigquery,
    visibleDbr,
    visibleSnow,
    visibleBq,
    catalogDbr,
    catalogSnow,
    catalogBq,
    useInventoryBrowse,
    useVisibleFallback,
    dbrConnections,
    snowConnections,
    bqConnections,
    snowTables.data,
    dbrTables.data,
    bqTables.data,
    rbacScope,
    isSuperAdmin
  ]);

  /** Only fetch rules/columns when the table is in the RBAC-filtered tree (prevents 403 console noise). */
  const selectedTableInTree = React.useMemo(() => {
    if (!selectedTable) return false;
    if (findTableNodeInTree(tableTree, selectedTable)) return true;
    // Keep selection stable while catalog rows are still streaming in per-datasource.
    if (tablesLoading) return true;
    // Persisted selection for a configured table (Delta) before tree rebuild completes.
    const inConfiguredList = (rows: ListTablesResp["tables"] | undefined, connIds: string[] | undefined) =>
      !!rows?.some((row) => {
        const tname = String(row.table_name || "").trim();
        if (tname !== selectedTable) return false;
        const cid = typeof row.config_json?.connection_id === "string" ? row.config_json.connection_id : "";
        if (!connIds?.length) return true;
        if (cid) return connIds.includes(cid);
        return connIds.length === 1;
      });
    if (
      inConfiguredList(dbrTables.data?.tables, activeConnectionId?.databricks) ||
      inConfiguredList(snowTables.data?.tables, activeConnectionId?.snowflake) ||
      inConfiguredList(bqTables.data?.tables, activeConnectionId?.bigquery)
    ) {
      return true;
    }
    return false;
  }, [
    tableTree,
    selectedTable,
    tablesLoading,
    dbrTables.data?.tables,
    snowTables.data?.tables,
    bqTables.data?.tables,
    activeConnectionId?.databricks,
    activeConnectionId?.snowflake,
    activeConnectionId?.bigquery,
  ]);

  const allTableNames = React.useMemo(() => {
    const names = new Set<string>();
    tableTree.forEach(node => {
      node.tables.forEach(t => names.add(t.fullName));
    });
    return Array.from(names).sort((a, b) => a.localeCompare(b));
  }, [tableTree]);

  const syncTableNode = React.useCallback(
    (node: TableNode, tableName: string, options?: { forceTable?: boolean }) => {
      if (selectedDs !== node.datasource) setSelectedDs(node.datasource as DatasourceKey);
      if (options?.forceTable || selectedTable !== tableName) setSelectedTable(tableName);
      if (selectedConnectionId !== node.connectionId) setSelectedConnectionId(node.connectionId);
    },
    [selectedDs, selectedTable, selectedConnectionId, setSelectedDs, setSelectedTable],
  );

  /** Keep URL, datasource, connection, and selected table in sync without fighting tree clicks. */
  React.useEffect(() => {
    if (!onTablesRoute) return;

    const urlTable = searchParams.get("table");
    const urlDs = searchParams.get("datasource");
    const urlConn = searchParams.get("connection_id");
    const urlKey = urlTableSelectionKey(urlTable, urlDs, urlConn);

    if (tableTree.length === 0) {
      if (tablesLoading) return;
      if (!urlTable) {
        if (selectedTable) setSelectedTable("");
        if (selectedConnectionId !== null) setSelectedConnectionId(null);
      }
      return;
    }

    if (tablesLoading) {
      if (urlTable) {
        const node = findTableNodeInTree(tableTree, urlTable);
        if (node && selectedTable !== urlTable) {
          appliedUrlTableKeyRef.current = urlKey;
          syncTableNode(node, urlTable, { forceTable: true });
        }
      } else if (selectedTable) {
        const node = findTableNodeInTree(tableTree, selectedTable);
        if (node) syncTableNode(node, selectedTable);
      }
      return;
    }

    if (urlTable) {
      const node = findTableNodeInTree(tableTree, urlTable);
      if (node) {
        const externalNav = appliedUrlTableKeyRef.current !== urlKey;
        if (externalNav || selectedTable !== urlTable) {
          appliedUrlTableKeyRef.current = urlKey;
          syncTableNode(node, urlTable, { forceTable: true });
        } else if (selectedDs !== node.datasource || selectedConnectionId !== node.connectionId) {
          syncTableNode(node, urlTable);
        }
        return;
      }

      appliedUrlTableKeyRef.current = "";
      const next = new URLSearchParams(searchParams);
      next.delete("table");
      if (window.location.pathname === "/tables") {
        setSearchParams(next, { replace: true });
      }
      if (selectedTable === urlTable) {
        const first = tableTree[0];
        if (first?.tables.length) syncTableNode(first, first.tables[0].fullName, { forceTable: true });
        else {
          setSelectedTable("");
          setSelectedConnectionId(null);
        }
      }
      return;
    }

    appliedUrlTableKeyRef.current = "";

    if (selectedTable) {
      const node = findTableNodeInTree(tableTree, selectedTable);
      if (node) {
        syncTableNode(node, selectedTable);
        return;
      }
    }

    const first = tableTree[0];
    if (first.tables.length > 0) {
      syncTableNode(first, first.tables[0].fullName, { forceTable: true });
    } else if (selectedTable) {
      setSelectedTable("");
      setSelectedConnectionId(null);
    }
  }, [
    onTablesRoute,
    searchParams,
    setSearchParams,
    tableTree,
    tablesLoading,
    selectedTable,
    selectedDs,
    selectedConnectionId,
    setSelectedDs,
    setSelectedTable,
    syncTableNode,
  ]);

  const selectTableInCatalog = React.useCallback(
    (ds: DatasourceKey, fullName: string, connectionId: string) => {
      setSelectedDs(ds);
      setSelectedTable(fullName);
      setSelectedConnectionId(connectionId);
      appliedUrlTableKeyRef.current = urlTableSelectionKey(fullName, ds, connectionId);
      if (window.location.pathname === "/tables") {
        const next = new URLSearchParams(searchParams);
        next.set("table", fullName);
        next.set("datasource", ds);
        next.set("connection_id", connectionId);
        if (activeTab) next.set("tab", activeTab);
        setSearchParams(next, { replace: true });
      }
    },
    [searchParams, setSearchParams, setSelectedDs, setSelectedTable, activeTab],
  );

  //Update elapsed time while rule is running
  React.useEffect(() => {
    let interval: any;
    if (runningStartTime) {
      interval = setInterval(() => {
        setElapsedSeconds(Math.floor((Date.now() - runningStartTime) / 1000));
      }, 1000);
    } else {
      setElapsedSeconds(0);
    }
    return () => clearInterval(interval);
  }, [runningStartTime]);

  React.useEffect(() => {
    if (runningRuleId && runningStartTime) {
      const elapsed = (Date.now() - runningStartTime) / 1000;
      if (elapsed > 900) { 
        setRunningRuleId(null);
        setRunningStartTime(null);
        toast({ title: "Cleaned up", description: "Rule check was taking too long. Status cleared.", variant: "destructive" });
      }
    }
  }, [runningRuleId, runningStartTime]);

  const scheduleQuery = useQuery({
    enabled: !!selectedTable && !!selectedDs && selectedTableInTree && activeTab === "execution",
    queryKey: ["schedule", selectedDs, selectedTable, selectedConnectionId],
    queryFn: async () => {
      try {
        return await apiGet<ScheduleResp>(tablesScheduleUrl(selectedDs, selectedTable, selectedConnectionId || undefined));
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });

  /** Poll DQ APIs only when this table has schedule enabled (see SCHEDULED_TABLE_POLL_MS). */
  const scheduledTablePollActive = React.useMemo(
    () =>
      !!selectedTable &&
      !!selectedDs &&
      selectedTableInTree &&
      scheduleQuery.data?.enabled === true,
    [selectedTable, selectedDs, selectedTableInTree, scheduleQuery.data?.enabled],
  );

  // Load schedule in the background after table select so polling works without blocking Overview.
  React.useEffect(() => {
    if (!selectedTable || !selectedDs || !selectedTableInTree || activeTab === "execution") return;
    const timer = window.setTimeout(() => {
      void qc.prefetchQuery({
        queryKey: ["schedule", selectedDs, selectedTable, selectedConnectionId],
        queryFn: async () => {
          try {
            return await apiGet<ScheduleResp>(
              tablesScheduleUrl(selectedDs, selectedTable, selectedConnectionId || undefined),
            );
          } catch (e) {
            if (e instanceof ApiError && e.status === 404) return null;
            throw e;
          }
        },
        staleTime: 60_000,
      });
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [selectedTable, selectedDs, selectedTableInTree, selectedConnectionId, activeTab, qc]);

  const scheduledRunHistoryPollActive = React.useMemo(
    () => scheduledTablePollActive && activeTab === "history",
    [scheduledTablePollActive, activeTab],
  );

  const rulesQuery = useQuery({
    queryKey: ["table_rules", selectedDs, selectedTable, selectedConnectionId],
    queryFn: () => {
      if (!selectedDs || !selectedTable) return { rules: [], table_name: "", datasource: "", connection_id: "" };
      const connectionId = selectedConnectionId;
      const url = `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules${connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : ""}`;
      return apiGet<ListRulesResp>(url, CONFIGURED_TABLES_TIMEOUT_MS);
    },
    enabled: !!selectedDs && !!selectedTable && selectedTableInTree,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    gcTime: 1800_000,
    retry: (count, err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return false;
      return count < 1;
    },
    refetchInterval: scheduledPollInterval(SCHEDULED_TABLE_POLL_MS.tableRules, scheduledTablePollActive),
    ...scheduledPollQueryOptions,
  });


  const executionSummaryQuery = useQuery({
    enabled:
      !!selectedTable &&
      selectedTableInTree &&
      (activeTab === "rules" || !!runningRuleId || scheduledTablePollActive),
    // Must include connection id — URL varies per connection; omitting it caused stale/wrong cache hits.
    queryKey: ["execution-summary", selectedDs, selectedTable, selectedConnectionId ?? ""],
    queryFn: () => apiGet<ExecutionSummaryResp>(tablesExecutionSummaryUrl(selectedDs, selectedTable, selectedConnectionId || undefined)),
    placeholderData: keepPreviousData,
    retry: (count, err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return false;
      return count < 1;
    },
    staleTime: 15_000,
    gcTime: 300_000,
    refetchInterval: scheduledPollInterval(
      SCHEDULED_TABLE_POLL_MS.executionSummary,
      scheduledTablePollActive,
    ),
    ...scheduledPollQueryOptions,
  });


  const tableTrendQuery = useQuery({
    enabled: !!selectedTable && selectedTableInTree && activeTab === "overview",
    queryKey: ["table-trend", selectedDs, selectedTable, selectedConnectionId ?? ""],
    queryFn: () => apiGet<TableTrendResp>(tablesTrendUrl(selectedDs, selectedTable, 7, selectedConnectionId || undefined)),
    staleTime: 300_000,
    gcTime: 600_000,
    refetchInterval: scheduledPollInterval(SCHEDULED_TABLE_POLL_MS.tableTrend, scheduledTablePollActive),
    ...scheduledPollQueryOptions,
  });

  const upstreamHealthQuery = useQuery({
    enabled: !!selectedTable && !!selectedDs && selectedTableInTree && activeTab === "execution",
    queryKey: ["upstream-health", selectedDs, selectedTable, selectedConnectionId],
    queryFn: () =>
      apiGet<UpstreamHealthResp>(
        tablesUpstreamHealthUrl(selectedDs, selectedTable, selectedConnectionId || undefined),
        120_000,
      ),
    staleTime: 60_000,
    retry: (count, err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return false;
      return count < 2;
    },
  });

  React.useEffect(() => {
    if (scheduleQuery.data) {
      setScheduleTime(scheduleQuery.data.time ?? "02:00");
      const isConfigured = scheduleQuery.data.configured !== false && !!scheduleQuery.data.updated_at;
      setScheduleEnabled(isConfigured ? (scheduleQuery.data.enabled ?? true) : true);
      const freq = (scheduleQuery.data.frequency ?? "daily") as "daily" | "hourly" | "weekly" | "custom";
      setScheduleFrequency(freq);
      setScheduleTimezone(scheduleQuery.data.timezone ?? "UTC");
      setScheduleDayOfWeek(scheduleQuery.data.day_of_week ?? "0");
      setScheduleCronExpression(scheduleQuery.data.cron_expression ?? "");
      const dep = scheduleQuery.data.dependency_config;
      const hasJob = !!(dep?.dependency_identifier ?? dep?.job_id);
      const jobDefault = dep ? (dep.enabled ? hasJob : dep.job_enabled ?? false) : false;
      setDependencyFields({
        ...buildDefaultDependencyFields(selectedDs, null, {
          ...dep,
          dependency_identifier: dep?.dependency_identifier ?? dep?.job_id,
        }),
        enabled: jobDefault,
      });
      setDependencyValidated(jobDefault && hasJob);
    }
  }, [scheduleQuery.data]);

  const schedulerJobsQuery = useQuery({
    enabled: schedulerJobsOpen,
    queryKey: ["scheduler-jobs", activeConnectionId],
    queryFn: () => {
      const selectedIds: string[] = [];
      if (activeConnectionId) {
        Object.values(activeConnectionId).forEach((ids) => {
          if (Array.isArray(ids)) {
            selectedIds.push(...ids);
          }
        });
      }
      return apiGet<SchedulerJobsResp>(schedulerJobsUrl(selectedIds));
    },
  });

  const ruleHistoryQuery = useQuery({
    enabled: ruleHistoryOpen && !!ruleHistoryRuleId && !!selectedTable,
    queryKey: ["rule-history", selectedDs, selectedTable, ruleHistoryRuleId],
    queryFn: () => apiGet<RuleHistoryResp>(tablesRuleHistoryUrl(selectedDs, selectedTable, ruleHistoryRuleId!, 7, selectedConnectionId || undefined)),
    refetchInterval: scheduledPollInterval(
      SCHEDULED_TABLE_POLL_MS.runHistory,
      scheduledTablePollActive && ruleHistoryOpen,
    ),
    ...scheduledPollQueryOptions,
  });

  const executionTabRuleHistoryQuery = useQuery({
    enabled: !!executionTabRuleId && !!selectedTable,
    queryKey: ["rule-history-tab", selectedDs, selectedTable, executionTabRuleId],
    queryFn: () => apiGet<RuleHistoryResp>(tablesRuleHistoryUrl(selectedDs, selectedTable, executionTabRuleId!, 7, selectedConnectionId || undefined)),
    staleTime: 30_000,
    refetchInterval: scheduledPollInterval(
      SCHEDULED_TABLE_POLL_MS.runHistory,
      scheduledTablePollActive && activeTab === "execution",
    ),
    ...scheduledPollQueryOptions,
  });

  const failedSamplesQuery = useQuery({
    enabled: failedSamplesOpen && !!failedSamplesRuleId && !!failedSamplesExecutionId && !!selectedTable,
    queryKey: ["failed-samples", failedSamplesExecutionId, failedSamplesRuleId],
    queryFn: () =>
      apiGet<FailedSamplesResp>(
        tablesRuleFailedSamplesUrl(selectedDs, selectedTable, failedSamplesRuleId!, failedSamplesExecutionId!),
      ),
  });

  const connectionIdForColumns = React.useMemo(() => {
    return (
      selectedConnectionId ||
      (selectedDs === "databricks"
        ? activeConnectionId?.databricks?.[0]
        : selectedDs === "snowflake"
          ? activeConnectionId?.snowflake?.[0]
          : activeConnectionId?.bigquery?.[0])
    );
  }, [
    selectedConnectionId,
    selectedDs,
    activeConnectionId?.databricks,
    activeConnectionId?.snowflake,
    activeConnectionId?.bigquery,
  ]);
  const columnsQuery = useQuery({
    enabled:
      !!selectedTable &&
      selectedTableInTree &&
      (editorOpen ||
        activeTab === "overview" ||
        activeTab === "rules" ||
        activeTab === "suggest" ||
        activeTab === "add"),
    queryKey: ["columns", selectedDs, selectedTable, connectionIdForColumns ?? ""],
    queryFn: () => {
      const path = `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/columns`;
      const qs = connectionIdForColumns ? `?connection_id=${encodeURIComponent(connectionIdForColumns)}` : "";
      return apiGet<ColumnsResp>(path + qs);
    },
    staleTime: 300_000,//5 minutes cache
    retry: (count, err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return false;
      return count < 1;
    },
  });

  const rules: Rule[] = React.useMemo(() => (rulesQuery.data?.rules ?? []).map(ruleToUi), [rulesQuery.data?.rules]);

  const visibleRules = React.useMemo(() => {
    const q = rulesSearch.trim().toLowerCase();
    if (!q) return rules;
    return rules.filter((r) => ruleSearchHaystack(r.raw).includes(q));
  }, [rules, rulesSearch]);
  const availableColumns = columnsQuery.data?.columns ?? [];
  const executionByRuleId = React.useMemo(() => {
    const m = new Map<string, ExecutionSummaryRule>();
    for (const r of executionSummaryQuery.data?.rules ?? []) {
      if (r.rule_id) m.set(r.rule_id, r);
    }
    return m;
  }, [executionSummaryQuery.data?.rules]);

  const lastColumnLogKeyRef = React.useRef("");
  React.useEffect(() => {
    if (columnsQuery.error) {
      const status = columnsQuery.error instanceof ApiError ? columnsQuery.error.status : 0;
      const logKey = `err:${selectedTable}:${status}`;
      if (status !== 403 && lastColumnLogKeyRef.current !== logKey) {
        lastColumnLogKeyRef.current = logKey;
        console.error("Column query failed:", columnsQuery.error);
      }
      return;
    }
    if (!columnsQuery.data) return;
    const data = columnsQuery.data as { error?: string; details?: string; columns?: unknown[] };
    if (data.error) {
      const logKey = `body:${selectedTable}:${data.error}`;
      if (lastColumnLogKeyRef.current !== logKey) {
        lastColumnLogKeyRef.current = logKey;
        console.error("Column discovery error:", data.error, data.details);
      }
      return;
    }
    lastColumnLogKeyRef.current = "";
    if (data.columns && data.columns.length > 0 && import.meta.env.DEV) {
      console.log(`Loaded ${data.columns.length} columns for ${selectedTable}`);
    } else if (selectedTable && !columnsQuery.isLoading && import.meta.env.DEV) {
      const logKey = `empty:${selectedTable}`;
      if (lastColumnLogKeyRef.current !== logKey) {
        lastColumnLogKeyRef.current = logKey;
        console.warn(`No columns found for ${selectedTable}. Check backend logs.`);
      }
    }
  }, [columnsQuery.error, columnsQuery.data, columnsQuery.isLoading, selectedTable]);

  const availableDatasources = React.useMemo(() => [DS_LABEL.databricks, DS_LABEL.snowflake, DS_LABEL.bigquery], []);

  //Extract all table names for SQL autocomplete (only for the selected datasource)
  const availableTables = React.useMemo(() => {
    const tables: string[] = [];
    for (const node of tableTree) {
      if (node.datasource === selectedDs) {
        for (const t of node.tables) {
          tables.push(t.fullName);
        }
      }
    }
    return tables;
  }, [tableTree, selectedDs]);

  function openCreate() {
    setEditorMode("create");
    setEditingRule(null);
    setEditorInitialTab("form");
    setEditorImportSeed(null);
    setEditorOpen(true);
  }

  function openEdit(rule: Rule) {
    setEditorMode("edit");
    setEditingRule(rule);
    setEditorInitialTab("form");
    setEditorImportSeed(null);
    setEditorOpen(true);
  }

  const addRule = useMutation({
    mutationFn: ({ ruleConfig, connectionId }: { ruleConfig: Record<string, unknown>; connectionId?: string | null }) =>
      apiPostJson<{ status: string; rule?: BackendRule }>(
        `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules${connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : ""}`,
        ruleConfig,
      ),
    onSuccess: (data, variables) => {
      const connId = variables.connectionId ?? selectedConnectionId;
      if (data?.rule) {
        patchRulesQueryCache(qc, selectedDs, selectedTable, connId, { mode: "add", rule: data.rule });
      }
      setEditorOpen(false);
      void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "none" });
      toast({ title: "Rule added", description: "Saved to backend." });
    },
    onError: (e: unknown) => toast({ title: "Add failed", description: errMsg(e) }),
  });

  const addRulesBatch = useMutation({
    mutationFn: ({ rulesList, connectionId }: { rulesList: Record<string, unknown>[]; connectionId?: string | null }) =>
      apiPostJson<{ status: string; count?: number }>(
        `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules/batch`,
        { rules: rulesList, connection_id: connectionId },
      ),
    onSuccess: (data, variables) => {
      setEditorOpen(false);
      void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "active" });
      toast({ title: "Rules imported", description: `Successfully added ${data.count ?? 0} rules.` });
    },
    onError: (e: unknown) => toast({ title: "Import failed", description: errMsg(e) }),
  });

  const updateRule = useMutation({
    mutationFn: ({ ruleId, ruleConfig, connectionId }: { ruleId: string; ruleConfig: Record<string, unknown>; connectionId?: string | null }) =>
      apiPutJson<{ status: string; rule?: BackendRule }>(
        `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules/${encodeURIComponent(ruleId)}${connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : ""}`,
        ruleConfig,
        120_000,
      ),
    onSuccess: (data, variables) => {
      const connId = variables.connectionId ?? selectedConnectionId;
      if (data?.rule) {
        patchRulesQueryCache(qc, selectedDs, selectedTable, connId, { mode: "update", rule: data.rule });
      }
      setEditorOpen(false);
      void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "none" });
      toast({ title: "Rule updated", description: "Saved to backend." });
    },
    onError: (e: unknown) => toast({ title: "Update failed", description: errMsg(e) }),
  });

  const toggleMut = useMutation({
    mutationFn: ({ ruleId, enabled }: { ruleId: string; enabled: boolean }) =>
      apiPatchJson(
        `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules/${encodeURIComponent(ruleId)}/toggle${
          selectedConnectionId ? `?connection_id=${encodeURIComponent(selectedConnectionId)}` : ""
        }`,
        { enabled },
      ),
    onSuccess: async (_data, variables) => {
      qc.setQueriesData<ListRulesResp>(
        { queryKey: ["table_rules", selectedDs, selectedTable] },
        (prev) => {
          if (!prev?.rules) return prev;
          return {
            ...prev,
            rules: prev.rules.map((r) =>
              r.rule_id === variables.ruleId ? { ...r, enabled: variables.enabled } : r,
            ),
          };
        },
      );
      void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "none" });
    },
    onError: (e: unknown) => toast({ title: "Toggle failed", description: errMsg(e) }),
  });

  const deleteMut = useMutation({
    mutationFn: (ruleId: string) =>
      apiDelete(
        `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules/${encodeURIComponent(ruleId)}${
          selectedConnectionId ? `?connection_id=${encodeURIComponent(selectedConnectionId)}` : ""
        }`,
      ),
    onSuccess: async (_data, variables) => {
      patchRulesQueryCache(qc, selectedDs, selectedTable, selectedConnectionId, {
        mode: "delete",
        ruleId: variables,
      });
      void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "none" });
      toast({ title: "Rule deleted", description: "Removed from backend." });
    },
    onError: (e: unknown) => toast({ title: "Delete failed", description: errMsg(e) }),
  });

  function openImportWizard(seed?: { text: string; format: "yaml" | "json" }) {
    setEditorMode("create");
    setEditingRule(null);
    setEditorInitialTab("import");
    setEditorImportSeed(seed ?? null);
    setEditorOpen(true);
  }

  async function handleImportComplete() {
    void qc.invalidateQueries({ queryKey: ["table_rules", selectedDs, selectedTable], refetchType: "active" });
    void qc.invalidateQueries({ queryKey: ["tables_list", selectedDs], refetchType: "none" });
  }

  function handleSave(result: RuleEditorResult) {
    const existingId = editorMode === "edit" && editingRule ? editingRule.id : undefined;
    const ruleConfig = editorResultToRuleConfig(result, existingId, columnsQuery.data?.columns_details);

    //Use the first active connection ID for this datasource
    const activeConnId = selectedConnectionId || (
      selectedDs === "databricks"
        ? activeConnectionId?.databricks?.[0]
        : selectedDs === "snowflake"
          ? activeConnectionId?.snowflake?.[0]
          : activeConnectionId?.bigquery?.[0]
    );

    if (existingId) updateRule.mutate({ ruleId: existingId, ruleConfig, connectionId: activeConnId });
    else addRule.mutate({ ruleConfig, connectionId: activeConnId });
  }

  function handleSaveBatch(results: RuleEditorResult[]) {
    const configs = results.map((r) => editorResultToRuleConfig(r, undefined, columnsQuery.data?.columns_details));
    const activeConnId = selectedConnectionId || (
      selectedDs === "databricks"
        ? activeConnectionId?.databricks?.[0]
        : selectedDs === "snowflake"
          ? activeConnectionId?.snowflake?.[0]
          : activeConnectionId?.bigquery?.[0]
    );
    addRulesBatch.mutate({ rulesList: configs, connectionId: activeConnId });
  }

  const runRuleMutation = useMutation({
    mutationFn: async (rule: Rule) => {
      setRunningRuleId(rule.id);
      setRunningStartTime(Date.now());
      setElapsedSeconds(0);
      //Run rule against the real table (same path as scheduler) so PASS/FAIL/ERROR match.
      if (!selectedTable || !selectedDs) throw new Error("No table selected.");
      const MANUAL_RULE_TIMEOUT_MS = 600_000;
      const path = `/tables/${selectedDs}/${encodeURIComponent(selectedTable)}/rules/run`;
      const connectionIdForRule =
        rulesQuery.data?.connection_id ||
        selectedConnectionId ||
        (selectedDs === "databricks"
          ? activeConnectionId?.databricks?.[0]
          : selectedDs === "snowflake"
            ? activeConnectionId?.snowflake?.[0]
            : activeConnectionId?.bigquery?.[0]);

      return apiPostJsonWithTimeout<{
        success: boolean;
        expectation: string;
        result: any;
        error: string | null;
        execution_ts?: string;
        details: Record<string, unknown>;
        status?: string | null;
      }>(path, {
        rule_id: rule.id,
        connection_id: connectionIdForRule || undefined,
        limit: rule.raw.kwargs?.scan_limit || undefined
      }, MANUAL_RULE_TIMEOUT_MS);
    },
    onSuccess: async (data, rule) => {
      setRunningStartTime(null);
      setRunningRuleId(null);
      setRunRuleResult(data);
      setRunRuleDialogOpen(true);
      const connectionIdForRule =
        rulesQuery.data?.connection_id ||
        selectedConnectionId ||
        (selectedDs === "databricks"
          ? activeConnectionId?.databricks?.[0]
          : selectedDs === "snowflake"
            ? activeConnectionId?.snowflake?.[0]
            : activeConnectionId?.bigquery?.[0]);
      const execId = data.details?.execution_id ? String(data.details.execution_id) : undefined;
      const runStatus = normalizeRuleStatus(
        data.status || (data.success ? "PASS" : data.error ? "ERROR" : "FAIL"),
      );
      applyManualRunToQueryCache(qc, {
        datasource: selectedDs,
        tableName: selectedTable,
        connectionId: selectedConnectionId,
        rulesConnectionId: rulesQuery.data?.connection_id,
        ruleId: rule.id,
        status: runStatus,
        executionTs: data.execution_ts || new Date().toISOString(),
        executionId: execId,
      });
      void invalidateTableExecutionQueries(qc, {
        datasource: selectedDs,
        tableName: selectedTable,
        connectionId: selectedConnectionId,
        rulesConnectionId: rulesQuery.data?.connection_id,
      });
    },
    onError: (error: ApiError) => {
      setRunningStartTime(null);
      setRunningRuleId(null);
      const isTimeout = error.status === 408 || (error.message && error.message.includes("timed out"));
      toast({
        title: isTimeout ? "Rule execution timed out" : "Failed to run rule",
        description: error.message || "An error occurred while running the rule",
        variant: "destructive",
      });
      if (isTimeout) {
        setRunRuleResult({
          success: false,
          expectation: "",
          result: null,
          error: error.message,
          details: { timeout: true },
        });
        setRunRuleDialogOpen(true);
      }
    },
  });

  const runRule = (rule: Rule) => {
    runRuleMutation.mutate(rule);
  };

  const [scheduleEnabled, setScheduleEnabled] = React.useState(true);
  const [historyFilter, setHistoryFilter] = React.useState<string | null>(null);
  const [scheduleFrequency, setScheduleFrequency] = React.useState<"daily" | "hourly" | "weekly" | "custom">("daily");
  const [scheduleTime, setScheduleTime] = React.useState("02:00");
  const [scheduleTimezone, setScheduleTimezone] = React.useState("UTC");
  const [scheduleDayOfWeek, setScheduleDayOfWeek] = React.useState("0");
  const [scheduleCronExpression, setScheduleCronExpression] = React.useState("");
  const [dependencyFields, setDependencyFields] = React.useState<ScheduleDependencyFields>(() =>
    buildDefaultDependencyFields(selectedDs),
  );
  const [dependencyValidated, setDependencyValidated] = React.useState(false);
  const scheduleMut = useMutation({
    mutationFn: () =>
      apiPostJson(tablesScheduleUrl(selectedDs, selectedTable, selectedConnectionId || undefined), {
        enabled: scheduleEnabled,
        frequency: scheduleFrequency,
        time: scheduleTime,
        timezone: scheduleTimezone,
        day_of_week: scheduleDayOfWeek,
        cron_expression: scheduleFrequency === "custom" ? scheduleCronExpression || undefined : undefined,
        dependency_config: dependencyFields.enabled
          ? {
              enabled: true,
              job_enabled: true,
              job_id: buildDependencyIdentifier(dependencyFields) || undefined,
              dependency_provider: dependencyFields.dependency_provider,
              dependency_type: dependencyFields.dependency_type,
              dependency_identifier: buildDependencyIdentifier(dependencyFields) || undefined,
              validation_window_hours: dependencyFields.validation_window_hours,
              ...(dependencyFields.dependency_type === "composer_dag" &&
              dependencyFields.composer_airflow_uri?.trim()
                ? {
                    composer_airflow_uri: dependencyFields.composer_airflow_uri
                      .trim()
                      .replace(/\/$/, ""),
                  }
                : {}),
              ...(dependencyFields.dependency_type === "dataflow_job" &&
              dependencyFields.dependency_region?.trim()
                ? { dataflow_region: dependencyFields.dependency_region.trim() }
                : {}),
              ...(dependencyFields.dependency_type === "cloud_run_job" &&
              dependencyFields.dependency_region?.trim()
                ? { cloud_run_location: dependencyFields.dependency_region.trim() }
                : {}),
            }
          : {
              enabled: false,
              job_enabled: false,
            },
      }),
    onSuccess: async () => {
      qc.setQueryData<ScheduleResp | null>(
        ["schedule", selectedDs, selectedTable, selectedConnectionId],
        (prev) => ({
          ...(prev ?? {}),
          table_name: selectedTable,
          datasource: selectedDs,
          configured: true,
          enabled: scheduleEnabled,
          frequency: scheduleFrequency,
          time: scheduleTime,
          timezone: scheduleTimezone,
          day_of_week: scheduleDayOfWeek,
          cron_expression: scheduleFrequency === "custom" ? scheduleCronExpression || null : null,
          updated_at: new Date().toISOString(),
        }),
      );
      void qc.invalidateQueries({
        queryKey: ["schedule", selectedDs, selectedTable],
        refetchType: "none",
      });
      void qc.invalidateQueries({ queryKey: ["scheduler-jobs"], refetchType: "active" });
      const desc = scheduleEnabled
        ? `${scheduleFrequency} at ${scheduleTime} (${scheduleTimezone})`
        : "Schedule disabled.";
      toast({ title: "Schedule saved", description: desc });
    },
    onError: (e: unknown) => toast({ title: "Schedule failed", description: errMsg(e), variant: "destructive" }),
  });
  const deleteScheduleMut = useMutation({
    mutationFn: () => apiDelete(tablesScheduleUrl(selectedDs, selectedTable, selectedConnectionId || undefined)),
    onSuccess: async () => {
      qc.setQueryData<ScheduleResp | null>(
        ["schedule", selectedDs, selectedTable, selectedConnectionId],
        null,
      );
      void qc.invalidateQueries({
        queryKey: ["schedule", selectedDs, selectedTable],
        refetchType: "none",
      });
      void qc.invalidateQueries({ queryKey: ["scheduler-jobs"], refetchType: "active" });
      toast({ title: "Schedule removed" });
    },
    onError: (e: unknown) => toast({ title: "Remove failed", description: errMsg(e), variant: "destructive" }),
  });

  //Group by datasource -> connection -> database -> schema -> tables
  const groupedByDatasource = React.useMemo(() => {
    //datasource -> connectionId -> database -> schemaKey -> TableNode
    const dsMap = new Map<DatasourceKey, Map<string, Map<string, Map<string, TableNode>>>>();

    for (const node of tableTree) {
      if (filterDs !== "all" && node.datasource !== filterDs) continue;

      if (!dsMap.has(node.datasource)) {
        dsMap.set(node.datasource, new Map());
      }

      const connMap = dsMap.get(node.datasource)!;
      if (!connMap.has(node.connectionId)) {
        connMap.set(node.connectionId, new Map());
      }

      const dbMap = connMap.get(node.connectionId)!;
      const dbKey = node.database;
      const schemaKey = `${node.connectionId}:${dbKey}:${node.schema}`;

      if (!dbMap.has(dbKey)) {
        dbMap.set(dbKey, new Map());
      }

      const schemaMap = dbMap.get(dbKey)!;
      if (!schemaMap.has(schemaKey)) {
        schemaMap.set(schemaKey, { ...node, tables: [] });
      }

      const schemaNode = schemaMap.get(schemaKey)!;
      //Filter tables by search
      const filteredTables = node.tables.filter((t) =>
        t.fullName.toLowerCase().includes(search.toLowerCase())
      );
      schemaNode.tables.push(...filteredTables);
    }

    //Convert to nested structure
    const result: Array<{
      datasource: DatasourceKey;
      connections: Array<{
        connectionId: string;
        connectionName: string;
        databases: Array<{
          database: string;
          schemas: Array<{ schema: string; tables: Array<{ name: string; fullName: string }> }>;
        }>;
      }>;
    }> = [];

    for (const [ds, connMap] of dsMap.entries()) {
      const connections: any[] = [];

      for (const [connId, dbMap] of connMap.entries()) {
        const databases: any[] = [];
        let connName = "";

        for (const [dbKey, schemaMap] of dbMap.entries()) {
          const schemas: any[] = [];

          for (const node of schemaMap.values()) {
            if (node.tables.length > 0) {
              connName = node.connectionName;
              schemas.push({
                schema: node.schema,
                tables: node.tables,
              });
            }
          }

          if (schemas.length > 0) {
            databases.push({
              database: dbKey,
              schemas: schemas.sort((a, b) => a.schema.localeCompare(b.schema)),
            });
          }
        }

        if (databases.length > 0) {
          connections.push({
            connectionId: connId,
            connectionName: connName || connId,
            databases: databases.sort((a, b) => a.database.localeCompare(b.database)),
          });
        }
      }

      if (connections.length > 0) {
        result.push({
          datasource: ds,
          connections: connections.sort((a, b) => a.connectionName.localeCompare(b.connectionName)),
        });
      }
    }

    return result.sort((a, b) => a.datasource.localeCompare(b.datasource));
  }, [tableTree, filterDs, search]);

  //Expand/collapse state for connections, databases and schemas
  const [expandedConnections, setExpandedConnections] = React.useState<Set<string>>(new Set());
  const [expandedDatabases, setExpandedDatabases] = React.useState<Set<string>>(new Set());
  const [expandedSchemas, setExpandedSchemas] = React.useState<Set<string>>(new Set());

  const expandedForTableRef = React.useRef("");

  /** Expand tree to reveal a deep-linked or selected table once (avoids expand flicker on each catalog chunk). */
  React.useEffect(() => {
    if (!onTablesRoute || tablesLoading) return;
    const revealTable = searchParams.get("table") || selectedTable;
    if (!revealTable || tableTree.length === 0) return;
    if (expandedForTableRef.current === revealTable) return;
    for (const node of tableTree) {
      if (!node.tables.some((t) => t.fullName === revealTable)) continue;
      expandedForTableRef.current = revealTable;
      const connKey = node.connectionId;
      const dbKey = `${connKey}:${node.database}`;
      const schemaKey = `${dbKey}:${node.schema}`;
      setExpandedConnections((prev) => new Set(prev).add(connKey));
      setExpandedDatabases((prev) => new Set(prev).add(dbKey));
      setExpandedSchemas((prev) => new Set(prev).add(schemaKey));
      break;
    }
  }, [searchParams, tableTree, onTablesRoute, tablesLoading, selectedTable]);

  const canSyncAny = (activeConnectionId?.snowflake?.length ?? 0) > 0 || (activeConnectionId?.databricks?.length ?? 0) > 0 || (activeConnectionId?.bigquery?.length ?? 0) > 0;

  const totalActive = (activeConnectionId?.snowflake?.length ?? 0) + (activeConnectionId?.databricks?.length ?? 0) + (activeConnectionId?.bigquery?.length ?? 0);

  if (isLoading && totalActive === 0 && connections.length === 0) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
        <RefreshCw className="h-8 w-8 animate-spin text-primary" />
        Loading connections…
      </div>
    );
  }

  if (totalActive === 0) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center bg-transparent gap-4 animate-in fade-in duration-700">
        <div className="p-8 bg-white rounded-3xl shadow-xl shadow-slate-200/40 border border-slate-100 flex flex-col items-center max-w-md text-center">
          <div className="h-16 w-16 bg-blue-50 rounded-2xl flex items-center justify-center mb-6">
            <Database className="h-8 w-8 text-sky-600" />
          </div>
          <h2 className="text-2xl font-black tracking-tight text-slate-900 mb-2">Sources Disconnected</h2>
          <p className="text-sm font-medium text-muted-foreground leading-relaxed">
            Please select a Databricks connection from the global source selector to explore tables and configure quality rules.
          </p>
          <div className="mt-8 flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-sky-600 bg-blue-50 px-3 py-1 rounded-full">
            <Layers className="h-3 w-3" /> Waiting for Selection
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden">
        <header className="shrink-0 rounded-3xl border border-slate-200/75 bg-white/95 px-5 py-2.5 shadow-[0_6px_24px_-6px_rgba(15,23,42,0.05)] flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400 shadow-[0_0_8px_rgba(56,189,248,0.8)]" />
            <h1 className="text-base font-bold tracking-tight text-slate-900">Tables &amp; Rules</h1>
          </div>

          <div className="flex items-center gap-2 flex-wrap justify-end">
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter table tree..." className="h-8 w-[190px] rounded-full bg-slate-50 border-slate-200/80 text-xs px-3.5" />
            {!DATABRICKS_ONLY_DEMO && (
            <Select value={filterDs} onValueChange={(v) => setFilterDs(v === "all" ? "all" : (v as DatasourceKey))}>
              <SelectTrigger className="h-9 w-[180px]">
                <SelectValue placeholder="Datasource" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Datasources</SelectItem>
                {isEnabledDatasource("databricks") && <SelectItem value="databricks">Databricks</SelectItem>}
                {isEnabledDatasource("snowflake") && <SelectItem value="snowflake">Snowflake</SelectItem>}
                {isEnabledDatasource("bigquery") && <SelectItem value="bigquery">BigQuery</SelectItem>}
              </SelectContent>
            </Select>
            )}

            {!useInventoryBrowse && (
              <Button
                className="h-9"
                variant="outline"
                disabled={
                  isAutoDiscovering ||
                  (filterDs === "snowflake" && !activeConnectionId?.snowflake) ||
                  (filterDs === "databricks" && !activeConnectionId?.databricks) ||
                  (filterDs === "bigquery" && !activeConnectionId?.bigquery) ||
                  (filterDs === "all" && !activeConnectionId?.snowflake && !activeConnectionId?.databricks && !activeConnectionId?.bigquery)
                }
                onClick={async () => {
                  const canSyncSnow =
                    (filterDs === "all" || filterDs === "snowflake") && (activeConnectionId?.snowflake?.length ?? 0) > 0;
                  const canSyncDbr =
                    (filterDs === "all" || filterDs === "databricks") && (activeConnectionId?.databricks?.length ?? 0) > 0;
                  const canSyncBq =
                    (filterDs === "all" || filterDs === "bigquery") && (activeConnectionId?.bigquery?.length ?? 0) > 0;

                  if (!canSyncAny && !canSyncSnow && !canSyncDbr && !canSyncBq) {
                    toast({
                      title: "No active connection",
                      description: `Select a ${filterDs === "all" ? "connection" : DS_LABEL[filterDs] + " connection"}, then click Sync Tables.`,
                      variant: "destructive",
                    });
                    return;
                  }
                  setIsAutoDiscovering(true);
                  const timeoutId = setTimeout(() => {
                    setIsAutoDiscovering(false);
                    toast({
                      title: "Discovery timeout",
                      description: "Table discovery is taking longer than expected. Check backend logs.",
                      variant: "default",
                    });
                  }, 60000);
                  try {
                    const withTimeout = <T,>(promise: Promise<T>, timeoutMs: number): Promise<T | null> =>
                      Promise.race([
                        promise,
                        new Promise<T | null>((resolve) => setTimeout(() => resolve(null), timeoutMs)),
                      ]);

                    const snowConns = canSyncSnow ? activeConnectionId?.snowflake ?? [] : [];
                    const dbrConns = canSyncDbr ? activeConnectionId?.databricks ?? [] : [];
                    const bqConns = canSyncBq ? activeConnectionId?.bigquery ?? [] : [];

                    const snowDiscoverRequests = snowConns.map((id) =>
                      apiGet<DiscoverTablesResp>(`/tables/snowflake/discover?connection_id=${encodeURIComponent(id)}`),
                    );
                    const dbrDiscoverRequests = dbrConns.map((id) =>
                      apiGet<DiscoverTablesResp>(`/tables/databricks/discover?connection_id=${encodeURIComponent(id)}`),
                    );
                    const bqDiscoverRequests = bqConns.map((id) =>
                      apiGet<DiscoverTablesResp>(`/tables/bigquery/discover?connection_id=${encodeURIComponent(id)}`),
                    );

                    const [snowResults, dbrResults, bqResults] = await Promise.all([
                      Promise.allSettled(snowDiscoverRequests.map((p) => withTimeout(p, 30000))),
                      Promise.allSettled(dbrDiscoverRequests.map((p) => withTimeout(p, 30000))),
                      Promise.allSettled(bqDiscoverRequests.map((p) => withTimeout(p, 30000))),
                    ]);

                    let totalFound = 0;
                    const errors: string[] = [];

                    //Process results
                    snowResults.forEach((res) => {
                      if (res.status === "fulfilled" && res.value && "count" in res.value) totalFound += res.value.count ?? 0;
                    });
                    dbrResults.forEach((res) => {
                      if (res.status === "fulfilled" && res.value && "count" in res.value) totalFound += res.value.count ?? 0;
                    });
                    bqResults.forEach((res) => {
                      if (res.status === "fulfilled" && res.value && "count" in res.value) totalFound += res.value.count ?? 0;
                    });

                    await Promise.allSettled([
                      ...snowConns.map((id) =>
                        withTimeout(
                          apiPostJson<SyncTablesResp>("/tables/snowflake/sync", {
                            connection_id: id,
                            create_configs: true,
                            schema: null,
                          }).catch(() => null),
                          30000,
                        ),
                      ),
                      ...dbrConns.map((id) =>
                        withTimeout(
                          apiPostJson<SyncTablesResp>("/tables/databricks/sync", {
                            connection_id: id,
                            create_configs: true,
                            schema: null,
                          }).catch(() => null),
                          30000,
                        ),
                      ),
                      ...bqConns.map((id) =>
                        withTimeout(
                          apiPostJson<SyncTablesResp>("/tables/bigquery/sync", {
                            connection_id: id,
                            create_configs: true,
                            schema: null,
                          }).catch(() => null),
                          30000,
                        ),
                      ),
                    ]);
                    qc.invalidateQueries({ queryKey: ["tables_list"] }).catch(() => {});
                    qc.invalidateQueries({ queryKey: ["catalog_tables"] }).catch(() => {});
                    await qc.refetchQueries({ queryKey: useInventoryBrowse ? ["catalog_tables"] : ["tables_list"] }).catch(() => {});
                    if (errors.length > 0) {
                      toast({
                        title: "Sync completed with errors",
                        description: `Found ${totalFound} table(s). ${errors.join("; ")}`,
                        variant: "destructive",
                      });
                    } else {
                      toast({
                        title: "Tables synced",
                        description:
                          totalFound > 0
                            ? `Found ${totalFound} table(s) from datasources.`
                            : "No tables found. Ensure connection is tested in Integrations.",
                      });
                    }
                  } catch (e: unknown) {
                    toast({ title: "Sync failed", description: errMsg(e), variant: "destructive" });
                  } finally {
                    clearTimeout(timeoutId);
                    setIsAutoDiscovering(false);
                  }
                }}
              >
                <RefreshCw className={cn("mr-2 h-4 w-4", isAutoDiscovering && "animate-spin")} />
                Sync Tables
              </Button>
            )}

            {useInventoryBrowse && (
              <div className="flex flex-col items-end gap-1">
                <Button
                  className="h-9"
                  variant="secondary"
                  disabled={catalogRefreshing || !canSyncAny}
                  onClick={async () => {
                    setCatalogRefreshing(true);
                    setCatalogScanPhase("running");
                    try {
                      const targets: CatalogConnTarget[] = [];
                      const jobs: Promise<unknown>[] = [];
                      const add = (ds: DatasourceKey, ids: string[] | undefined) => {
                        (ids ?? []).forEach((id) => {
                          targets.push({ ds, connectionId: id });
                          jobs.push(refreshCatalog(ds, id));
                        });
                      };
                      if (filterDs === "all" || filterDs === "snowflake") add("snowflake", activeConnectionId?.snowflake);
                      if (filterDs === "all" || filterDs === "databricks") add("databricks", activeConnectionId?.databricks);
                      if (filterDs === "all" || filterDs === "bigquery") add("bigquery", activeConnectionId?.bigquery);
                      if (!jobs.length) {
                        toast({ title: "No connection", description: "Select a connection first.", variant: "destructive" });
                        setCatalogScanPhase("idle");
                        return;
                      }
                      await Promise.all(jobs);
                      toast({
                        title: "Catalog refresh started",
                        description: "Scanning warehouse metadata…",
                      });
                      const outcome = await waitForCatalogScans(targets);
                      await qc.invalidateQueries({ queryKey: ["catalog_tables"] });
                      await qc.invalidateQueries({ queryKey: ["catalog-summary"] });
                      setCatalogScanPhase(outcome === "success" ? "success" : outcome);
                      if (outcome === "success") {
                        const summaries = await Promise.all(
                          targets.map((t) => getCatalogSummary(t.ds, t.connectionId).catch(() => null)),
                        );
                        const total = summaries.reduce((n, s) => n + (s?.table_count ?? 0), 0);
                        toast({
                          title: "Catalog refresh complete",
                          description: `Inventory updated (${total} table${total !== 1 ? "s" : ""} across selected connections).`,
                        });
                      } else if (outcome === "failed") {
                        toast({
                          title: "Catalog refresh failed",
                          description: "Check backend logs or Integrations connection test status.",
                          variant: "destructive",
                        });
                      } else {
                        toast({
                          title: "Catalog refresh still running",
                          description:
                            "The scan is taking longer than expected. The tree will update when it finishes; check backend logs.",
                          variant: "default",
                        });
                      }
                    } catch (e: unknown) {
                      setCatalogScanPhase("failed");
                      toast({
                        title: "Refresh failed",
                        description: e instanceof Error ? e.message : "Could not start catalog refresh.",
                        variant: "destructive",
                      });
                    } finally {
                      setCatalogRefreshing(false);
                    }
                  }}
                >
                  {catalogRefreshing ? (
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  ) : (
                    <RefreshMicroIcon className="mr-2 h-4 w-4" />
                  )}
                  Refresh inventory
                </Button>

                {(catalogRefreshing || catalogScanPhase === "running") && (
                  <span className="text-xs text-primary font-medium flex items-center gap-1.5">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Scanning inventory…
                  </span>
                )}

                {!catalogRefreshing &&
                  catalogScanPhase !== "running" &&
                  catalogSummaryQuery.data?.last_discovered_at && (
                    <span className="text-xs text-muted-foreground" title={catalogSummaryQuery.data.last_discovered_at}>
                      Last inventory:{" "}
                      {formatLastRun(catalogSummaryQuery.data.last_discovered_at)}
                      {catalogSummaryQuery.data.table_count != null
                        ? ` · ${catalogSummaryQuery.data.table_count} tables`
                        : ""}
                    </span>
                  )}
              </div>
            )}
          </div>
        </header>

        <div className="flex-1 min-h-0 overflow-y-auto min-w-0">
        <section className="grid min-h-0 grid-cols-1 gap-3.5 lg:grid-cols-[270px_1fr] lg:min-h-[calc(100vh-11rem)]">
          <Card className="min-h-0 h-full flex flex-col">
            <CardHeader className="flex flex-row items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <CardTitle className="text-sm font-semibold">
                    {filterDs === "all" ? "Table List" : `${DS_LABEL[filterDs]} Tables`}
                  </CardTitle>
                  {tablesLoading && (
                    <span className="flex items-center gap-1.5 text-xs text-muted-foreground shrink-0" title={isAutoDiscovering ? "Syncing tables..." : "Fetching tables from backend..."}>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>{isAutoDiscovering ? "Syncing…" : "Loading…"}</span>
                    </span>
                  )}
                  {!tablesLoading && warehouseDiscoveryFetching && (
                    <span className="flex items-center gap-1.5 text-xs text-muted-foreground shrink-0" title="Refreshing warehouse table list in background">
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Discovering…</span>
                    </span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {useInventoryBrowse
                    ? catalogScanPhase === "running" || catalogRefreshing
                      ? "Updating catalog inventory from warehouse…"
                      : "From catalog inventory (fast browse — refresh to sync metadata)"
                    : filterDs === "all"
                      ? "From stored configs (no hard-coded tables)"
                      : `Showing items for ${DS_LABEL[filterDs]}`}
                </p>
              </div>
              {groupedByDatasource.length > 0 && !tablesLoading && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-muted-foreground"
                  onClick={() => {
                    const allDbKeys = new Set<string>();
                    const allConnKeys = new Set<string>();
                    for (const dsGroup of groupedByDatasource) {
                      for (const conn of dsGroup.connections) {
                        allConnKeys.add(conn.connectionId);
                        for (const db of conn.databases) {
                          allDbKeys.add(`${conn.connectionId}:${db.database}`);
                        }
                      }
                    }
                    if (expandedDatabases.size === allDbKeys.size) {
                      setExpandedDatabases(new Set());
                      setExpandedSchemas(new Set());
                      setExpandedConnections(new Set());
                    } else {
                      setExpandedConnections(allConnKeys);
                      setExpandedDatabases(allDbKeys);
                      const allSchemaKeys = new Set<string>();
                      for (const dsGroup of groupedByDatasource) {
                        for (const conn of dsGroup.connections) {
                          for (const db of conn.databases) {
                            const dbKey = `${conn.connectionId}:${db.database}`;
                            for (const sch of db.schemas) {
                              allSchemaKeys.add(`${dbKey}:${sch.schema}`);
                            }
                          }
                        }
                      }
                      setExpandedSchemas(allSchemaKeys);
                    }
                  }}
                >
                  {expandedDatabases.size > 0 ? "Collapse All" : "Expand All"}
                </Button>
              )}
            </CardHeader>
            <CardContent className="min-h-0 flex-1 p-0">
              <ScrollArea className="h-[min(70vh,720px)] lg:h-[min(calc(100vh-12rem),720px)]">
                <div className="p-3">
                  {tablesLoading && groupedByDatasource.length === 0 && (
                    <div className="flex items-center justify-center py-8 text-sm text-muted-foreground">
                      <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
                      {isAutoDiscovering ? "Syncing tables..." : "Loading tables..."}
                    </div>
                  )}
                  {groupedByDatasource.length > 0 && groupedByDatasource.map((dsGroup) => {
                    const totalTables = dsGroup.connections.reduce((sum, conn) =>
                      sum + conn.databases.reduce((dsum, db) =>
                        dsum + db.schemas.reduce((s, sch) => s + sch.tables.length, 0), 0
                      ), 0
                    );
                    return (
                      <div key={dsGroup.datasource} className="mb-5 last:mb-0">
                        {/* Datasource Header */}
                        <div className="mb-3 flex items-center justify-between rounded-lg border border-border/80 bg-muted/40 px-3 py-2.5 shadow-sm">
                          <div className="flex items-center gap-2">
                            <div className="text-sm font-bold text-foreground tracking-tight">
                              {DS_LABEL[dsGroup.datasource]}
                            </div>
                            <div className="text-[11px] text-muted-foreground bg-background/50 px-1.5 py-0.5 rounded border border-border/40">
                              {dsGroup.connections.length} connection{dsGroup.connections.length !== 1 ? "s" : ""}, {totalTables} table{totalTables !== 1 ? "s" : ""}
                            </div>
                          </div>
                        </div>

                        {/* Connections with expand/collapse */}
                        <div className="space-y-3 pl-1">
                          {dsGroup.connections.map((connGroup) => {
                            const connKey = connGroup.connectionId;
                            const isConnExpanded = expandedConnections.has(connKey);
                            const totalConnTables = connGroup.databases.reduce((sum, db) =>
                              sum + db.schemas.reduce((s, sch) => s + sch.tables.length, 0), 0
                            );

                            return (
                              <Collapsible
                                key={connKey}
                                open={isConnExpanded}
                                onOpenChange={(open) => {
                                  const newExpanded = new Set(expandedConnections);
                                  if (open) newExpanded.add(connKey);
                                  else newExpanded.delete(connKey);
                                  setExpandedConnections(newExpanded);
                                }}
                              >
                                <div className="rounded-lg border border-border/80 bg-muted/20 shadow-sm overflow-hidden transition-all hover:border-border">
                                  <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-2 text-left transition-colors hover:bg-muted/30">
                                    <div className="flex items-center gap-2 min-w-0">
                                      <ChevronRight className={cn("h-4 w-4 shrink-0 transition-transform text-muted-foreground", isConnExpanded && "rotate-90")} />
                                      <span className="text-sm font-semibold truncate text-foreground/90">{connGroup.connectionName}</span>
                                      <span className="text-[10px] text-muted-foreground bg-background/60 px-1.5 py-0.5 rounded border border-border/50 shrink-0">
                                        {totalConnTables} table{totalConnTables !== 1 ? "s" : ""}
                                      </span>
                                    </div>
                                  </CollapsibleTrigger>

                                  <CollapsibleContent>
                                    <div className="p-2 space-y-2 bg-background/40 border-t border-border/40">
                                      {connGroup.databases.map((dbGroup) => {
                                        const dbKey = `${connKey}:${dbGroup.database}`;
                                        const isDbExpanded = expandedDatabases.has(dbKey);
                                        const totalDbTables = dbGroup.schemas.reduce((sum, sch) => sum + sch.tables.length, 0);

                                        return (
                                          <Collapsible
                                            key={dbKey}
                                            open={isDbExpanded}
                                            onOpenChange={(open) => {
                                              const newExpanded = new Set(expandedDatabases);
                                              if (open) newExpanded.add(dbKey);
                                              else newExpanded.delete(dbKey);
                                              setExpandedDatabases(newExpanded);
                                            }}
                                          >
                                            <div className="rounded-lg border border-border/60 bg-card shadow-sm transition-shadow hover:shadow-sm">
                                              <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-2.5 text-left transition-colors hover:bg-muted/50 rounded-lg [&[data-state=open]]:rounded-b-none">
                                                <div className="flex items-center gap-2 min-w-0">
                                                  <ChevronRight className={cn("h-4 w-4 shrink-0 transition-transform text-muted-foreground", isDbExpanded && "rotate-90")} />
                                                  <span className="text-xs font-medium truncate">{dbGroup.database}</span>
                                                  <span className="text-[10px] text-muted-foreground shrink-0 opacity-70">
                                                    ({dbGroup.schemas.length} schema{dbGroup.schemas.length !== 1 ? "s" : ""}, {totalDbTables} table{totalDbTables !== 1 ? "s" : ""})
                                                  </span>
                                                </div>
                                              </CollapsibleTrigger>

                                              <CollapsibleContent>
                                                <div className="border-t border-border/60 bg-muted/5 px-2 py-2 space-y-2 rounded-b-lg">
                                                  {dbGroup.schemas.map((schemaGroup) => {
                                                    const schemaKey = `${dbKey}:${schemaGroup.schema}`;
                                                    const isSchemaExpanded = expandedSchemas.has(schemaKey);

                                                    return (
                                                      <Collapsible
                                                        key={schemaKey}
                                                        open={isSchemaExpanded}
                                                        onOpenChange={(open) => {
                                                          const newExpanded = new Set(expandedSchemas);
                                                          if (open) newExpanded.add(schemaKey);
                                                          else newExpanded.delete(schemaKey);
                                                          setExpandedSchemas(newExpanded);
                                                        }}
                                                      >
                                                        <div className="rounded-md border border-border/50 bg-background/80">
                                                          <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-2 text-left transition-colors hover:bg-muted/40 rounded-md">
                                                            <div className="flex items-center gap-2 min-w-0">
                                                              <ChevronRight className={cn("h-3.5 w-3.5 shrink-0 transition-transform text-muted-foreground", isSchemaExpanded && "rotate-90")} />
                                                              <span className="text-xs font-medium truncate">{schemaGroup.schema}</span>
                                                              <span className="text-[10px] text-muted-foreground shrink-0 opacity-70">
                                                                ({schemaGroup.tables.length} table{schemaGroup.tables.length !== 1 ? "s" : ""})
                                                              </span>
                                                            </div>
                                                          </CollapsibleTrigger>

                                                          <CollapsibleContent>
                                                            <div className="border-t border-border/40 bg-muted/10 px-2 py-2 max-h-[280px] overflow-y-auto rounded-b-md">
                                                              <div className="space-y-0.5">
                                                                {schemaGroup.tables.map((t) => {
                                                                  const active = selectedTable === t.fullName && selectedDs === dsGroup.datasource;
                                                                  return (
                                                                    <button
                                                                      key={t.fullName}
                                                                      type="button"
                                                                      className={cn(
                                                                        "flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-xs transition-colors",
                                                                        "hover:bg-muted/50",
                                                                        active ? "bg-primary/10 text-foreground font-medium ring-1 ring-primary/20" : "text-muted-foreground hover:text-foreground",
                                                                      )}
                                                                      onClick={() => {
                                                                        selectTableInCatalog(
                                                                          dsGroup.datasource,
                                                                          t.fullName,
                                                                          connGroup.connectionId,
                                                                        );
                                                                      }}
                                                                    >
                                                                      <span className="truncate">{t.name}</span>
                                                                      {active && <Check className="h-3.5 w-3.5 text-sky-600 shrink-0" />}
                                                                    </button>
                                                                  );
                                                                })}
                                                              </div>
                                                            </div>
                                                          </CollapsibleContent>
                                                        </div>
                                                      </Collapsible>
                                                    );
                                                  })}
                                                </div>
                                              </CollapsibleContent>
                                            </div>
                                          </Collapsible>
                                        );
                                      })}
                                    </div>
                                  </CollapsibleContent>
                                </div>
                              </Collapsible>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                  {!tablesLoading && groupedByDatasource.length === 0 && (
                    <div className="rounded-md border bg-muted/20 p-3 text-sm text-muted-foreground">
                      {useInventoryBrowse
                        ? 'No tables in catalog inventory yet. Click "Refresh inventory" or "Sync Tables" to discover tables (scan runs in the background).'
                        : 'No tables found yet. Select a connection above (Databricks, Snowflake, or BigQuery), then click "Sync Tables" to discover tables from your datasources.'}
                    </div>
                  )}
                </div>
              </ScrollArea>
            </CardContent>
          </Card>

          <section className="min-h-0 flex-1 overflow-hidden">
            {selectedCount === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-4 rounded-lg border-2 border-dashed bg-muted/20 p-12 text-center">
                <div className="flex bg-muted p-4 rounded-full">
                  <Layers className="h-10 w-10 text-muted-foreground" />
                </div>
                <div className="max-w-md space-y-2">
                  <h2 className="text-xl font-semibold tracking-tight">No Active Connection</h2>
                  <p className="text-sm text-muted-foreground">
                    Select at least one <strong>Named Connection</strong> from the dropdown above to view and manage table rules.
                  </p>
                  <div className="pt-4 flex justify-center gap-3">
                    <Button variant="outline" onClick={() => window.location.href = "/integrations"}>
                      Configure Connections
                    </Button>
                    <Button variant="default" onClick={() => refreshConnections()}>
                      Refresh List
                    </Button>
                  </div>
                  {isLoading && (
                    <p className="mt-4 text-xs animate-pulse text-primary flex items-center justify-center gap-2">
                      <RefreshCw className="h-3 w-3 animate-spin" />
                      Fetching connections from backend...
                    </p>
                  )}
                </div>
              </div>
            ) : (
              <Card className="flex h-full flex-col shadow-none border-none bg-transparent">
                <CardHeader className="py-2.5 px-0">
                  <CardTitle className="text-base font-semibold">Rule Management</CardTitle>
                  <p className="text-xs text-muted-foreground font-medium truncate mt-1">
                    {selectedTable ? (
                      <>Selected: <span className="text-foreground ml-1">{connections.find(c => c.id === selectedConnectionId)?.connection_name ? `${connections.find(c => c.id === selectedConnectionId)?.connection_name} | ` : ""}{selectedTable}</span></>
                    ) : null}
                  </p>
                </CardHeader>
                <CardContent className="min-h-0 flex-1 p-0 mt-3">
                  <Tabs value={activeTab} onValueChange={handleCatalogTabChange} className="flex min-h-0 flex-1 flex-col">
                    <TabsList className="sticky top-0 z-20 shrink-0 bg-slate-100/95 p-1 rounded-full min-h-9 h-auto flex-wrap w-full justify-start gap-0.5 backdrop-blur border border-slate-200/70">
                      <TabsTrigger value="overview" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold">Overview</TabsTrigger>
                      <TabsTrigger value="rules" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold">Rules</TabsTrigger>
                      <TabsTrigger value="suggest" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap">Suggest Rules</TabsTrigger>
                      <TabsTrigger value="quarantine" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap">Quarantine &amp; Actions</TabsTrigger>
                      <TabsTrigger value="anomalies" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap">Row Anomalies</TabsTrigger>
                      <TabsTrigger value="insights" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap">Insights &amp; Drift</TabsTrigger>
                      <TabsTrigger value="history" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap">Run History</TabsTrigger>
                      <TabsTrigger value="execution" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold">Execution</TabsTrigger>
                      <TabsTrigger value="add" className="data-[state=active]:bg-slate-900 data-[state=active]:text-white data-[state=active]:shadow-sm rounded-full px-2.5 py-1 text-[11px] font-semibold">Add</TabsTrigger>
                    </TabsList>

                    <TabsContent value="overview" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <OverviewTab
                        datasource={selectedDs}
                        tableName={selectedTable}
                        connectionId={selectedConnectionId}
                        columnsCount={availableColumns.length}
                        columnDetails={columnsQuery.data?.columns_details}
                        rulesCount={rules.length}
                        trendData={tableTrendQuery.data}
                        onBarClick={(status) => {
                          setHistoryFilter(status);
                          handleCatalogTabChange("history");
                        }}
                      />
                    </TabsContent>

                    <TabsContent value="history" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <React.Suspense fallback={TabLoadingFallback}>
                        <HistoryTab
                          datasource={selectedDs}
                          tableName={selectedTable}
                          rules={rules}
                          initialFilter={historyFilter}
                          connectionId={selectedConnectionId}
                          scheduledPollActive={scheduledRunHistoryPollActive}
                        />
                      </React.Suspense>
                    </TabsContent>


                    <TabsContent value="rules" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      {rulesQuery.isError && (
                        <div className="mb-3 rounded-md border bg-muted/20 p-3 text-sm text-muted-foreground">
                          {rulesQuery.error instanceof ApiError && rulesQuery.error.status === 408
                            ? "Rules are still loading from the warehouse (this can take up to 2 minutes on cold start). Tables remain selectable from cache."
                            : rulesQuery.error instanceof ApiError
                              ? `Could not load rules: ${rulesQuery.error.message}`
                              : "Could not load rules for this table. Check backend logs or retry."}
                        </div>
                      )}
                      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <Input
                          value={rulesSearch}
                          onChange={(e) => setRulesSearch(e.target.value)}
                          placeholder="Search rules by name, column, or expectation…"
                          className="h-9 max-w-md"
                        />
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-8 rounded-full px-3 text-xs gap-1.5"
                            disabled={!selectedTable}
                            onClick={openCreate}
                          >
                            <Plus className="h-3.5 w-3.5" />
                            Add Rule
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-8 rounded-full px-3 text-xs gap-1.5"
                            disabled={visibleRules.length === 0}
                            onClick={() => {
                              const payload = {
                                table_name: selectedTable,
                                datasource: selectedDs,
                                rules: rules.map((r) => r.raw),
                              };
                              const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
                              const url = URL.createObjectURL(blob);
                              const a = document.createElement("a");
                              a.href = url;
                              a.download = `${(selectedTable || "rules").replace(/[^a-zA-Z0-9._-]/g, "_")}-rules.json`;
                              a.click();
                              URL.revokeObjectURL(url);
                            }}
                          >
                            <DownloadMicroIcon className="h-3.5 w-3.5" />
                            Export Rules
                          </Button>
                          <Button
                            size="sm"
                            className="h-8 rounded-full bg-slate-900 text-white hover:bg-slate-800 px-3.5 text-xs gap-1.5"
                            disabled={!selectedTable || visibleRules.length === 0 || runningRuleId === "__ALL__"}
                            onClick={async () => {
                              if (!selectedTable || !selectedDs) return;
                              setRunningRuleId("__ALL__");
                              setRunningStartTime(Date.now());
                              try {
                                const cid = selectedConnectionId || "default";
                                const res = await triggerTableExecution(selectedDs, selectedTable, cid);
                                await invalidateTableExecutionQueries(qc, {
                                  datasource: selectedDs,
                                  tableName: selectedTable,
                                  connectionId: selectedConnectionId,
                                  rulesConnectionId: rulesQuery.data?.connection_id,
                                });
                                const totalCount = Array.isArray(res?.rule_results) ? res.rule_results.length : visibleRules.length;
                                const failedCount = Array.isArray(res?.rule_results)
                                  ? res.rule_results.filter((x: { status?: string }) => x.status === "FAIL" || x.status === "ERROR").length
                                  : 0;
                                toast({
                                  title: "Full Table Scan Completed",
                                  description: `Score: ${Math.round(Number(res?.table_score ?? res?.dq_score ?? 0))}% · ${totalCount - failedCount}/${totalCount} rules passed.`,
                                  variant: failedCount > 0 ? "destructive" : "default",
                                });
                              } catch (e) {
                                toast({
                                  title: "Table scan failed",
                                  description: e instanceof Error ? e.message : String(e),
                                  variant: "destructive",
                                });
                              } finally {
                                setRunningRuleId(null);
                                setRunningStartTime(null);
                              }
                            }}
                          >
                            {runningRuleId === "__ALL__" ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Play className="h-3.5 w-3.5" />
                            )}
                            Run All Rules
                          </Button>
                        </div>
                      </div>
                      <div className="grid grid-cols-[minmax(130px,1.4fr)_minmax(110px,1fr)_84px_64px_76px_64px_102px] gap-2 rounded-2xl border bg-slate-50/80 px-3 py-2 text-[11px] font-semibold text-slate-500">
                        <div>Rule name</div>
                        <div>Expectation</div>
                        <div>Column(s)</div>
                        <div>Severity</div>
                        <div>Last run</div>
                        <div>Status</div>
                        <div className="text-right">Actions</div>
                      </div>
                      <ScrollArea className="flex-1 overflow-auto">
                        <div className="divide-y rounded-2xl border mt-1.5 bg-white">
                          {visibleRules.map((r) => {
                            const open = !!expandedRules[r.id];
                            const ruleEditable = r.raw.is_editable !== false;
                            return (
                              <Collapsible key={r.id} open={open} onOpenChange={(o) => setExpandedRules((p) => ({ ...p, [r.id]: o }))}>
                                <div
                                  className={cn(
                                    "grid w-full grid-cols-[minmax(130px,1.4fr)_minmax(110px,1fr)_84px_64px_76px_64px_102px] items-center gap-2 px-3 py-2.5 text-sm",
                                    "hover:bg-slate-50/80",
                                    open && "bg-sky-50/30"
                                  )}
                                >
                                  <CollapsibleTrigger asChild>
                                    <button
                                      type="button"
                                      className="flex min-w-0 w-full items-center gap-2 text-left font-medium"
                                      title={r.name}
                                    >
                                      {open ? <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
                                      <span className="truncate">{r.name}</span>
                                      <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                                        v{r.raw.version ?? 1}
                                      </span>
                                      {r.raw.lifecycle_status && r.raw.lifecycle_status !== "ACTIVE" ? (
                                        <Badge variant="outline" className="shrink-0 text-[9px] uppercase px-1.5 py-0 h-4">
                                          {r.raw.lifecycle_status}
                                        </Badge>
                                      ) : null}
                                    </button>
                                  </CollapsibleTrigger>
                                  <div className="min-w-0 truncate text-xs text-slate-600" title={r.expectation}>{r.expectation}</div>
                                  <div className="min-w-0 truncate text-xs" title={r.column ?? ""}>{r.column ?? "-"}</div>
                                  <div className="text-xs text-muted-foreground">{r.severity}</div>

                                  {/* Last run: newest of execution history vs config last_run */}
                                  <div
                                    className="text-xs text-muted-foreground"
                                    title={
                                      resolveLastRunTs(
                                        executionByRuleId.get(r.id)?.execution_ts,
                                        r.raw.last_run,
                                      ) ?? undefined
                                    }
                                  >
                                    {formatLastRun(
                                      resolveLastRunTs(
                                        executionByRuleId.get(r.id)?.execution_ts,
                                        r.raw.last_run,
                                      ),
                                    )}
                                  </div>

                                  {/* Status column:Color-coded badges */}
                                  <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                                    {(() => {
                                      const ex = executionByRuleId.get(r.id);
                                      const status = normalizeRuleStatus(ex?.status || r.raw.last_status);

                                      if (!status) return <span className="text-xs text-muted-foreground">-</span>;
                                      const s = status;
                                      const isError = s === "ERROR";
                                      const isFail = s === "FAIL";
                                      const isPass = s === "PASS";
                                      const isSkipped = s === "SKIPPED";

                                      return (
                                        <Badge
                                          className={cn(
                                            "text-[10px] font-bold px-1.5 py-0 h-4 min-w-[45px] justify-center",
                                            isPass && "bg-green-600 hover:bg-green-700 text-white border-transparent",
                                            isFail && "bg-red-600 hover:bg-red-700 text-white border-transparent",
                                            isError && "bg-rose-700 hover:bg-rose-800 text-white border-transparent",
                                            isSkipped && "bg-slate-500 hover:bg-slate-600 text-white border-transparent"
                                          )}
                                        >
                                          {s}
                                        </Badge>
                                      );
                                    })()}
                                  </div>

                                  {/* Actions column */}
                                  <div className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className={cn(
                                        "h-8 w-8 shrink-0",
                                        runningRuleId === r.id ? "text-sky-600 animate-pulse" : "text-muted-foreground hover:text-sky-600"
                                      )}
                                      onClick={() => runRule(r)}
                                      disabled={runningRuleId !== null}
                                      title={
                                        runningRuleId === r.id
                                          ? `Running on Databricks… ${elapsedSeconds}s`
                                          : "Run rule now (live warehouse execution)"
                                      }
                                    >
                                      {runningRuleId === r.id ? (
                                        <RefreshCw className="h-4 w-4 animate-spin" />
                                      ) : (
                                        <Play className="h-4 w-4 fill-current" />
                                      )}
                                    </Button>
                                    <Switch
                                      checked={r.enabled}
                                      onCheckedChange={(checked) => toggleMut.mutate({ ruleId: r.id, enabled: checked })}
                                      className="h-4 w-7 data-[state=checked]:bg-primary scale-75"
                                      disabled={!ruleEditable}
                                      title={
                                        ruleEditable
                                          ? r.enabled
                                            ? "Disable rule"
                                            : "Enable rule"
                                          : "You cannot change this rule (created by another user)."
                                      }
                                    />
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className="h-8 w-8 shrink-0 text-muted-foreground hover:text-foreground"
                                      onClick={(e) => { e.stopPropagation(); openEdit(r); }}
                                      disabled={!ruleEditable}
                                      title={ruleEditable ? "Edit rule" : "You cannot edit this rule (created by another user)."}
                                    >
                                      <Pencil className="h-4 w-4" />
                                    </Button>
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className="h-8 w-8 shrink-0 text-muted-foreground hover:text-destructive"
                                      disabled={!ruleEditable}
                                      onClick={(e) => { e.stopPropagation(); if (confirm(`Are you sure you want to delete rule '${r.name}'?`)) deleteMut.mutate(r.id); }}
                                      title={ruleEditable ? "Delete rule" : "You cannot delete this rule (created by another user)."}
                                    >
                                      <Trash2 className="h-4 w-4" />
                                    </Button>
                                  </div>
                                </div>
                                <CollapsibleContent>
                                   <div className="bg-muted/10 border-t border-slate-100">
                                     <Tabs defaultValue="overview" className="w-full">
                                       <div className="px-4 pt-4 flex items-center justify-between border-b border-slate-100 bg-white/50">
                                          <TabsList className="h-8 bg-slate-100/50 p-0.5 rounded-lg border border-slate-200/60 shadow-sm">
                                             <TabsTrigger value="overview" className="text-[10px] uppercase font-black tracking-widest h-7 data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Overview</TabsTrigger>
                                             <TabsTrigger value="json" className="text-[10px] uppercase font-black tracking-widest h-7 data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Configuration (JSON)</TabsTrigger>
                                             <TabsTrigger value="history" className="text-[10px] uppercase font-black tracking-widest h-7 data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Run History</TabsTrigger>
                                          </TabsList>
                                          
                                          <div className="flex gap-2">
                                             <Button 
                                               size="sm" 
                                               variant="outline" 
                                               className="border-slate-200 font-black uppercase text-[10px] tracking-widest h-7 px-3 bg-white hover:bg-slate-50"
                                               onClick={(e) => { e.stopPropagation(); openEdit(r); }}
                                             >
                                                <Pencil className="mr-1.5 h-3 w-3" /> Edit Config
                                             </Button>
                                             <Button 
                                               size="sm" 
                                               className="bg-sky-600 hover:bg-blue-700 text-white font-black uppercase text-[10px] tracking-widest h-7 px-3"
                                               onClick={() => runRule(r)}
                                               disabled={runningRuleId !== null}
                                             >
                                                {runningRuleId === r.id ? <RefreshCw className="mr-1.5 h-3 w-3 animate-spin" /> : <Play className="mr-1.5 h-3 w-3 fill-current" />}
                                                {runningRuleId === r.id ? `Running… ${elapsedSeconds}s` : "Run Now"}
                                             </Button>
                                          </div>
                                       </div>

                                       <TabsContent value="overview" className="m-0 p-4">
                                          <div className="flex flex-col md:flex-row gap-6 justify-between items-start">
                                             <div className="space-y-4 flex-1 min-w-0">
                                                <div className="grid grid-cols-2 md:grid-cols-3 gap-6">
                                                   <div className="space-y-1">
                                                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Expectation</div>
                                                      <div className="text-xs font-mono font-bold text-sky-600 truncate">{r.expectation}</div>
                                                   </div>
                                                   <div className="space-y-1">
                                                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Severity</div>
                                                      <Badge className={cn(
                                                         "h-5 text-[9px] font-black uppercase px-2",
                                                         r.severity === "High" ? "bg-red-50 text-red-700 border-red-100" :
                                                         r.severity === "Medium" ? "bg-amber-50 text-amber-700 border-amber-100" : "bg-blue-50 text-blue-700 border-blue-100"
                                                      )}>
                                                         {r.severity}
                                                      </Badge>
                                                   </div>
                                                   <div className="space-y-1">
                                                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Confidence</div>
                                                      <div className="text-[11px] font-bold text-slate-700">{(r.raw.meta?.confidence as string) || 'HIGH'}</div>
                                                   </div>
                                                </div>

                                                <div className="bg-white/60 p-3 rounded-xl border border-slate-100 shadow-sm">
                                                   <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest mb-1.5">Domain Reason</div>
                                                   <p className="text-xs text-slate-600 font-medium leading-relaxed italic">
                                                      {String(r.raw.explanation || r.raw.meta?.reason || "No automated explanation available for this rule configuration.")}
                                                   </p>
                                                </div>
                                             </div>

                                             <div className="w-full md:w-auto shrink-0 flex flex-col gap-2">
                                                {executionByRuleId.get(r.id)?.status === "ERROR" && (
                                                   <div className="rounded-xl border-2 border-red-100 bg-red-50/50 p-4 w-full md:w-64">
                                                      <div className="flex items-center gap-2 text-red-700 mb-2">
                                                         <AlertCircle className="h-4 w-4" />
                                                         <span className="text-[10px] font-black uppercase tracking-tight">System Error Detail</span>
                                                      </div>
                                                      <div className="text-[10px] font-mono text-red-600 line-clamp-3 mb-2 opacity-80">
                                                         {String((executionByRuleId.get(r.id)?.details as any)?.error || (executionByRuleId.get(r.id)?.details as any)?.exception || 'Unknown execution failure')}
                                                      </div>
                                                      <Button
                                                         variant="link"
                                                         size="sm"
                                                         className="h-auto p-0 text-[10px] font-black text-red-700 uppercase"
                                                         onClick={() => setErrorDetailsRuleId(r.id)}
                                                      >
                                                         Full diagnostics →
                                                      </Button>
                                                   </div>
                                                )}
                                             </div>
                                          </div>
                                       </TabsContent>

                                       <TabsContent value="json" className="m-0 p-4">
                                          <div className="rounded-xl border border-slate-100 bg-slate-950 overflow-hidden shadow-2xl">
                                             <div className="flex items-center justify-between px-3 py-2 bg-slate-900 border-b border-slate-800">
                                                <div className="flex items-center gap-2">
                                                   <div className="flex gap-1">
                                                      <div className="w-2 h-2 rounded-full bg-red-500/50" />
                                                      <div className="w-2 h-2 rounded-full bg-amber-500/50" />
                                                      <div className="w-2 h-2 rounded-full bg-green-500/50" />
                                                   </div>
                                                   <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Rule Definition (read-only)</span>
                                                </div>
                                                <Badge variant="outline" className="text-[9px] border-slate-700 text-slate-400 font-mono">Sent to GX Engine</Badge>
                                             </div>
                                             <ScrollArea className="h-[200px] w-full">
                                                <pre className="p-4 text-[11px] font-mono text-blue-300 overflow-auto selection:bg-blue-500/30">
                                                   {JSON.stringify(r.raw, null, 2)}
                                                </pre>
                                             </ScrollArea>
                                          </div>
                                       </TabsContent>

                                       <TabsContent value="history" className="m-0 bg-white/30">
                                          <div className="h-[250px] w-full">
                                             <React.Suspense fallback={TabLoadingFallback}>
                                               <HistoryTab 
                                                  datasource={selectedDs} 
                                                  tableName={selectedTable} 
                                                  rules={[r]} 
                                                  connectionId={selectedConnectionId}
                                                  initialFilter={null}
                                                  detailMode="inline"
                                               />
                                             </React.Suspense>
                                          </div>
                                       </TabsContent>
                                     </Tabs>
                                   </div>
                                 </CollapsibleContent>
                              </Collapsible>
                             );
                           })}
                           {rulesQuery.isLoading && !rulesQuery.isPlaceholderData && (
                             <div className="px-3 py-3 text-sm text-muted-foreground">Loading…</div>
                           )}
                           {!rulesQuery.isLoading && rules.length === 0 && !rulesQuery.isError && (
                            <div className="px-3 py-3 text-sm text-muted-foreground">No rules yet.</div>
                          )}
                        </div>
                      </ScrollArea>
                    </TabsContent>

                    <TabsContent value="execution" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <div className="space-y-4">
                        <Card className="shadow-none">
                          <CardHeader className="pb-2">
                            <CardTitle className="text-sm flex items-center gap-2">
                              <Calendar className="h-4 w-4" />
                              Table schedule
                            </CardTitle>
                            <p className="text-xs text-muted-foreground">
                              Run all enabled rules for this table at the scheduled time. Results are stored and available in history.
                            </p>
                          </CardHeader>
                          <CardContent className="space-y-3">
                            {scheduleQuery.isError ? (
                              <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive space-y-1">
                                <p className="font-medium">Could not load schedule</p>
                                <p className="text-xs font-normal text-destructive/90 break-words">
                                  {scheduleQuery.error instanceof ApiError
                                    ? scheduleQuery.error.message
                                    : scheduleQuery.error instanceof Error
                                      ? scheduleQuery.error.message
                                      : String(scheduleQuery.error)}
                                </p>
                              </div>
                            ) : scheduleQuery.isLoading ? (
                              <div className="text-sm text-muted-foreground">Loading schedule…</div>
                            ) : !scheduleQuery.data ? (
                              <div className="text-sm text-muted-foreground">No schedule set for this table.</div>
                            ) : !scheduleDocumentSaved(scheduleQuery.data) ? (
                              <div className="rounded-md border border-dashed border-muted-foreground/30 bg-muted/10 px-3 py-3 text-sm text-muted-foreground">
                                <p className="font-medium text-foreground">No saved schedule</p>
                                <p className="mt-1 text-xs">
                                  This table is not on the scheduler until you configure timing below and choose{" "}
                                  <span className="font-semibold text-foreground">Save schedule</span>.
                                </p>
                              </div>
                            ) : (
                              <div className="rounded-md border bg-muted/30 px-3 py-3 text-sm space-y-3">
                                <div className="flex flex-wrap items-center gap-2">
                                  <Badge
                                    variant={scheduleQuery.data.enabled !== false ? "default" : "secondary"}
                                    className="text-[10px] font-semibold uppercase tracking-wide"
                                  >
                                    {scheduleQuery.data.enabled !== false
                                      ? "Table rules scheduled"
                                      : "Schedule saved · disabled"}
                                  </Badge>
                                  {scheduleQuery.data.enabled !== false && (
                                    <span className="text-xs text-muted-foreground">
                                      Enabled rules run automatically on this cadence.
                                    </span>
                                  )}
                                </div>
                                <div className="text-xs leading-relaxed text-foreground/90">
                                  <span className="text-muted-foreground">Cadence:</span>{" "}
                                  <strong>{scheduleQuery.data.frequency ?? "daily"}</strong>
                                  {scheduleQuery.data.frequency !== "hourly" && (
                                    <>
                                      {" "}
                                      at <strong>{scheduleQuery.data.time ?? "—"}</strong>
                                    </>
                                  )}
                                  {scheduleQuery.data.frequency === "weekly" && (
                                    <>
                                      {" "}
                                      (day <strong>{scheduleQuery.data.day_of_week ?? "0"}</strong>)
                                    </>
                                  )}
                                  <span className="text-muted-foreground"> · </span>
                                  <strong>{scheduleQuery.data.timezone ?? "UTC"}</strong>
                                  {scheduleQuery.data.updated_at &&
                                    (() => {
                                      const rel = safeFormatDistanceToNow(scheduleQuery.data.updated_at);
                                      if (!rel) return null;
                                      return (
                                        <>
                                          <span className="text-muted-foreground"> · </span>
                                          <span className="text-muted-foreground">Saved {rel}</span>
                                        </>
                                      );
                                    })()}
                                </div>
                                {(() => {
                                  const dep = scheduleQuery.data.dependency_config;
                                  const { jobActive, jobId, provider, depType, windowHours } =
                                    summarizeScheduleDependencies(dep);
                                  if (!jobActive) {
                                    return (
                                      <p className="text-xs text-muted-foreground">
                                        No external job gate — runs on schedule when the app scheduler is on
                                        (unless blocked globally).
                                      </p>
                                    );
                                  }
                                  return (
                                    <div className="space-y-1.5">
                                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                                        Dependencies
                                      </p>
                                      <div className="flex flex-wrap gap-2">
                                        <Badge
                                          variant="outline"
                                          className="max-w-full truncate font-normal text-xs border-blue-200 bg-blue-50/90 text-blue-950 dark:border-blue-800 dark:bg-blue-950/50 dark:text-blue-50"
                                          title={jobId}
                                        >
                                          {provider ?? "Job"} {depType ? `· ${depType}` : ""} · {jobId} · {windowHours}h window
                                        </Badge>
                                      </div>
                                    </div>
                                  );
                                })()}
                              </div>
                            )}
                            <div className="flex flex-wrap items-center gap-3">
                              <div className="flex items-center gap-2">
                                <Switch id="schedule-enabled" checked={scheduleEnabled} onCheckedChange={setScheduleEnabled} />
                                <Label htmlFor="schedule-enabled" className="text-sm">Enabled</Label>
                              </div>
                              <div className="flex items-center gap-2">
                                <Label className="text-sm whitespace-nowrap">Frequency</Label>
                                <Select value={scheduleFrequency} onValueChange={(v) => setScheduleFrequency(v as "daily" | "hourly" | "weekly" | "custom")}>
                                  <SelectTrigger className="w-[120px]">
                                    <SelectValue />
                                  </SelectTrigger>
                                  <SelectContent>
                                    <SelectItem value="daily">Daily</SelectItem>
                                    <SelectItem value="hourly">Hourly</SelectItem>
                                    <SelectItem value="weekly">Weekly</SelectItem>
                                    <SelectItem value="custom">Custom</SelectItem>
                                  </SelectContent>
                                </Select>
                              </div>
                              {scheduleFrequency !== "hourly" && (
                                <div className="flex items-center gap-2">
                                  <Label className="text-sm whitespace-nowrap">Time (HH:MM)</Label>
                                  <Input type="time" value={scheduleTime} onChange={(e) => setScheduleTime(e.target.value)} className="w-[120px]" />
                                </div>
                              )}
                              {scheduleFrequency === "weekly" && (
                                <div className="flex items-center gap-2">
                                  <Label className="text-sm whitespace-nowrap">Day</Label>
                                  <Select value={scheduleDayOfWeek} onValueChange={setScheduleDayOfWeek}>
                                    <SelectTrigger className="w-[100px]">
                                      <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                      <SelectItem value="0">Sun</SelectItem>
                                      <SelectItem value="1">Mon</SelectItem>
                                      <SelectItem value="2">Tue</SelectItem>
                                      <SelectItem value="3">Wed</SelectItem>
                                      <SelectItem value="4">Thu</SelectItem>
                                      <SelectItem value="5">Fri</SelectItem>
                                      <SelectItem value="6">Sat</SelectItem>
                                    </SelectContent>
                                  </Select>
                                </div>
                              )}
                              {scheduleFrequency === "custom" && (
                                <div className="flex items-center gap-2">
                                  <Label className="text-sm whitespace-nowrap">Cron</Label>
                                  <Input
                                    placeholder="0 2 * * *"
                                    value={scheduleCronExpression}
                                    onChange={(e) => setScheduleCronExpression(e.target.value)}
                                    className="w-[140px] font-mono text-xs"
                                  />
                                </div>
                              )}
                              <div className="flex items-center gap-2">
                                <Label className="text-sm whitespace-nowrap">Timezone</Label>
                                <Select value={scheduleTimezone} onValueChange={setScheduleTimezone}>
                                  <SelectTrigger className="w-[180px]">
                                    <SelectValue />
                                  </SelectTrigger>
                                  <SelectContent>
                                    <SelectItem value="UTC">UTC</SelectItem>
                                    <SelectItem value="America/New_York">America/New_York</SelectItem>
                                    <SelectItem value="America/Los_Angeles">America/Los_Angeles</SelectItem>
                                    <SelectItem value="America/Chicago">America/Chicago</SelectItem>
                                    <SelectItem value="Europe/London">Europe/London</SelectItem>
                                    <SelectItem value="Europe/Paris">Europe/Paris</SelectItem>
                                    <SelectItem value="Asia/Kolkata">Asia/Kolkata</SelectItem>
                                    <SelectItem value="Asia/Tokyo">Asia/Tokyo</SelectItem>
                                    <SelectItem value="Australia/Sydney">Australia/Sydney</SelectItem>
                                  </SelectContent>
                                </Select>
                              </div>
                            </div>

                            {selectedDs && (
                              <div className="space-y-4">
                                {/* Upstream Table Health (informational from lineage) */}
                                <div className="rounded-md border border-blue-200 bg-blue-50/10 p-4 space-y-3">
                                  <div className="flex items-start justify-between gap-3">
                                    <div className="space-y-0.5">
                                      <Label className="text-sm font-semibold flex items-center gap-2">
                                        <Database className="h-4 w-4 text-sky-600" />
                                        Upstream Table Health
                                      </Label>
                                      <p className="text-xs text-muted-foreground">
                                        Upstream tables from lineage and their latest DQ rule outcomes (informational only — does not block scheduled runs).
                                      </p>
                                    </div>
                                    <Button
                                      type="button"
                                      variant="outline"
                                      size="sm"
                                      className="h-8 shrink-0 text-xs"
                                      onClick={() => upstreamHealthQuery.refetch()}
                                      disabled={upstreamHealthQuery.isFetching}
                                    >
                                      <RefreshCw className={cn("h-3 w-3 mr-1", upstreamHealthQuery.isFetching && "animate-spin")} />
                                      Refresh
                                    </Button>
                                  </div>

                                  {upstreamHealthQuery.isPending && !upstreamHealthQuery.data ? (
                                    <p className="text-xs text-muted-foreground">Loading upstream health from lineage…</p>
                                  ) : upstreamHealthQuery.isError ? (
                                    <div className="space-y-1 text-xs">
                                      <p className="text-destructive">Could not load upstream health.</p>
                                      {upstreamHealthQuery.error instanceof ApiError ? (
                                        <p className="text-muted-foreground font-mono text-[10px] break-all">
                                          HTTP {upstreamHealthQuery.error.status} — {upstreamHealthQuery.error.message}
                                        </p>
                                      ) : upstreamHealthQuery.error instanceof Error ? (
                                        <p className="text-muted-foreground font-mono text-[10px]">{upstreamHealthQuery.error.message}</p>
                                      ) : null}
                                      <p className="text-muted-foreground text-[10px]">
                                        If this was a timeout: the panel no longer calls Unity Catalog from the HTTP request (use lineage sync / Redis–Firestore snapshots). Restart the backend after updating. For large upstream sets, counts use run summary fields when available.
                                      </p>
                                    </div>
                                  ) : upstreamHealthQuery.data?.lineage_empty ? (
                                    <p className="text-xs text-muted-foreground">
                                      No upstream tables found in lineage for this table. Run lineage sync if you expect dependencies.
                                    </p>
                                  ) : (upstreamHealthQuery.data?.upstream?.length ?? 0) === 0 ? (
                                    <p className="text-xs text-muted-foreground">No upstream tables to display.</p>
                                  ) : (
                                    <div className="space-y-2">
                                      {upstreamHealthQuery.data?.lineage_truncated && (
                                        <p className="text-[10px] text-amber-800 bg-amber-50 border border-amber-100 rounded-md px-2 py-1.5">
                                          Showing the first {upstreamHealthQuery.data?.upstream_max_shown ?? 40} upstream tables only (cap for performance).
                                        </p>
                                      )}
                                    <div className="rounded-md border border-slate-200 bg-white divide-y max-h-[220px] overflow-y-auto">
                                      {upstreamHealthQuery.data!.upstream.map((row) => {
                                        const shortName = row.table_name.split(".").slice(-2).join(".") || row.table_name;
                                        const failLabel = row.missing_run
                                          ? "no run"
                                          : `fail (${row.failed}/${row.total})`;
                                        const failTone =
                                          row.missing_run
                                            ? "text-slate-500"
                                            : row.failed > 0
                                              ? "text-red-700 font-semibold"
                                              : "text-emerald-700 font-semibold";
                                        return (
                                          <div
                                            key={row.table_name}
                                            className="flex items-center justify-between gap-3 px-3 py-2 text-xs"
                                            title={row.table_name}
                                          >
                                            <span className="truncate font-medium text-slate-800">{shortName}</span>
                                            <span className={cn("shrink-0 tabular-nums", failTone)}>{failLabel}</span>
                                          </div>
                                        );
                                      })}
                                    </div>
                                    </div>
                                  )}
                                </div>

                                  <React.Suspense fallback={TabLoadingFallback}>
                                    <ScheduleDependencySection
                                      datasource={selectedDs}
                                      tableName={selectedTable}
                                      connectionId={selectedConnectionId || undefined}
                                      value={dependencyFields}
                                      onChange={setDependencyFields}
                                      onValidatedChange={setDependencyValidated}
                                    />
                                  </React.Suspense>
                          </div>
                        )}

                        {dependencyFields.enabled && (
                          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 flex items-start gap-3 shadow-2xl animate-in fade-in slide-in-from-bottom-2 duration-500">
                            <ShieldAlert className="h-5 w-5 text-blue-400 mt-0.5 shrink-0" />
                            <div className="text-[11px] text-slate-300 leading-relaxed font-medium">
                              <div className="text-blue-400 font-black uppercase tracking-widest text-[9px] mb-1">Execution Guard Condition</div>
                              Sentinel will verify the configured dependency succeeded within the last{" "}
                              {dependencyFields.validation_window_hours} hours before triggering this table&apos;s rules.
                            </div>
                          </div>
                        )}

                            <div className="flex items-center gap-3 pt-2">
                              <Button
                                size="sm"
                                onClick={() => {
                                  if (dependencyFields.enabled && !dependencyValidated) {
                                    toast({
                                      title: "Validate dependency first",
                                      description:
                                        "Use Validate Dependency to confirm the identifier exists before saving.",
                                      variant: "destructive",
                                    });
                                    return;
                                  }
                                  scheduleMut.mutate();
                                }}
                                disabled={scheduleMut.isPending || !selectedTable}
                              >
                                Save schedule
                              </Button>
                              {scheduleQuery.data && (
                                <Button size="sm" variant="outline" onClick={() => deleteScheduleMut.mutate()} disabled={deleteScheduleMut.isPending}>
                                  Remove schedule
                                </Button>
                              )}
                            </div>
                            <Button variant="ghost" size="sm" onClick={() => setSchedulerJobsOpen(true)}>
                              View all scheduled jobs
                            </Button>
                          </CardContent>
                        </Card>

                        <Card className="shadow-none">
                          <CardHeader className="pb-2">
                            <CardTitle className="text-sm">Trend (last 7 days)</CardTitle>
                            <p className="text-xs text-muted-foreground">
                              Select a rule to view its execution trend, or view table-level trends below.
                            </p>
                          </CardHeader>
                          <CardContent className="space-y-3">
                            <div className="flex flex-wrap items-center gap-2">
                              <Label className="text-sm whitespace-nowrap">Rule</Label>
                              <Select
                                value={executionTabRuleId || "__table__"}
                                onValueChange={(v) => setExecutionTabRuleId(v === "__table__" ? "" : v)}
                              >
                                <SelectTrigger className="w-[280px]">
                                  <SelectValue placeholder="Table-level trend" />
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value="__table__">Table-level (DQ score & failed count)</SelectItem>
                                  {(rulesQuery.data?.rules ?? [])
                                    .filter((r) => r.enabled !== false)
                                    .map((r) => (
                                      <SelectItem key={r.rule_id ?? r.expectation} value={r.rule_id ?? r.expectation ?? ""}>
                                        {displayRuleName(r)} — {r.expectation}
                                      </SelectItem>
                                    ))}
                                </SelectContent>
                              </Select>
                            </div>
                            {executionTabRuleId ? (
                              executionTabRuleHistoryQuery.data?.trend?.length ? (
                                <div className="h-[240px]">
                                  <ResponsiveContainer width="100%" height="100%">
                                    <LineChart data={executionTabRuleHistoryQuery.data.trend.map((t) => ({ ...t, date: t.date ?? "" }))}>
                                      <CartesianGrid strokeDasharray="3 3" />
                                      <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                                      <YAxis tick={{ fontSize: 10 }} />
                                      <Tooltip formatter={(value: number) => [value, "Unexpected"]} />
                                      <Line type="monotone" dataKey="unexpected" stroke="hsl(var(--destructive))" name="Unexpected" strokeWidth={2} dot={{ r: 3 }} />
                                    </LineChart>
                                  </ResponsiveContainer>
                                </div>
                              ) : executionTabRuleHistoryQuery.isLoading ? (
                                <div className="flex h-[200px] items-center justify-center text-sm text-muted-foreground">Loading trendâ€¦</div>
                              ) : (
                                <div className="flex h-[200px] items-center justify-center rounded-md border bg-muted/20 text-sm text-muted-foreground">
                                  No history for this rule yet. Run table checks to populate.
                                </div>
                              )
                            ) : (
                              <div className="space-y-4">
                                {tableTrendQuery.data?.stats_trend?.length ? (
                                  <div className="h-[200px]">
                                    <ResponsiveContainer width="100%" height="100%">
                                      <BarChart data={tableTrendQuery.data.stats_trend} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
                                        <XAxis dataKey="date" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={(v) => v.split('-').slice(1).join('/')} />
                                        <YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
                                        <Tooltip cursor={{ fill: 'hsl(var(--muted)/0.2)' }} />
                                        <Legend iconType="circle" wrapperStyle={{ fontSize: '10px' }} />
                                        <Bar dataKey="pass_count" name="Passed" stackId="a" fill="#10b981" radius={[0, 0, 0, 0]} />
                                        <Bar dataKey="fail_count" name="Failed" stackId="a" fill="#ef4444" radius={[0, 0, 0, 0]} />
                                        <Bar dataKey="skip_count" name="Skipped" stackId="a" fill="#94a3b8" radius={[0, 0, 0, 0]} />
                                        <Bar dataKey="untracked_count" name="Pending" stackId="a" fill="#e2e8f0" radius={[4, 4, 0, 0]} />
                                      </BarChart>
                                    </ResponsiveContainer>
                                  </div>
                                ) : (
                                  <div className="flex h-[200px] items-center justify-center rounded-md border bg-muted/20 text-sm text-muted-foreground">
                                    No status trend yet. Run table checks to populate.
                                  </div>
                                )}
                              </div>
                            )}
                          </CardContent>
                        </Card>
                      </div>
                    </TabsContent>

                    <TabsContent value="add" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <div className="grid h-full place-items-center rounded-md border bg-card p-6 text-center">
                        <div className="max-w-md">
                          <div className="text-sm font-medium">Dynamic rule builder</div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            Available columns are fetched from the warehouse when possible.
                            {columnsQuery.isLoading && <span className="block mt-1"> (Loading columns...)</span>}
                            {columnsQuery.error && (
                              <span className="block mt-1 text-destructive"> (Failed to load columns - check backend logs)</span>
                            )}
                            {!columnsQuery.isLoading &&
                              !columnsQuery.error &&
                              availableColumns.length === 0 &&
                              selectedTable &&
                              (columnsQuery.data as { error?: string; details?: string } | undefined)?.error && (
                                <span className="block mt-1 text-destructive">
                                  {" "}
                                  ({String((columnsQuery.data as { error?: string }).error)}
                                  {(columnsQuery.data as { details?: string }).details
                                    ? `: ${String((columnsQuery.data as { details?: string }).details).slice(0, 240)}`
                                    : ""}
                                  )
                                </span>
                              )}
                            {!columnsQuery.isLoading &&
                              !columnsQuery.error &&
                              availableColumns.length === 0 &&
                              selectedTable &&
                              !(columnsQuery.data as { error?: string } | undefined)?.error && (
                                <span className="block mt-1 text-muted-foreground">
                                  {" "}
                                  (No columns found - ensure table config exists and credentials are valid)
                                </span>
                              )}
                            {!columnsQuery.isLoading && !columnsQuery.error && availableColumns.length > 0 && (
                              <span className="block mt-1 text-green-600"> ({availableColumns.length} column(s) available)</span>
                            )}
                          </div>
                          <div className="mt-4 flex items-center justify-center gap-2">
                            <Button onClick={openCreate} disabled={!selectedTable}>
                              <Plus className="mr-2 h-4 w-4" />
                              Add Rule
                            </Button>
                          </div>
                        </div>
                      </div>
                    </TabsContent>

                    <TabsContent value="quarantine" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <React.Suspense fallback={TabLoadingFallback}>
                        <QuarantineActionsTab
                          datasource={selectedDs}
                          tableName={selectedTable}
                          connectionId={selectedConnectionId}
                        />
                      </React.Suspense>
                    </TabsContent>

                    <TabsContent value="anomalies" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <React.Suspense fallback={TabLoadingFallback}>
                        <RowAnomaliesTab
                          datasource={selectedDs}
                          tableName={selectedTable}
                          connectionId={selectedConnectionId}
                          columns={availableColumns}
                        />
                      </React.Suspense>
                    </TabsContent>

                    <TabsContent value="insights" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <React.Suspense fallback={TabLoadingFallback}>
                        <AdvancedInsightsTab
                          datasource={selectedDs}
                          tableName={selectedTable}
                          connectionId={selectedConnectionId}
                          columns={availableColumns}
                          onRulesAdded={() => {
                            void qc.invalidateQueries({
                              queryKey: ["table_rules", selectedDs, selectedTable, selectedConnectionId],
                              refetchType: "active",
                            });
                            handleCatalogTabChange("rules");
                          }}
                        />
                      </React.Suspense>
                    </TabsContent>

                    <TabsContent value="suggest" className="min-h-0 flex-1 overflow-y-auto mt-2">
                      <React.Suspense fallback={TabLoadingFallback}>
                        <SuggestRulesPanel
                          selectedTable={selectedTable}
                          selectedDs={selectedDs}
                          selectedConnectionId={selectedConnectionId}
                          tableColumns={availableColumns}
                          columnsLoading={columnsQuery.isLoading}
                          columnsError={!!columnsQuery.error || !!(columnsQuery.data as { error?: string } | undefined)?.error}
                          onRulesAdded={async () => {
                            void qc.invalidateQueries({
                              queryKey: ["table_rules", selectedDs, selectedTable, selectedConnectionId],
                              refetchType: "active",
                            });
                            handleCatalogTabChange("rules");
                          }}
                        />
                      </React.Suspense>
                    </TabsContent>
                  </Tabs>
                </CardContent>
              </Card>
            )}
          </section>
        </section>
        </div>


        {/* Rule History Dialog */}
        <Dialog
          open={ruleHistoryOpen}
          onOpenChange={(o) => {
            setRuleHistoryOpen(o);
            if (!o) setRuleHistoryRuleId(null);
          }}
        >
          <DialogContent className="max-w-2xl">
            <DialogHeader>
              <DialogTitle>Rule history (last 7 days)</DialogTitle>
              <DialogDescription>
                {ruleHistoryRuleId ? `Rule:${ruleHistoryRuleId}` : "Select a rule and click History."}
              </DialogDescription>
            </DialogHeader>
            {ruleHistoryQuery.data?.trend?.length ? (
              <div className="h-[280px]">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={ruleHistoryQuery.data.trend.map((t) => ({ ...t, date: t.date ?? "" }))}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 10 }} />
                    <Tooltip
                      formatter={(value: number, name: string) => [value, name === "unexpected" ? "Unexpected" : name]}
                      labelFormatter={(label) => `Date:${label}`}
                    />
                    <Line type="monotone" dataKey="unexpected" stroke="hsl(var(--destructive))" name="Unexpected" strokeWidth={2} dot={{ r: 3 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            ) : ruleHistoryQuery.isLoading ? (
              <div className="flex h-[200px] items-center justify-center text-sm text-muted-foreground">
                Loading historyâ€¦
              </div>
            ) : (
              <div className="flex h-[200px] items-center justify-center text-sm text-muted-foreground">
                No history for this rule yet.
              </div>
            )}
          </DialogContent>
        </Dialog>

        {/* Failed Samples Dialog */}
        <Dialog
          open={failedSamplesOpen}
          onOpenChange={(o) => {
            setFailedSamplesOpen(o);
            if (!o) {
              setFailedSamplesRuleId(null);
              setFailedSamplesExecutionId(null);
            }
          }}
        >
          <DialogContent className="max-w-3xl max-h-[85vh] overflow-hidden flex flex-col">
            <DialogHeader>
              <DialogTitle>Failed sample rows (last run)</DialogTitle>
              <DialogDescription>
                {failedSamplesRuleId && failedSamplesExecutionId
                  ? `Rule:${failedSamplesRuleId} â€” execution ${failedSamplesExecutionId.slice(0, 8)}â€¦`
                  : "Sample rows that failed the rule and last run actual/expected."}
              </DialogDescription>
            </DialogHeader>
            {failedSamplesQuery.isLoading ? (
              <div className="py-8 text-sm text-muted-foreground">Loadingâ€¦</div>
            ) : (
              <div className="flex flex-col gap-4 min-h-0 flex-1">
                {/* Last run:Actual & Expected â€” show for all rules when we have run data */}
                {failedSamplesQuery.data != null && (
                  <div className="rounded-md border bg-muted/20 p-3 space-y-2 shrink-0">
                    <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                      Last run result
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                      <div>
                        <span className="text-muted-foreground">Expected:</span>
                        {failedSamplesQuery.data?.expected_value != null &&
                          failedSamplesQuery.data?.expected_value !== undefined ? (
                          <pre className="mt-0.5 inline-block rounded bg-background px-2 py-1 text-xs font-mono overflow-x-auto max-w-full">
                            {typeof failedSamplesQuery.data.expected_value === "object"
                              ? JSON.stringify(failedSamplesQuery.data.expected_value)
                              : String(failedSamplesQuery.data.expected_value ?? "â€”")}
                          </pre>
                        ) : (
                          <span className="text-muted-foreground ml-1">â€”</span>
                        )}
                      </div>
                      <div>
                        <span className="text-muted-foreground">Actual:</span>
                        {failedSamplesQuery.data?.actual_value != null &&
                          failedSamplesQuery.data?.actual_value !== undefined ? (
                          <pre className="mt-0.5 inline-block rounded bg-background px-2 py-1 text-xs font-mono overflow-x-auto max-w-full">
                            {typeof failedSamplesQuery.data.actual_value === "object"
                              ? JSON.stringify(failedSamplesQuery.data.actual_value)
                              : String(failedSamplesQuery.data.actual_value ?? "â€”")}
                          </pre>
                        ) : (
                          <span className="text-muted-foreground ml-1">â€”</span>
                        )}
                      </div>
                      {(failedSamplesQuery.data?.unexpected_count != null ||
                        failedSamplesQuery.data?.total_count != null) && (
                          <div className="sm:col-span-2 text-muted-foreground">
                            Unexpected:{failedSamplesQuery.data?.unexpected_count ?? "â€”"} of{" "}
                            {failedSamplesQuery.data?.total_count ?? "â€”"} rows
                          </div>
                        )}
                    </div>
                  </div>
                )}
                {/* Sample failed rows â€” scrollable */}
                <div className="min-h-0 flex flex-col gap-1">
                  <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide shrink-0">
                    Sample failed rows ({failedSamplesQuery.data?.sample_failed_rows?.length ?? 0})
                  </div>
                  {failedSamplesQuery.data?.sample_failed_rows?.length ? (
                    <ScrollArea className="flex-1 min-h-[200px] max-h-[50vh] rounded-md border">
                      <pre className="p-3 text-xs whitespace-pre-wrap font-mono">
                        {JSON.stringify(failedSamplesQuery.data.sample_failed_rows, null, 2)}
                      </pre>
                    </ScrollArea>
                  ) : (
                    <div className="py-6 text-sm text-muted-foreground rounded-md border">
                      No sample rows returned for this run.
                    </div>
                  )}
                </div>
              </div>
            )}
          </DialogContent>
        </Dialog>

        {/* Error details Dialog (for last run = ERROR) */}
        <Dialog
          open={errorDetailsRuleId != null}
          onOpenChange={(open) => {
            if (!open) setErrorDetailsRuleId(null);
          }}
        >
          <DialogContent className="max-w-2xl max-h-[85vh] overflow-hidden flex flex-col">
            <DialogHeader>
              <DialogTitle>Exception details</DialogTitle>
              <DialogDescription>
                {errorDetailsRuleId ? `Rule:${errorDetailsRuleId} â€” use this to debug why the last run failed.` : "Error details from the last rule execution."}
              </DialogDescription>
            </DialogHeader>
            <ScrollArea className="flex-1 pr-4">
              {errorDetailsRuleId && (() => {
                const ex = executionByRuleId.get(errorDetailsRuleId);
                const details = ex?.details as Record<string, unknown> | undefined;
                if (!ex) return <div className="py-4 text-sm text-muted-foreground">No execution data for this rule.</div>;
                if (!details || (Object.keys(details).length === 0)) return <div className="py-4 text-sm text-muted-foreground">No exception details stored.</div>;
                return (
                  <div className="space-y-3 font-mono text-sm">
                    {details.error != null && (
                      <div>
                        <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Error</div>
                        <div className="mt-1 rounded-md border bg-muted/30 px-3 py-2 break-words">{String(details.error)}</div>
                      </div>
                    )}
                    {details.exception != null && (
                      <div>
                        <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Exception</div>
                        <div className="mt-1 rounded-md border bg-muted/30 px-3 py-2 break-words">{String(details.exception)}</div>
                      </div>
                    )}
                    {details.traceback != null && (
                      <div>
                        <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Traceback</div>
                        <pre className="mt-1 max-h-[320px] overflow-auto whitespace-pre-wrap break-all rounded-md border bg-muted/30 p-3 text-xs">{String(details.traceback)}</pre>
                      </div>
                    )}
                    {details.hint != null && (
                      <div>
                        <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Hint</div>
                        <div className="mt-1 rounded-md border bg-muted/30 px-3 py-2 break-words">{String(details.hint)}</div>
                      </div>
                    )}
                    <div>
                      <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Full details (JSON)</div>
                      <pre className="mt-1 max-h-[200px] overflow-auto rounded-md border bg-muted/30 p-3 text-xs whitespace-pre-wrap">{JSON.stringify(details, null, 2)}</pre>
                    </div>
                  </div>
                );
              })()}
            </ScrollArea>
          </DialogContent>
        </Dialog>

        {/* Scheduler Jobs Dialog */}
        <Dialog open={schedulerJobsOpen} onOpenChange={setSchedulerJobsOpen}>
          <DialogContent className="max-w-xl">
            <DialogHeader>
              <div className="flex items-center justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <DialogTitle>Scheduled Sync Jobs</DialogTitle>
                    {schedulerJobsQuery.data?.scheduler_enabled === false && (
                       <Badge variant="outline" className="bg-amber-50 text-amber-700 border-amber-200 text-[10px] font-black uppercase tracking-widest px-2 py-0.5">Scheduler Paused</Badge>
                    )}
                  </div>
                  <DialogDescription>List of all configured data quality and anomaly detection schedules.</DialogDescription>
                </div>
                <Button 
                  variant="ghost" 
                  size="icon" 
                  onClick={() => schedulerJobsQuery.refetch()}
                  disabled={schedulerJobsQuery.isFetching}
                >
                  <RefreshCw className={cn("h-4 w-4", schedulerJobsQuery.isFetching && "animate-spin")} />
                </Button>
              </div>
            </DialogHeader>

            {schedulerJobsQuery.data?.scheduler_enabled === false && (
              <div className="bg-slate-50 border rounded-lg p-3 flex items-start gap-3 mt-2">
                <ShieldAlert className="h-5 w-5 text-slate-400 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <p className="text-xs font-bold text-slate-900 leading-none">Background Scheduler is Off</p>
                  <p className="text-[11px] text-slate-500 leading-relaxed font-medium">
                    New runs are currently not being triggered because <code className="bg-slate-200 px-1 rounded">ENABLE_BACKGROUND_SCHEDULER</code> is false in your config. You can still manage (enable/disable/delete) your schedules here.
                  </p>
                </div>
              </div>
            )}

            {schedulerJobsQuery.isError ? (
              <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-3 text-sm text-destructive mt-4 space-y-1">
                <p className="font-medium">Could not load scheduled jobs</p>
                <p className="text-xs break-words">
                  {schedulerJobsQuery.error instanceof ApiError
                    ? schedulerJobsQuery.error.message
                    : schedulerJobsQuery.error instanceof Error
                      ? schedulerJobsQuery.error.message
                      : String(schedulerJobsQuery.error)}
                </p>
              </div>
            ) : schedulerJobsQuery.data?.jobs?.length ? (
              <ScrollArea className="max-h-[60vh] mt-4">
                <ul className="space-y-2 text-sm pr-4">
                  {schedulerJobsQuery.data.jobs.map((j) => (
                    <li key={j.job_id} className={cn(
                      "flex items-center justify-between rounded-md border px-3 py-2 group transition-all",
                      j.enabled ? "bg-white border-slate-200" : "bg-slate-50 border-dashed border-slate-200 opacity-60"
                    )}>
                      <div className="flex flex-col gap-0.5 max-w-[60%]">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-[11px] uppercase tracking-tighter text-slate-900 leading-none">{j.datasource}</span>
                          {j.type === 'anomaly' && (
                            <Badge className="px-1 py-0 h-3.5 text-[8px] bg-purple-100 text-purple-700 border-purple-200 hover:bg-purple-100 font-black uppercase tracking-widest leading-none">Anomaly</Badge>
                          )}
                          {!j.enabled && (
                            <Badge variant="secondary" className="px-1 py-0 h-3.5 text-[8px] font-black uppercase tracking-widest leading-none">Disabled</Badge>
                          )}
                        </div>
                        <span className="font-bold text-xs break-all leading-tight mt-0.5">{j.table_name}</span>
                        {j.type === 'anomaly' && j.real_table_name && (
                           <span className="text-[10px] text-muted-foreground truncate italic">Source: {j.real_table_name}</span>
                        )}
                        <span className="text-[10px] text-muted-foreground font-mono mt-1">
                          {j.enabled ? (
                            <>
                              Next run:{" "}
                              {j.next_run_time
                                ? new Date(j.next_run_time).toLocaleString()
                                : schedulerJobsQuery.data?.scheduler_enabled
                                  ? "Waiting to load…"
                                  : "Manual / paused"}
                              {j.type !== "anomaly" && j.frequency && (
                                <>
                                  {" "}
                                  · <span className="font-sans">{j.frequency}</span>
                                  {j.frequency !== "hourly" && j.schedule_time ? ` @ ${j.schedule_time}` : ""}{" "}
                                  ({j.timezone ?? "UTC"})
                                </>
                              )}
                            </>
                          ) : (
                            "Schedule is inactive"
                          )}
                        </span>
                        {j.type !== "anomaly" && j.dependency_job && (
                          <div className="flex flex-wrap gap-1 mt-1">
                            {j.dependency_job && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-4 border-blue-200 text-blue-800 bg-blue-50/80">
                                Job dependency
                              </Badge>
                            )}

                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <label className="flex items-center gap-2 cursor-pointer pr-2 border-r">
                           <span className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{j.enabled ? "On" : "Off"}</span>
                           <Switch 
                              checked={j.enabled}
                              onCheckedChange={async (val) => {
                                const prev = schedulerJobsQuery.data;
                                qc.setQueryData<SchedulerJobsResp | undefined>(
                                  ["scheduler-jobs", activeConnectionId],
                                  (data) => {
                                    if (!data?.jobs) return data;
                                    return {
                                      ...data,
                                      jobs: data.jobs.map((row) =>
                                        row.job_id === j.job_id ? { ...row, enabled: val } : row,
                                      ),
                                    };
                                  },
                                );
                                try {
                                  await apiPutJson(`/scheduler/jobs/${encodeURIComponent(j.job_id)}/toggle`, { enabled: val });
                                  toast({ title: val ? "Schedule Enabled" : "Schedule Disabled", description: `Updated ${j.table_name}` });
                                  void qc.invalidateQueries({ queryKey: ["scheduler-jobs"], refetchType: "none" });
                                } catch (e) {
                                  if (prev) qc.setQueryData(["scheduler-jobs", activeConnectionId], prev);
                                  toast({ title: "Toggle failed", description: errMsg(e), variant: "destructive" });
                                }
                              }}
                           />
                        </label>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-8 w-8 text-muted-foreground hover:text-destructive hover:bg-destructive/10 shrink-0"
                          onClick={async () => {
                            const actionText = j.type === 'anomaly' ? "pause (this will keep records in UI but stop execution)" : "permanently delete";
                            if (confirm(`Are you sure you want to ${actionText} the schedule for ${j.table_name}?`)) {
                              const prev = schedulerJobsQuery.data;
                              qc.setQueryData<SchedulerJobsResp | undefined>(
                                ["scheduler-jobs", activeConnectionId],
                                (data) => {
                                  if (!data?.jobs) return data;
                                  return {
                                    ...data,
                                    jobs: data.jobs.filter((row) => row.job_id !== j.job_id),
                                  };
                                },
                              );
                              try {
                                await apiDelete(`/scheduler/jobs/${encodeURIComponent(j.job_id)}`);
                                toast({ 
                                  title: j.type === 'anomaly' ? "Schedule Paused" : "Schedule Deleted", 
                                  description: `Successfully processed ${j.table_name}` 
                                });
                                void qc.invalidateQueries({ queryKey: ["scheduler-jobs"], refetchType: "active" });
                              } catch (e) {
                                if (prev) qc.setQueryData(["scheduler-jobs", activeConnectionId], prev);
                                toast({ title: "Action failed", description: errMsg(e), variant: "destructive" });
                              }
                            }
                          }}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              </ScrollArea>
            ) : schedulerJobsQuery.isLoading ? (
              <div className="py-12 flex flex-col items-center justify-center gap-4 text-sm text-muted-foreground">
                <Loader2 className="h-8 w-8 animate-spin" />
                <span>Scanning active schedulers...</span>
              </div>
            ) : (
              <div className="py-12 flex flex-col items-center justify-center gap-2 text-sm text-muted-foreground border-2 border-dashed rounded-xl">
                <Timer className="h-10 w-10 opacity-20 mb-2" />
                <span className="font-bold uppercase tracking-widest text-[10px]">No scheduled jobs active</span>
              </div>
            )}
          </DialogContent>
        </Dialog>



        {/* Run Rule Result Dialog */}
        <Dialog open={runRuleDialogOpen} onOpenChange={setRunRuleDialogOpen}>
          <DialogContent className="max-w-3xl max-h-[80vh] overflow-hidden flex flex-col">
            <DialogHeader>
              <DialogTitle>Rule Execution Result</DialogTitle>
              <DialogDescription>
                {runRuleResult?.expectation || "Great Expectations execution result"}
              </DialogDescription>
            </DialogHeader>
            <div className="flex-1 overflow-y-auto px-4 pr-6 -mr-2 scroll-smooth custom-scrollbar min-h-0">
              <div className="grid gap-4 py-4">
                {(() => {
                  if (!runRuleResult) return <div className="text-sm text-muted-foreground text-center py-8">No result available</div>;

                  const status = runRuleResult.status || (runRuleResult.success ? "PASS" : (runRuleResult.error ? "ERROR" : "FAIL"));
                  const isError = status === "ERROR" || !!runRuleResult.error;
                  const isFail = status === "FAIL";
                  const isPass = status === "PASS";
                  const explanation = String(
                    (runRuleResult as { explanation?: string }).explanation
                      || runRuleResult.details?.explanation
                      || "",
                  );
                  const runDuration = formatRunDurationSeconds(runRuleResult);
                  const schemaOnly = isSchemaOnlyExpectation(runRuleResult.expectation, explanation, runRuleResult.details);

                  if (isError) {
                    const tip = getErrorTip(runRuleResult);
                    return (
                      <div className="space-y-4">
                        <div className="rounded-md border border-destructive bg-destructive/5 p-4">
                          <div className="flex items-center gap-2 mb-2">
                            <AlertCircle className="h-4 w-4 text-destructive" />
                            <div className="text-sm font-semibold text-destructive uppercase tracking-wide">Error</div>
                          </div>
                          <div className="text-sm text-destructive/90 font-medium whitespace-pre-wrap break-words leading-relaxed">
                            {String(runRuleResult.error || "A system error occurred while running the rule.")}
                          </div>
                        </div>

                        {tip && (
                          <div className="rounded-md border border-amber-200 bg-amber-50 p-4 shadow-sm border-l-4 border-l-amber-500">
                            <div className="flex items-center gap-2 mb-2">
                              <Lightbulb className="h-4 w-4 text-amber-600 animate-pulse" />
                              <div className="text-sm font-semibold text-amber-800 uppercase tracking-wide">Troubleshooting Tip</div>
                            </div>
                            <div className="text-sm text-amber-800/90 font-medium italic">
                              "{tip}"
                            </div>
                          </div>
                        )}

                        {runRuleResult.details?.hint && (
                          <div className="rounded-md border border-blue-200 bg-blue-50 p-4 shadow-sm border-l-4 border-l-blue-500 animate-in fade-in slide-in-from-left-2 duration-500">
                            <div className="flex items-center gap-2 mb-2">
                              <AlertCircle className="h-4 w-4 text-sky-600" />
                              <div className="text-sm font-semibold text-blue-800 uppercase tracking-wide">Execution Hint</div>
                            </div>
                            <div className="text-sm text-blue-800 font-semibold italic">
                              {String(runRuleResult.details.hint)}
                            </div>
                          </div>
                        )}

                        {Object.keys(runRuleResult.details || {}).length > 0 && (
                          <div className="mt-3 rounded border bg-background p-2 text-xs">
                            <ScrollArea className="max-h-[400px] w-full">
                              <pre className="whitespace-pre-wrap font-mono text-muted-foreground p-1">
                                {JSON.stringify(runRuleResult.details, null, 2)}
                              </pre>
                            </ScrollArea>
                          </div>
                        )}
                      </div>
                    );
                  }

                  return (
                    <div className="space-y-4">
                      <div className={cn(
                        "rounded-md border p-4",
                        isPass ? "bg-green-50 border-green-200" : "bg-red-50 border-red-200"
                      )}>
                        <div className="flex items-center justify-between gap-2 mb-3">
                          <div className="flex items-center gap-2">
                            <div className={cn(
                              "h-2 w-2 rounded-full",
                              isPass ? "bg-green-500" : "bg-red-500"
                            )} />
                            <span className={cn(
                              "text-sm font-bold tracking-tight",
                              isPass ? "text-green-700" : "text-red-700"
                            )}>
                              {isPass ? "VALIDATION PASSED" : "VALIDATION FAILED"}
                            </span>
                          </div>
                          <div className="flex flex-col items-end gap-0.5">
                            {runDuration && (
                              <span className="text-[10px] text-muted-foreground font-mono">
                                Live run · {runDuration}
                              </span>
                            )}
                            {runRuleResult.details?.execution_id && (
                              <span className="text-[10px] text-muted-foreground font-mono">
                                ID:{String(runRuleResult.details.execution_id).slice(0, 8)}
                              </span>
                            )}
                          </div>
                        </div>

                        {explanation ? (
                          <p className="text-sm mb-4 leading-relaxed">{explanation}</p>
                        ) : null}

                        {schemaOnly && !runRuleResult.details?.result_presentation ? (
                          <div className="rounded-md border border-blue-200 bg-blue-50/80 p-3 text-xs text-blue-900">
                            <div className="font-semibold uppercase tracking-wide text-[10px] mb-1">Schema check (not a row scan)</div>
                            <p>
                              This rule validates table metadata only — it does not read or count data rows.
                              A duration of a few seconds is normal (Databricks schema lookup + Great Expectations setup).
                            </p>
                          </div>
                        ) : runRuleResult.details ? (
                          <RuleExecutionMetrics
                            expectation={runRuleResult.expectation}
                            explanation={explanation}
                            details={runRuleResult.details}
                            isPass={isPass}
                          />
                        ) : null}
                      </div>

                      {runRuleResult.result && (
                        <div className="space-y-2">
                          <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider px-1">Raw Expectation Result</div>
                          <div className="rounded-md border bg-muted/30">
                            <ScrollArea className="h-[300px] w-full">
                              <pre className="p-3 text-[11px] font-mono leading-relaxed">
                                {JSON.stringify(runRuleResult.result, null, 2)}
                              </pre>
                            </ScrollArea>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setRunRuleDialogOpen(false)}>
                Close
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {editorOpen && (
          <React.Suspense fallback={null}>
            <RuleEditorModal
              open={editorOpen}
              onOpenChange={setEditorOpen}
              mode={editorMode}
              selectedTable={selectedTable}
              tableDatasource={selectedDs}
              tableConnectionId={rulesQuery.data?.connection_id || selectedConnectionId}
              availableColumns={availableColumns}
              columnMetadata={columnsQuery.data?.columns_details}
              availableDatasources={availableDatasources}
              availableTables={availableTables}
              initialTab={editorInitialTab}
              initialImportText={editorImportSeed?.text}
              initialImportFormat={editorImportSeed?.format ?? "yaml"}
              initial={
                editingRule
                  ? {
                    id: editingRule.id,
                    category: (editingRule.category ?? ("Completeness & Structure" as GeCategory)),
                    ruleId: editingRule.expectation,
                    params: editingRule.params ?? {},
                    severity: editingRule.severity,
                    weight: editingRule.weight ?? 1,
                    scan_limit: (editingRule.raw.kwargs as any)?.scan_limit ?? null,
                    enabled: editingRule.enabled,
                    lifecycle_status: editingRule.raw.lifecycle_status ?? "ACTIVE",
                    version: editingRule.raw.version ?? 1,
                  }
                  : undefined
              }
              onSave={handleSave}
              onSaveBatch={handleSaveBatch}
              onImportComplete={handleImportComplete}
            />
          </React.Suspense>
        )}
    </div>
  );
}
