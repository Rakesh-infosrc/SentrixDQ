import * as React from "react";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { 
  AlertCircle, 
  CheckCircle2, 
  Clock, 
  Database, 
  ExternalLink, 
  History, 
  Layers, 
  PlayCircle, 
  ShieldAlert, 
  Table as TableIcon,
  Activity,
  ArrowRight,
  Terminal,
  Sparkles,
  LayoutDashboard,
  UserCheck,
  UserCircle,
  Waves,
  Zap,
  Loader2,
  Eye,
  EyeOff,
  Columns,
  TrendingUp,
  TrendingDown,
  Package,
  Ticket,
  User,
  Info,
  RefreshCw,
  Search,
  BarChart3,
  FileText,
  Mouse,
  ChevronsDown
} from "lucide-react";
import { 
  getExecutionRun, 
  getTableLineage,
  refreshTableLineage,
  pollTableLineageUntilReady,
  getJobSpec, 
  getFailedSamples,
  getTableSchedule,
  getTableStats,
  runRuleManual,
  assetDrilldownQueryKey,
  getAssetDrillBundle,
  hydrateAssetDrilldownCacheFromBundle,
  getAssetDrillHeader,
  getAssetDrillSummary,
  getAssetDrillRules,
  getAssetDrillHistory,
  getAssetExecutionDetails,
  getBusinessImpact,
  refreshBusinessImpact,
  pollBusinessImpactUntilReady,
  type FailureItem,
  type KPIItem,
  type NodeStats,
  type DashboardImpactItem,
  type WidgetImpactItem,
} from "@/lib/api-scoring";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { formatDistanceToNow } from "date-fns";
import { cn } from "@/lib/utils";
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid } from "recharts";
import { IncidentManager } from "@/components/dashboard/IncidentManager";
import { apiFetch } from "@/lib/api";
import { toast } from "sonner";
import { queryClient } from "@/lib/queryClient";
import { enqueueAssetDrilldownPrefetch, drilldownAssetKey } from "@/lib/drilldownPrefetchQueue";
import { readDrilldownUiState, writeDrilldownUiState, type DrillTabId } from "@/lib/drilldownTabState";
import {
  drilldownMarkOpen,
  drilldownHeaderSettled,
  drilldownTelemetryEmit,
  drilldownRecordTabMount,
} from "@/lib/drilldownTelemetry";
import { useSnapshotFreshness, computeRefetchIntervalMs } from "@/hooks/useSnapshotFreshness";

const LineageUpstreamDownstreamLists = React.memo(function LineageUpstreamDownstreamLists({
  lineage,
  datasource,
  connection_id,
  onNavigateToTable,
}: {
  lineage: { upstream?: any[]; downstream?: any[] };
  datasource: string;
  connection_id: string;
  onNavigateToTable?: (datasource: string, tableName: string, connectionId?: string) => void;
}) {
  return (
    <div className="p-6 h-full overflow-y-auto space-y-8">
      <div className="space-y-4">
        <h4 className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
          <TrendingDown className="w-3 h-3" /> Upstream Sources (Parents)
        </h4>
        <div className="grid grid-cols-1 gap-2">
          {lineage.upstream?.map((t: any) => (
            <div
              key={t.table_name}
              className="flex items-center justify-between p-4 bg-white dark:bg-slate-800 rounded-2xl border border-slate-100 dark:border-slate-800 shadow-sm group hover:border-indigo-200 transition-all"
            >
              <div className="flex items-center gap-3">
                <div className="h-8 w-8 rounded-lg bg-slate-50 dark:bg-slate-900 flex items-center justify-center">
                  <Database className="w-4 h-4 text-slate-400" />
                </div>
                <div className="flex flex-col">
                  <div className="text-[11px] font-black text-slate-900 dark:text-white uppercase truncate max-w-[250px]">
                    {(t.table_name || "").split(".").pop()}
                  </div>
                  <div className="text-[8px] font-bold text-slate-400 uppercase tracking-tight">{t.table_name}</div>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <Badge
                  className={cn(
                    "text-[9px] font-black px-2 h-5 border shadow-sm transition-all",
                    t.failed_count > 0
                      ? "bg-red-50 text-red-600 border-red-100 animate-pulse"
                      : "bg-emerald-50 text-emerald-600 border-emerald-100",
                  )}
                >
                  {t.failed_count}/{t.total_count || 0} FAILURES
                </Badge>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 opacity-0 group-hover:opacity-100 transition-opacity"
                  onClick={() => onNavigateToTable?.(datasource, t.table_name, connection_id)}
                >
                  <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
                </Button>
              </div>
            </div>
          ))}
          {(!lineage.upstream || lineage.upstream.length === 0) && (
            <div className="py-8 text-center text-[10px] font-bold text-slate-400 uppercase italic border border-dashed border-slate-200 rounded-2xl">
              No Upstream Tables Detected
            </div>
          )}
        </div>
      </div>

      <div className="space-y-4">
        <h4 className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
          <TrendingUp className="w-3 h-3" /> Downstream Impacts (Children)
        </h4>
        <div className="grid grid-cols-1 gap-2">
          {lineage.downstream?.map((t: any) => (
            <div
              key={t.table_name}
              className="flex items-center justify-between p-4 bg-white dark:bg-slate-800 rounded-2xl border border-slate-100 dark:border-slate-800 shadow-sm group hover:border-indigo-200 transition-all"
            >
              <div className="flex items-center gap-3">
                <div className="h-8 w-8 rounded-lg bg-slate-50 dark:bg-slate-900 flex items-center justify-center">
                  <Database className="w-4 h-4 text-slate-400" />
                </div>
                <div className="flex flex-col">
                  <div className="text-[11px] font-black text-slate-900 dark:text-white uppercase truncate max-w-[250px]">
                    {(t.table_name || "").split(".").pop()}
                  </div>
                  <div className="text-[8px] font-bold text-slate-400 uppercase tracking-tight">{t.table_name}</div>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <Badge
                  className={cn(
                    "text-[9px] font-black px-2 h-5 border shadow-sm transition-all",
                    t.failed_count > 0
                      ? "bg-red-50 text-red-600 border-red-100 animate-pulse"
                      : "bg-emerald-50 text-emerald-600 border-emerald-100",
                  )}
                >
                  {t.failed_count}/{t.total_count || 0} FAILURES
                </Badge>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 opacity-0 group-hover:opacity-100 transition-opacity"
                  onClick={() => onNavigateToTable?.(datasource, t.table_name, connection_id)}
                >
                  <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
                </Button>
              </div>
            </div>
          ))}
          {(!lineage.downstream || lineage.downstream.length === 0) && (
            <div className="py-8 text-center text-[10px] font-bold text-slate-400 uppercase italic border border-dashed border-slate-200 rounded-2xl">
              No Downstream Tables Detected
            </div>
          )}
        </div>
      </div>
    </div>
  );
});

const HistoryBarChart = React.memo(function HistoryBarChart({ data }: { data: any[] }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="ts" tick={{ fontSize: 9 }} />
        <YAxis tick={{ fontSize: 9 }} />
        <Tooltip />
        <Bar dataKey="failed_count" fill="#ef4444" radius={[6, 6, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
});

interface ObservationDrilldownProps {
  failure: FailureItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onNavigateToTable?: (datasource: string, tableName: string, connectionId?: string) => void;
}

function isFailedRuleStatus(status: unknown): boolean {
  const s = String(status ?? "").toUpperCase();
  if (!s || s.includes("SKIP")) return false;
  if (s === "PASS" || s === "RULESTATUS.PASS") return false;
  return s.includes("FAIL") || s.includes("ERROR");
}

function ruleFailureColumn(rule: { details?: { column?: string; columns?: string[] } }): string {
  const col = rule.details?.column;
  if (col) return String(col);
  const cols = rule.details?.columns;
  if (Array.isArray(cols) && cols.length) return String(cols[0]);
  return "Table Level";
}

function ruleFailureSeverity(rule: { severity?: string; details?: { severity?: string } }): string {
  return String(rule.severity || rule.details?.severity || "MEDIUM").toUpperCase();
}

export function ObservationDrilldown({ failure, open, onOpenChange, onNavigateToTable }: ObservationDrilldownProps) {
  const [selectedRuleJson, setSelectedRuleJson] = React.useState<any>(null);
  const [selectedWidgetSql, setSelectedWidgetSql] = React.useState<{ title: string, sql: string } | null>(null);
  const [isRunning, setIsRunning] = React.useState(false);
  const [isIncidentOpen, setIsIncidentOpen] = React.useState(false);

  const { datasource = "", table_name = "", connection_id = "", execution_id = "", rule_id = "" } = failure || {};
  const ds = datasource.toLowerCase();

  const qc = useQueryClient();
  const scrollAreaRootRef = React.useRef<HTMLDivElement | null>(null);
  const lastRestoreKeyRef = React.useRef("");
  const headerLatencyLoggedRef = React.useRef("");
  const tabLoggedRef = React.useRef<DrillTabId | null>(null);

  const [drillTab, setDrillTab] = React.useState<DrillTabId>("summary");
  const [lineageRequested, setLineageRequested] = React.useState(false);
  const [lineageListsReady, setLineageListsReady] = React.useState(false);

  const assetKey = React.useMemo(
    () => (table_name ? drilldownAssetKey(ds, table_name, connection_id) : ""),
    [ds, table_name, connection_id],
  );

  React.useEffect(() => {
    if (!open) {
      lastRestoreKeyRef.current = "";
      headerLatencyLoggedRef.current = "";
      tabLoggedRef.current = null;
    }
  }, [open]);

  React.useEffect(() => {
    if (!open || !failure || !table_name || !assetKey) return;
    if (lastRestoreKeyRef.current === assetKey) return;
    lastRestoreKeyRef.current = assetKey;
    const saved = readDrilldownUiState(assetKey);
    if (saved) {
      setDrillTab(saved.drillTab);
      setLineageRequested(saved.lineageRequested);
      const y = saved.scrollTop;
      requestAnimationFrame(() => {
        const root = scrollAreaRootRef.current;
        const viewport = root?.querySelector("[data-radix-scroll-area-viewport]") as HTMLElement | null;
        if (viewport && y) viewport.scrollTop = y;
      });
    } else {
      setDrillTab("summary");
      setLineageRequested(false);
    }
  }, [open, failure, assetKey, table_name]);

  const persistUiState = React.useCallback(() => {
    if (!failure || !table_name || !assetKey) return;
    const root = scrollAreaRootRef.current;
    const viewport = root?.querySelector("[data-radix-scroll-area-viewport]") as HTMLElement | null;
    writeDrilldownUiState(assetKey, {
      drillTab,
      scrollTop: viewport?.scrollTop ?? 0,
      lineageRequested,
    });
  }, [failure, table_name, assetKey, drillTab, lineageRequested]);

  React.useEffect(() => {
    if (!open || !failure?.table_name) return;
    enqueueAssetDrilldownPrefetch(qc, ds, table_name, connection_id, "sheet_open");
  }, [open, failure, ds, table_name, connection_id, qc]);

  React.useEffect(() => {
    if (!open || !failure || !assetKey) return;
    drilldownMarkOpen(assetKey);
    const b = qc.getQueryState(assetDrilldownQueryKey(ds, table_name, connection_id, "bundle"));
    drilldownTelemetryEmit({
      kind: "drill_open",
      assetKey,
      headerCacheHit: b?.status === "success",
      summaryCacheHit: b?.status === "success",
    });
  }, [open, failure, assetKey, ds, table_name, connection_id, qc]);

  const loadLineage = Boolean(failure && table_name && lineageRequested);
  const loadImpact = Boolean(open && failure && table_name && drillTab === "impact");
  const loadExecution = Boolean(open && failure && table_name);

  const DRILL_SLICE_STALE_MS = 120_000;
  const DRILL_SLICE_GC_MS = 30 * 60_000;

  const queryIdleOpts = {
    refetchOnWindowFocus: false as const,
    refetchOnReconnect: false as const,
  };

  const assetBundleQuery = useQuery({
    queryKey: assetDrilldownQueryKey(ds, table_name, connection_id, "bundle"),
    queryFn: async () => {
      const bundle = await getAssetDrillBundle(ds, table_name, connection_id);
      hydrateAssetDrilldownCacheFromBundle(qc, ds, table_name, connection_id, bundle);
      return bundle;
    },
    enabled: Boolean(open && failure && table_name),
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    refetchInterval: (q) =>
      computeRefetchIntervalMs(
        (q.state.data?.header?._meta ?? q.state.data?._meta) as Record<string, unknown> | undefined,
        undefined,
      ),
    ...queryIdleOpts,
  });

  const assetHeaderQuery = useQuery({
    queryKey: assetDrilldownQueryKey(ds, table_name, connection_id, "header"),
    queryFn: () => getAssetDrillHeader(ds, table_name, connection_id),
    enabled: false,
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    ...queryIdleOpts,
  });

  const assetDrillSummaryQuery = useQuery({
    queryKey: assetDrilldownQueryKey(ds, table_name, connection_id, "summary"),
    queryFn: () => getAssetDrillSummary(ds, table_name, connection_id),
    enabled: false,
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    ...queryIdleOpts,
  });

  const loadRulesSlice = Boolean(open && failure && table_name && drillTab === "config");
  const assetDrillRulesQuery = useQuery({
    queryKey: assetDrilldownQueryKey(ds, table_name, connection_id, "rules"),
    queryFn: () => getAssetDrillRules(ds, table_name, connection_id),
    enabled: loadRulesSlice && !assetBundleQuery.data?.rules,
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    ...queryIdleOpts,
  });

  const loadHistorySlice = Boolean(open && failure && table_name && drillTab === "history");
  const assetDrillHistoryQuery = useQuery({
    queryKey: assetDrilldownQueryKey(ds, table_name, connection_id, "history"),
    queryFn: () => getAssetDrillHistory(ds, table_name, connection_id),
    enabled: loadHistorySlice && !assetBundleQuery.data?.history,
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    ...queryIdleOpts,
  });

  const hdr = assetBundleQuery.data?.header ?? assetHeaderQuery.data;
  const fallbackHdr = React.useMemo(() => {
    if (hdr || !failure) return null;
    return {
      datasource: ds,
      table_name,
      failure_streak: 0,
      dq_score: undefined as number | undefined,
      explanation_summary: failure.explanation || "",
      incident: undefined,
      latest_stats: {} as Partial<NodeStats>,
    };
  }, [hdr, failure, ds, table_name]);
  const effectiveHdr = hdr ?? fallbackHdr;
  const summarySlice = assetBundleQuery.data?.summary ?? assetDrillSummaryQuery.data;
  const freshness = useSnapshotFreshness(
    (effectiveHdr?._meta ?? assetBundleQuery.data?._meta) as Record<string, unknown> | undefined,
    undefined,
  );

  React.useEffect(() => {
    if (!open || !effectiveHdr || !assetKey) return;
    if (headerLatencyLoggedRef.current === assetKey) return;
    headerLatencyLoggedRef.current = assetKey;
    drilldownHeaderSettled(assetKey);
  }, [open, effectiveHdr, assetKey]);

  React.useEffect(() => {
    if (!open || !assetKey) return;
    if (tabLoggedRef.current === drillTab) return;
    tabLoggedRef.current = drillTab;
    drilldownRecordTabMount(assetKey, drillTab);
  }, [drillTab, open, assetKey]);

  const groupedHistory = React.useMemo(() => {
    const hist =
      assetBundleQuery.data?.history?.history ?? assetDrillHistoryQuery.data?.history;
    if (!hist || !Array.isArray(hist)) return [];
    const groups: Record<string, any> = {};
    hist.forEach((item: any) => {
      if (!item?.ts) return;
      try {
        const d = new Date(item.ts);
        if (isNaN(d.getTime())) return;
        const date = d.toISOString().split('T')[0];
        if (!groups[date]) {
          groups[date] = { ts: date, failed_count: 0 };
        }
        groups[date].failed_count += (item.failed_count || 1);
      } catch (e) {
        console.error("Failed to parse date in history:", item.ts, e);
      }
    });
    return Object.values(groups).sort((a: any, b: any) => a.ts.localeCompare(b.ts));
  }, [assetBundleQuery.data?.history?.history, assetDrillHistoryQuery.data?.history]);


  const executionDetailsQuery = useQuery({
    queryKey: ["asset_execution", ds, connection_id, table_name],
    queryFn: () => getAssetExecutionDetails(ds, table_name, connection_id),
    enabled: loadExecution && !assetBundleQuery.data?.execution,
    staleTime: DRILL_SLICE_STALE_MS,
    gcTime: DRILL_SLICE_GC_MS,
    ...queryIdleOpts,
  });

  const executionDetails = assetBundleQuery.data?.execution ?? executionDetailsQuery.data;

  const lineagePreview = assetBundleQuery.data?.lineage_preview;
  const lineagePreviewData = lineagePreview?.is_cached
    ? {
        upstream: lineagePreview.upstream ?? [],
        downstream: lineagePreview.downstream ?? [],
        is_cached: true,
      }
    : undefined;

  const lineageQuery = useQuery({
    queryKey: ["lineage", ds, connection_id, table_name],
    queryFn: () => getTableLineage(ds, connection_id || "default", table_name),
    enabled: loadLineage && !lineagePreviewData,
    staleTime: 120_000,
    gcTime: 30 * 60_000,
    ...queryIdleOpts,
  });

  const lineageData = lineageQuery.data ?? lineagePreviewData;

  const businessImpactQuery = useQuery({
    queryKey: ["business_impact", ds, connection_id, table_name],
    queryFn: () => getBusinessImpact(ds, table_name, connection_id || undefined),
    enabled: loadImpact,
    staleTime: 60_000,
    gcTime: 30 * 60_000,
    refetchInterval: (query) => {
      const status = (query.state.data?.extraction_status || "").toLowerCase();
      return status === "running" ? 3000 : false;
    },
    ...queryIdleOpts,
  });

  const businessImpactRefreshMutation = useMutation({
    mutationFn: () => refreshBusinessImpact(ds, table_name, connection_id || undefined),
    onSuccess: async () => {
      toast.success("Re-analyzing dashboard reach — this may take a few minutes…");
      try {
        const result = await pollBusinessImpactUntilReady(ds, table_name, connection_id || undefined, {
          maxAttempts: 120,
          intervalMs: 3000,
        });
        void queryClient.setQueryData(["business_impact", ds, connection_id, table_name], result);
        toast.success("Business impact analysis complete.");
      } catch {
        toast.message("Scan still running — check back shortly.");
        void businessImpactQuery.refetch();
      }
    },
    onError: (err: Error) => toast.error(err?.message || "Failed to start business impact refresh."),
  });

  const businessImpact = businessImpactQuery.data;

  // Reset lineage UI only when the asset changes — not when switching drill tabs.
  React.useEffect(() => {
    setLineageListsReady(false);
  }, [assetKey]);

  // First paint: defer explorer mount one frame. Re-visiting the lineage tab must not
  // reset ready state (cached react-query data should render immediately).
  React.useEffect(() => {
    if (!lineageData) {
      setLineageListsReady(false);
      return;
    }
    const t = window.setTimeout(() => setLineageListsReady(true), 0);
    return () => clearTimeout(t);
  }, [lineageData, lineageQuery.dataUpdatedAt]);

  React.useEffect(() => {
    if (drillTab === "lineage" && lineageData) {
      setLineageListsReady(true);
    }
  }, [drillTab, lineageData]);

  const lineageSyncMutation = useMutation({
    mutationFn: () => refreshTableLineage(ds, table_name, connection_id || undefined),
    onSuccess: async (res) => {
      const mode = res.refresh_mode;
      if (mode === "pubsub") {
        toast.success("Lineage refresh queued. Loading results…");
      } else if (mode === "queued") {
        toast.success("Refreshing from catalog — may take a few minutes…");
      } else if (mode === "inline") {
        toast.success(res.message || "Lineage refreshed from catalog.");
      } else {
        toast.success(res.message || "Lineage refresh started.");
      }
      setLineageRequested(true);

      if (mode === "inline" && connection_id) {
        void queryClient.invalidateQueries({ queryKey: ["lineage", ds, connection_id, table_name] });
        await lineageQuery.refetch();
        return;
      }

      if ((mode === "pubsub" || mode === "queued") && connection_id) {
        try {
          await pollTableLineageUntilReady(ds, connection_id, table_name, {
            maxAttempts: 120,
            intervalMs: 3000,
          });
          void queryClient.invalidateQueries({ queryKey: ["lineage", ds, connection_id, table_name] });
          await lineageQuery.refetch();
          toast.success("Lineage updated.");
        } catch {
          toast.message("Lineage refresh still running — try again shortly.");
        }
      }
    },
    onError: (err: Error) => toast.error(err?.message || "Failed to trigger lineage extraction."),
  });

  const incidentAsset = React.useMemo(() => {
    const h = effectiveHdr;
    const s = summarySlice;
    const r = assetBundleQuery.data?.rules ?? assetDrillRulesQuery.data;
    const hist =
      assetBundleQuery.data?.history?.history ?? assetDrillHistoryQuery.data?.history;
    if (!h && !s) return null;
    return {
      datasource: h?.datasource ?? s?.datasource ?? ds,
      table_name: h?.table_name ?? s?.table_name ?? table_name,
      connection_id,
      failure_snapshot: s?.failure_snapshot,
      failure_streak: h?.failure_streak ?? s?.failure_streak,
      latest_stats: s?.latest_stats ?? h?.latest_stats,
      dq_score: s?.dq_score ?? h?.dq_score,
      explanation_summary: h?.explanation_summary ?? s?.explanation_summary,
      incident: h?.incident,
      rule_wise_failures: (r?.rule_wise_failures as any[]) ?? [],
      history: (hist as any[]) ?? [],
      config: r?.config ?? null,
    };
  }, [
    effectiveHdr,
    summarySlice,
    assetBundleQuery.data,
    assetDrillRulesQuery.data,
    assetDrillHistoryQuery.data?.history,
    ds,
    table_name,
    connection_id,
  ]);

  const failedRules = React.useMemo(
    () =>
      (assetBundleQuery.data?.rules?.rule_wise_failures as any[]) ||
      (assetDrillRulesQuery.data?.rule_wise_failures as any[]) ||
      [],
    [assetBundleQuery.data?.rules?.rule_wise_failures, assetDrillRulesQuery.data?.rule_wise_failures],
  );
  const activeFailedRules = React.useMemo(
    () => failedRules.filter((r: any) => isFailedRuleStatus(r.status)),
    [failedRules],
  );

  if (!failure) return null;

  const severity = String(failure.details?.severity || "MEDIUM").toUpperCase();
  const dqScore = summarySlice?.dq_score ?? effectiveHdr?.dq_score ?? 95;
  const summaryBodyLoading =
    drillTab === "summary" && assetBundleQuery.isPending && !effectiveHdr;

  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) persistUiState();
        onOpenChange(next);
      }}
    >
      <SheetContent className="sm:max-w-[900px] p-0 flex flex-col h-full bg-slate-50 dark:bg-slate-950 border-l border-slate-200 dark:border-slate-800 shadow-2xl font-sans">
        {/* HEADER */}
        <div className="p-6 bg-white dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800">
          <SheetHeader className="space-y-1">
            <div className="flex items-center gap-2 mb-2">
               <Badge className={cn("px-2 py-0 text-[10px] font-black uppercase tracking-widest border-none shadow-sm", 
                 severity === "HIGH" || severity === "CRITICAL" ? "bg-red-600 text-white" : "bg-sky-500 text-white"
               )}>
                 {severity}
               </Badge>
               <Badge
                 variant="outline"
                 className={cn(
                   "text-[10px] font-black uppercase px-2 py-0 border",
                   String(failure.status || "").toUpperCase().includes("FAIL")
                     ? "border-red-300 text-red-600 bg-red-50/80"
                     : "border-slate-300 text-slate-600",
                 )}
               >
                 {String(failure.status || "OBSERVED").toUpperCase()}
               </Badge>
              {table_name.toLowerCase().includes('gold') ? (
                <Badge className="bg-yellow-500/10 text-yellow-600 border border-yellow-500/20 text-[10px] font-black uppercase px-2 py-0">GOLD LAYER</Badge>
              ) : table_name.toLowerCase().includes('silver') ? (
                <Badge className="bg-slate-500/10 text-slate-500 border border-slate-500/20 text-[10px] font-black uppercase px-2 py-0">SILVER LAYER</Badge>
              ) : table_name.toLowerCase().includes('bronze') ? (
                <Badge className="bg-orange-700/10 text-orange-700 border border-orange-700/20 text-[10px] font-black uppercase px-2 py-0">BRONZE LAYER</Badge>
              ) : null}
              <Badge variant="outline" className="text-[10px] font-black border-slate-300 dark:border-slate-700 uppercase px-2 py-0">
                Asset Governance Case
              </Badge>
              {freshness.enabled && (
                <Badge
                  variant={
                    freshness.badgeVariant === "destructive"
                      ? "destructive"
                      : freshness.badgeVariant === "secondary"
                        ? "secondary"
                        : "outline"
                  }
                  className="text-[10px] font-black uppercase px-2 py-0"
                  title="Snapshot freshness (VITE_FRESHNESS_UX)"
                >
                  {freshness.label}
                </Badge>
              )}
              {typeof effectiveHdr?.failure_streak === "number" && effectiveHdr.failure_streak > 0 && (
                <Badge className="bg-orange-500 text-white text-[9px] font-black uppercase px-2 py-0">
                  Streak: {effectiveHdr.failure_streak} Failed Runs
                </Badge>
              )}
              <div className="ml-auto text-[10px] font-bold text-muted-foreground uppercase flex flex-col items-end gap-1 max-w-[min(420px,55%)]">
               <div className="flex items-center gap-1.5 flex-wrap justify-end">
                  <Clock className="w-3 h-3 shrink-0" /> Last run {formatDistanceToNow(new Date(failure.ts), { addSuffix: true })}
               </div>
               <div className="text-[9px] font-mono normal-case text-slate-500 dark:text-slate-400 tracking-tight">
                 Conn {connection_id || "default"}
               </div>
               {assetBundleQuery.isPending && !effectiveHdr && !failure.explanation ? (
                 <Skeleton className="h-4 w-48 max-w-[400px] rounded-md" />
               ) : effectiveHdr?.explanation_summary ? (
                 <div className="text-[11px] font-bold text-red-500 max-w-[400px] text-right truncate">
                   {effectiveHdr.explanation_summary}
                 </div>
               ) : failure.explanation ? (
                 <div className="text-[11px] font-bold text-slate-600 dark:text-slate-300 max-w-[400px] text-right line-clamp-2">
                   {failure.explanation}
                 </div>
               ) : null}
              </div>
            </div>
            <SheetTitle className="text-2xl font-black tracking-tight flex items-center gap-2 text-slate-900 dark:text-white">
              <TableIcon className="h-7 w-7 text-sky-500" />
              <div className="flex flex-col">
                <span>{table_name.split('.').pop()}</span>
                <div className="flex items-center gap-1.5 mt-0.5">
                    <Database className="h-3 w-3 text-slate-400" />
                    <span className="text-[10px] font-mono text-slate-400 uppercase tracking-wider">
                        {datasource} / {table_name}
                    </span>
                    <Button 
                      variant="ghost" 
                      size="icon" 
                      className="h-4 w-4 ml-1 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-indigo-500 transition-colors"
                      onClick={() => {
                        void queryClient.invalidateQueries({ queryKey: ["asset_drill", ds, connection_id || "", table_name] });
                        void queryClient.invalidateQueries({ queryKey: ["asset_execution", ds, connection_id, table_name] });
                        void assetBundleQuery.refetch();
                        void assetDrillRulesQuery.refetch();
                        void assetDrillHistoryQuery.refetch();
                        if (loadExecution) void executionDetailsQuery.refetch();
                        if (lineageRequested) void lineageQuery.refetch();
                      }}
                    >
                      <RefreshCw className="h-2.5 w-2.5" />
                    </Button>
                </div>
              </div>
            </SheetTitle>
          </SheetHeader>
        </div>

        <ScrollArea ref={scrollAreaRootRef} className="flex-1">
          <div className="p-6 space-y-6">
            <Tabs value={drillTab} onValueChange={(v) => setDrillTab(v as DrillTabId)} className="w-full">
              <TabsList className="grid w-full grid-cols-6 bg-slate-200/50 dark:bg-slate-900/50 p-1 rounded-xl h-12 border border-slate-200 dark:border-slate-800 mb-6">
                <TabsTrigger value="summary" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Summary</TabsTrigger>
                <TabsTrigger value="execution" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Execution</TabsTrigger>
                <TabsTrigger value="config" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Rules</TabsTrigger>
                <TabsTrigger value="history" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">History</TabsTrigger>
                <TabsTrigger value="impact" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Impact</TabsTrigger>
                <TabsTrigger value="lineage" className="text-[9px] font-black uppercase tracking-wider rounded-lg data-[state=active]:bg-white data-[state=active]:text-slate-900 dark:data-[state=active]:bg-slate-900 dark:data-[state=active]:text-white data-[state=active]:shadow-sm">Lineage</TabsTrigger>
              </TabsList>
              
              {/* 1. SUMMARY TAB */}
              <TabsContent value="summary" className="space-y-6 animate-in fade-in duration-500">
                {summaryBodyLoading ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
                      <Skeleton className="h-3 w-40" />
                      <div className="grid grid-cols-3 gap-3">
                        <Skeleton className="h-24 rounded-2xl" />
                        <Skeleton className="h-24 rounded-2xl" />
                        <Skeleton className="h-24 rounded-2xl" />
                      </div>
                    </div>
                    <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm flex gap-6">
                      <div className="flex-1 space-y-4">
                        <Skeleton className="h-3 w-32" />
                        <Skeleton className="h-40 rounded-2xl" />
                      </div>
                      <Skeleton className="h-36 w-36 rounded-full shrink-0 self-center" />
                    </div>
                    <div className="md:col-span-2 bg-slate-900 p-6 rounded-2xl border border-slate-800 space-y-3">
                      <Skeleton className="h-3 w-48 bg-slate-700" />
                      <Skeleton className="h-16 w-full rounded-lg bg-slate-800" />
                    </div>
                  </div>
                ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col h-full">
                     <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-6">
                        Reliability Snapshot
                     </div>
                     <div className="grid grid-cols-3 gap-3 flex-1">
                         {[
                         { label: "24h Fail", value: summarySlice?.failure_snapshot?.["1d"], color: "text-red-600" },
                         { label: "7d Fail", value: summarySlice?.failure_snapshot?.["7d"], color: "text-orange-500" },
                         { label: "30d Fail", value: summarySlice?.failure_snapshot?.["30d"], color: "text-slate-900 dark:text-white" },
                         ].map((s) => (
                         <div key={s.label} className="p-4 bg-slate-50 dark:bg-slate-800/30 rounded-2xl border border-slate-100 dark:border-slate-800/50 flex flex-col items-center justify-center transition-all hover:bg-white dark:hover:bg-slate-800 group">
                             <div className="text-[9px] font-black text-slate-400 uppercase tracking-tighter mb-2 group-hover:text-slate-500">{s.label}</div>
                             <div className={cn("text-3xl font-black tracking-tighter tabular-nums leading-none", s.color)}>{s.value ?? 0}</div>
                         </div>
                         ))}
                     </div>
                   </div>
                  
                   <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between gap-8 h-full">
                     <div className="space-y-6 flex-1 h-full flex flex-col justify-between">
                        <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">
                          Incident Status
                        </div>
                        <div className={cn(
                          "flex flex-col items-center justify-center p-6 rounded-2xl border-2 border-dashed transition-all flex-1",
                          effectiveHdr?.incident 
                            ? "bg-red-50 border-red-200 dark:bg-red-950/20 dark:border-red-900/50" 
                            : "bg-sky-50 border-sky-100 dark:bg-sky-950/10 dark:border-sky-900/30"
                        )}>
                            <div className={cn("p-3 rounded-full mb-3", effectiveHdr?.incident ? "bg-red-100 text-red-600" : "bg-sky-100 text-sky-600")}>
                               {effectiveHdr?.incident ? <ShieldAlert className="w-6 h-6" /> : <CheckCircle2 className="w-6 h-6" />}
                            </div>
                            <div className={cn("text-[11px] font-black uppercase tracking-widest text-center", effectiveHdr?.incident ? "text-red-700" : "text-sky-700")}>
                                {effectiveHdr?.incident ? "Active Critical Incident" : "Safe • No Active Incident"}
                            </div>
                        </div>
                     </div>
                     
                     <div className="relative flex flex-col items-center justify-center py-2">
                        <div className="absolute inset-2 rounded-full bento-aura-ring opacity-75 blur-[1px]" />
                        <div className="text-[32px] font-black text-slate-900 dark:text-white absolute inset-0 flex flex-col items-center justify-center pt-1 z-10">
                            <span className="tracking-tighter leading-none">{dqScore}%</span>
                            <span className="text-[9px] text-slate-500 uppercase font-bold tracking-wider">Health</span>
                        </div>
                        <svg className="w-36 h-36 transform -rotate-90 relative z-0">
                           <circle cx="72" cy="72" r="58" stroke="currentColor" strokeWidth="10" fill="white" className="text-slate-100 dark:text-slate-800" />
                           <circle 
                             cx="72" cy="72" r="58" stroke="currentColor" strokeWidth="10" fill="transparent" 
                             strokeDasharray={364}
                             strokeDashoffset={364 - (364 * dqScore) / 100}
                             strokeLinecap="round"
                             className="text-sky-500 transition-all duration-1000 ease-out" 
                           />
                        </svg>
                     </div>
                   </div>
                </div>
                )}

                <div className="bento-aura-mist p-6 rounded-3xl border border-slate-200/80 shadow-sm space-y-2.5">
                   <div className="text-[11px] font-bold text-slate-600 uppercase tracking-widest flex items-center gap-2">
                      <Activity className="w-4 h-4 text-sky-600" /> Root Cause Analysis
                   </div>
                   <div className="text-sm font-semibold text-slate-800 leading-relaxed border-l-4 border-sky-500 pl-5 py-1.5 min-h-[2.5rem]">
                      {effectiveHdr?.explanation_summary || summarySlice?.explanation_summary || failure.explanation || "Analyzing rule failures to derive root cause..."}
                   </div>
                </div>
              </TabsContent>

              {/* 2. EXECUTION DETAILS TAB */}
              <TabsContent value="execution" className="space-y-6 animate-in fade-in duration-500">
                {executionDetailsQuery.isPending && !executionDetails ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <Skeleton className="h-32 rounded-2xl" />
                    <Skeleton className="h-32 rounded-2xl" />
                    <Skeleton className="md:col-span-2 h-48 rounded-2xl" />
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
                        <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Last Execution</div>
                        {executionDetails?.last_execution ? (
                          <div className="space-y-2">
                            <div className="text-xs font-mono text-slate-500 truncate">{executionDetails.last_execution.execution_id}</div>
                            <div className="text-sm font-bold text-slate-900 dark:text-white">
                              {executionDetails.last_execution.execution_ts
                                ? formatDistanceToNow(new Date(executionDetails.last_execution.execution_ts), { addSuffix: true })
                                : "—"}
                            </div>
                            <Badge variant="outline" className="text-[9px] font-black uppercase">
                              {executionDetails.last_execution.status || "UNKNOWN"}
                            </Badge>
                          </div>
                        ) : (
                          <div className="text-sm text-slate-400">No table runs recorded yet.</div>
                        )}
                      </div>
                      <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
                        <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Run Metrics</div>
                        <div className="grid grid-cols-2 gap-3">
                          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/40">
                            <div className="text-[9px] font-black text-slate-400 uppercase">DQ Score</div>
                            <div className="text-2xl font-black text-sky-600">{executionDetails?.dq_score ?? "—"}</div>
                          </div>
                          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/40">
                            <div className="text-[9px] font-black text-slate-400 uppercase">Duration</div>
                            <div className="text-2xl font-black text-slate-900 dark:text-white">
                              {executionDetails?.run_duration_ms != null
                                ? `${(Number(executionDetails.run_duration_ms) / 1000).toFixed(1)}s`
                                : "—"}
                            </div>
                          </div>
                          <div className="p-3 rounded-xl bg-red-50 dark:bg-red-950/20">
                            <div className="text-[9px] font-black text-red-400 uppercase">Failed Rules</div>
                            <div className="text-2xl font-black text-red-600">{executionDetails?.failed_rules_count ?? 0}</div>
                          </div>
                          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/40">
                            <div className="text-[9px] font-black text-slate-400 uppercase">Events</div>
                            <div className="text-2xl font-black text-slate-900 dark:text-white">{executionDetails?.execution_events_count ?? 0}</div>
                          </div>
                        </div>
                      </div>
                    </div>
                    <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-3">Schedule</div>
                      {executionDetails?.schedule?.enabled ? (
                        <div className="flex flex-wrap items-center gap-3 text-sm font-bold text-slate-800 dark:text-slate-200">
                          <Clock className="h-4 w-4 text-sky-500" />
                          <span className="uppercase">{executionDetails.schedule.frequency}</span>
                          <span>at {executionDetails.schedule.time}</span>
                          <span className="text-slate-400">({executionDetails.schedule.timezone})</span>
                          {executionDetails.schedule.cron_expression && (
                            <span className="font-mono text-xs text-slate-500">{executionDetails.schedule.cron_expression}</span>
                          )}
                        </div>
                      ) : (
                        <div className="text-sm text-slate-400">No schedule configured for this table.</div>
                      )}
                    </div>
                    <div className="bg-white dark:bg-slate-900 p-6 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm h-[280px]">
                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-4">Failure Trend (14d)</div>
                      <HistoryBarChart data={executionDetails?.failure_trend ?? []} />
                    </div>
                  </>
                )}
              </TabsContent>

              {/* BUSINESS IMPACT TAB — cache-only read; scan on demand */}
              <TabsContent value="impact" className="space-y-4 animate-in fade-in duration-500">
                <div className="flex justify-end">
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-8 text-[9px] font-black uppercase tracking-wider gap-2"
                    onClick={() => businessImpactRefreshMutation.mutate()}
                    disabled={businessImpactRefreshMutation.isPending}
                  >
                    {businessImpactRefreshMutation.isPending ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <RefreshCw className="h-3 w-3" />
                    )}
                    Re-analyze Reach
                  </Button>
                </div>

                {businessImpactQuery.isPending && !businessImpact ? (
                  <div className="space-y-4">
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                      {[0, 1, 2, 3].map((i) => (
                        <Skeleton key={i} className="h-20 rounded-2xl" />
                      ))}
                    </div>
                    <Skeleton className="h-32 w-full rounded-2xl" />
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Impacted Dashboards</div>
                        <div className="text-xl font-black tabular-nums text-slate-900 dark:text-white">
                          {businessImpact?.dashboard_count ?? 0}
                        </div>
                      </div>
                      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Total Widgets</div>
                        <div className="text-xl font-black tabular-nums text-slate-900 dark:text-white">
                          {businessImpact?.widget_count ?? 0}
                        </div>
                      </div>
                      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Downstream Tables</div>
                        <div className="text-xl font-black tabular-nums text-slate-900 dark:text-white">
                          {businessImpact?.downstream_tables?.length ?? 0}
                        </div>
                      </div>
                      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Impact Score</div>
                        <div className={cn(
                          "text-xl font-black tabular-nums",
                          businessImpact?.critical_impact ? "text-red-600" : "text-slate-900 dark:text-white",
                        )}>
                          {businessImpact?.impact_score ?? 0}
                        </div>
                      </div>
                    </div>

                    {(businessImpact?.extraction_status || "").toLowerCase() === "running" && (
                      <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/50 dark:bg-indigo-950/20 p-4 space-y-2">
                        <div className="flex items-center gap-2 text-[10px] font-black uppercase text-indigo-600">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          Scanning dashboards…
                        </div>
                        {businessImpact?.progress && (
                          <div className="space-y-1">
                            <div className="h-2 rounded-full bg-indigo-100 dark:bg-indigo-900 overflow-hidden">
                              <div
                                className="h-full bg-indigo-500 transition-all"
                                style={{ width: `${Math.min(100, businessImpact.progress.percent ?? 0)}%` }}
                              />
                            </div>
                            <div className="text-[9px] font-bold text-indigo-500 tabular-nums">
                              {businessImpact.progress.current ?? 0} / {businessImpact.progress.total ?? "?"}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-2">Summary</div>
                      <p className="text-sm text-slate-600 dark:text-slate-300">
                        {businessImpact?.summary || "Open this tab after a dashboard lineage scan to see business impact."}
                      </p>
                    </div>

                    {(businessImpact?.downstream_tables?.length ?? 0) > 0 && (
                      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-2">
                        <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
                          <TrendingDown className="h-3 w-3" /> Downstream Tables at Risk
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {businessImpact!.downstream_tables.map((t) => (
                            <Badge key={t} variant="outline" className="text-[9px] font-mono">
                              {t}
                            </Badge>
                          ))}
                        </div>
                      </div>
                    )}

                    {(businessImpact?.dashboards?.length ?? 0) === 0 ? (
                      <div className="py-12 text-center space-y-3 border border-dashed border-slate-200 dark:border-slate-800 rounded-3xl bg-white dark:bg-slate-900">
                        <LayoutDashboard className="h-10 w-10 text-slate-300 mx-auto" />
                        <div className="text-sm font-black text-slate-600 dark:text-slate-300">No dashboard impact found</div>
                        <p className="text-[11px] text-slate-500 max-w-md mx-auto px-4">
                          Run a global dashboard scan from Governance or click Re-analyze Reach to scan Lakeview dashboards for this table.
                        </p>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {businessImpact!.dashboards.map((dash: DashboardImpactItem) => (
                          <Card key={dash.id} className="border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
                            <CardHeader className="py-3 px-4 bg-slate-50/80 dark:bg-slate-900/50 flex flex-row items-center justify-between gap-2">
                              <div className="min-w-0">
                                <CardTitle className="text-sm font-black truncate">{dash.name}</CardTitle>
                                <div className="text-[9px] font-bold text-slate-400 uppercase mt-0.5">
                                  {dash.widgets_count} affected visual{dash.widgets_count === 1 ? "" : "s"}
                                  {dash.connection_name ? ` · ${dash.connection_name}` : ""}
                                </div>
                              </div>
                              <div className="flex items-center gap-2 shrink-0">
                                <Badge className={cn(
                                  "text-[8px] font-black uppercase",
                                  dash.impact_level === "HIGH" ? "bg-red-600" : dash.impact_level === "MEDIUM" ? "bg-amber-500" : "bg-slate-500",
                                )}>
                                  {dash.impact_level}
                                </Badge>
                                {dash.url ? (
                                  <Button variant="ghost" size="icon" className="h-8 w-8" asChild>
                                    <a href={dash.url} target="_blank" rel="noopener noreferrer" title="Open dashboard">
                                      <ExternalLink className="h-3.5 w-3.5" />
                                    </a>
                                  </Button>
                                ) : null}
                              </div>
                            </CardHeader>
                            <CardContent className="px-4 py-3 space-y-2">
                              {(dash.widgets || []).map((w: WidgetImpactItem) => (
                                <button
                                  key={w.id}
                                  type="button"
                                  className="w-full text-left flex items-center justify-between gap-2 p-2 rounded-xl border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                                  onClick={() => setSelectedWidgetSql({ title: w.title || w.id, sql: w.sql || "" })}
                                >
                                  <div className="flex items-center gap-2 min-w-0">
                                    <BarChart3 className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                                    <span className="text-[11px] font-bold truncate">{w.title || w.id}</span>
                                    <Badge variant="outline" className="text-[8px] shrink-0">{w.type || "visual"}</Badge>
                                  </div>
                                  <FileText className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                                </button>
                              ))}
                            </CardContent>
                          </Card>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </TabsContent>

              {/* OPTIONAL LINEAGE TAB — load on demand only */}
              <TabsContent value="lineage" forceMount className="space-y-4 animate-in fade-in duration-500 data-[state=inactive]:hidden">
                {!lineageRequested ? (
                  <div className="py-16 text-center space-y-4 border border-dashed border-slate-200 dark:border-slate-800 rounded-3xl bg-white dark:bg-slate-900">
                    <Layers className="h-10 w-10 text-indigo-400 mx-auto" />
                    <div className="text-sm font-black text-slate-700 dark:text-slate-200">Lineage is optional</div>
                    <p className="text-[11px] text-slate-500 max-w-sm mx-auto">
                      Load upstream/downstream tables from cached Unity Catalog snapshots (24h TTL). No scan runs until you request it.
                    </p>
                    <Button
                      size="sm"
                      className="text-[10px] font-black uppercase tracking-wider"
                      onClick={() => setLineageRequested(true)}
                    >
                      Load Lineage
                    </Button>
                  </div>
                ) : (
                <>
                <div className="flex justify-end">
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-8 text-[9px] font-black uppercase tracking-wider gap-2"
                    onClick={() => lineageSyncMutation.mutate()}
                    disabled={lineageSyncMutation.isPending}
                  >
                    {lineageSyncMutation.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                    Refresh from Catalog
                  </Button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                    <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Upstream</div>
                    <div className="text-xl font-black tabular-nums text-slate-900 dark:text-white">
                      {lineageQuery.isPending && !lineageData ? "—" : lineageData?.upstream?.length ?? 0}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-sm">
                    <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest">Downstream</div>
                    <div className="text-xl font-black tabular-nums text-slate-900 dark:text-white">
                      {lineageQuery.isPending && !lineageData ? "—" : lineageData?.downstream?.length ?? 0}
                    </div>
                  </div>
                </div>
                <div className="bg-slate-50 dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-inner overflow-hidden h-[500px]">
                  {lineageQuery.isPending && !lineageData ? (
                    <div className="p-6 h-full space-y-8">
                      <div className="space-y-3">
                        <Skeleton className="h-3 w-48" />
                        <Skeleton className="h-20 w-full rounded-2xl" />
                        <Skeleton className="h-20 w-full rounded-2xl" />
                        <Skeleton className="h-20 w-full rounded-2xl" />
                      </div>
                      <div className="space-y-3">
                        <Skeleton className="h-3 w-52" />
                        <Skeleton className="h-20 w-full rounded-2xl" />
                        <Skeleton className="h-20 w-full rounded-2xl" />
                      </div>
                    </div>
                  ) : !lineageListsReady ? (
                    <div className="p-6 h-full flex flex-col items-center justify-center gap-3 text-center">
                      <Layers className="h-8 w-8 text-indigo-400 animate-pulse" />
                      <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">
                        Preparing lineage explorer…
                      </div>
                      <Skeleton className="h-32 w-full max-w-md rounded-2xl" />
                    </div>
                  ) : (
                    <LineageUpstreamDownstreamLists
                      lineage={{
                        upstream: lineageData?.upstream,
                        downstream: lineageData?.downstream,
                      }}
                      datasource={datasource}
                      connection_id={connection_id}
                      onNavigateToTable={onNavigateToTable}
                    />
                  )}
                </div>
                </>
                )}
              </TabsContent>

              {/* 3. RULE CONFIG TAB */}
              <TabsContent value="config" className="space-y-4 animate-in fade-in duration-500">
                <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
                  <div className="p-4 border-b border-slate-100 dark:border-slate-800 flex justify-between items-center bg-slate-50/50 dark:bg-slate-800/30">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Active DQ Failures</div>
                    <Badge className="bg-red-600 text-[9px] font-black">
                      {assetDrillRulesQuery.isPending && !assetBundleQuery.data?.rules
                        ? "—"
                        : `${activeFailedRules.length} Issues`}
                    </Badge>
                  </div>
                  <div className="overflow-x-auto">
                    <Table>
                      <TableHeader className="bg-slate-50/50 dark:bg-slate-950/50">
                        <TableRow className="border-slate-100 dark:border-slate-800">
                          <TableHead className="text-[9px] font-black uppercase text-slate-400 h-10 px-6">Rule Logic</TableHead>
                          <TableHead className="text-[9px] font-black uppercase text-slate-400 h-10 px-6">Column</TableHead>
                          <TableHead className="text-[9px] font-black uppercase text-slate-400 h-10 px-6 text-center">Severity</TableHead>
                          <TableHead className="text-[9px] font-black uppercase text-slate-400 h-10 px-6 text-center">Status</TableHead>
                          <TableHead className="text-[9px] font-black uppercase text-slate-400 h-10 px-6 text-right">Last Run</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {assetDrillRulesQuery.isPending && !assetBundleQuery.data?.rules ? (
                          [0, 1, 2, 3, 4].map((i) => (
                            <TableRow key={i} className="border-slate-100 dark:border-slate-800/50">
                              <TableCell className="px-6 py-4"><Skeleton className="h-10 w-full max-w-[220px]" /></TableCell>
                              <TableCell className="px-6 py-4"><Skeleton className="h-6 w-20" /></TableCell>
                              <TableCell className="text-center px-6"><Skeleton className="h-6 w-16 mx-auto" /></TableCell>
                              <TableCell className="text-center px-6"><Skeleton className="h-6 w-14 mx-auto" /></TableCell>
                              <TableCell className="text-right px-6"><Skeleton className="h-4 w-16 ml-auto" /></TableCell>
                            </TableRow>
                          ))
                        ) : activeFailedRules.length === 0 ? (
                          <TableRow>
                            <TableCell colSpan={5} className="px-6 py-10 text-center text-sm text-slate-400">
                              No failed rules found for the latest full DQ scan on this table.
                            </TableCell>
                          </TableRow>
                        ) : (
                        activeFailedRules.map((r: any) => (
                          <TableRow 
                            key={r.rule_id || r.expectation} 
                            className="border-slate-100 dark:border-slate-800/50 hover:bg-slate-50 dark:hover:bg-slate-800/20 cursor-pointer transition-all"
                            onClick={() => setSelectedRuleJson(r)}
                          >
                            <TableCell className="px-6 py-4">
                               <div className="text-[11px] font-black text-slate-900 dark:text-slate-100 uppercase tracking-tight">{r.expectation || r.rule_id?.replace(/^expect_/, '').replace(/_to_/, ' ').replace(/_/g, ' ')}</div>
                               <div className="text-[9px] font-bold text-slate-400 uppercase mt-0.5">{r.rule_id}</div>
                            </TableCell>
                            <TableCell className="px-6 py-4">
                                <Badge variant="outline" className="text-[9px] font-bold border-slate-200">{ruleFailureColumn(r)}</Badge>
                            </TableCell>
                            <TableCell className="text-center px-6">
                               <Badge className={cn("text-[9px] font-black uppercase h-5", 
                                 ruleFailureSeverity(r) === "HIGH" || ruleFailureSeverity(r) === "CRITICAL" ? "bg-red-500" : "bg-blue-500"
                               )}>{ruleFailureSeverity(r)}</Badge>
                            </TableCell>
                            <TableCell className="text-center px-6">
                                <Badge className="bg-red-100 text-red-700 dark:bg-red-950/40 dark:text-red-500 border-none text-[9px] font-black uppercase px-2 h-5">FAIL</Badge>
                            </TableCell>
                            <TableCell className="text-right px-6">
                                <div className="text-[10px] font-bold text-slate-400 tabular-nums">
                                  {r.last_run_ts
                                    ? formatDistanceToNow(new Date(r.last_run_ts), { addSuffix: true })
                                    : "Recently"}
                                </div>
                            </TableCell>
                          </TableRow>
                        ))
                        )}
                      </TableBody>
                    </Table>
                  </div>
                </div>
              </TabsContent>


              {/* 4. HISTORY TAB */}
              <TabsContent value="history" className="space-y-6 animate-in fade-in duration-500">
                <div className="bg-white dark:bg-slate-900 p-6 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm h-[400px]">
                  {assetDrillHistoryQuery.isPending &&
                  !assetBundleQuery.data?.history &&
                  !assetDrillHistoryQuery.data ? (
                    <div className="h-full flex flex-col justify-end gap-3 pt-8">
                      <Skeleton className="h-48 w-full rounded-xl" />
                      <div className="flex justify-between gap-2">
                        <Skeleton className="h-3 flex-1" />
                        <Skeleton className="h-3 flex-1" />
                        <Skeleton className="h-3 flex-1" />
                        <Skeleton className="h-3 flex-1" />
                      </div>
                    </div>
                  ) : (
                  <HistoryBarChart data={groupedHistory} />
                  )}
                </div>
              </TabsContent>
            </Tabs>
          </div>
        </ScrollArea>

        {/* ACTION FOOTER */}
        <div className="p-5 bg-white dark:bg-slate-900 border-t border-slate-200/70 flex gap-3">
           <Button 
             className="flex-1 h-11 bg-slate-900 hover:bg-slate-800 text-white font-semibold text-xs rounded-full shadow-md transition-all active:scale-95 gap-2"
             onClick={() => setIsIncidentOpen(true)}
           >
              <Ticket className="w-4 h-4" />
              {effectiveHdr?.incident ? "Manage Resolution Hub" : "Raise DQ Ticket"}
           </Button>
           <Button 
             variant="outline"
             className="flex-1 h-11 border-slate-200 dark:border-slate-800 font-semibold text-xs rounded-full transition-all active:scale-95 gap-2"
             onClick={async () => {
                setIsRunning(true);
                try {
                   await runRuleManual(datasource, table_name, rule_id, connection_id);
                   toast.success("Governance Audit Triggered!");
                   void queryClient.invalidateQueries({ queryKey: ["asset_drill", ds, connection_id || "", table_name] });
                   void assetHeaderQuery.refetch();
                   void assetDrillSummaryQuery.refetch();
                   void assetDrillRulesQuery.refetch();
                   void assetDrillHistoryQuery.refetch();
                } catch (e) {
                   toast.error("Failed to re-run");
                } finally {
                   setIsRunning(false);
                }
             }}
             disabled={isRunning}
           >
              {isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <ShieldAlert className="w-4 h-4 text-emerald-500" />}
              Verify Now
           </Button>
        </div>

        {/* MODALS */}
        <Dialog open={!!selectedWidgetSql} onOpenChange={(open) => !open && setSelectedWidgetSql(null)}>
          <DialogContent className="sm:max-w-[700px] bg-white border-slate-200 text-slate-900 rounded-3xl overflow-hidden p-0 shadow-2xl">
            <div className="p-6 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
              <DialogTitle className="text-lg font-black tracking-tight text-slate-900">{selectedWidgetSql?.title}</DialogTitle>
            </div>
            <div className="p-8 bg-white">
              <div className="relative group">
                <ScrollArea className="h-[450px] w-full rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
                  <pre className="text-sm font-mono text-black leading-relaxed whitespace-pre-wrap px-1">{selectedWidgetSql?.sql?.trim() || "-- No SQL definition found for this widget."}</pre>
                </ScrollArea>
                {(selectedWidgetSql?.sql?.split('\n').length || 0) > 12 && (
                  <div className="absolute bottom-6 right-8 flex items-center gap-2 px-3 py-2 bg-white/80 backdrop-blur-sm border border-slate-200 rounded-xl shadow-lg animate-bounce duration-2000">
                      <Mouse className="w-4 h-4 text-indigo-500" />
                      <div className="flex flex-col">
                        <span className="text-[9px] font-black uppercase text-slate-900 tracking-tighter">Scrollable</span>
                        <ChevronsDown className="w-3 h-3 text-indigo-400 -mt-1" />
                      </div>
                  </div>
                )}
              </div>
              <div className="mt-6 flex justify-end">
                  <Button variant="outline" className="rounded-xl font-black text-[10px] uppercase tracking-widest border-slate-200" onClick={() => setSelectedWidgetSql(null)}>
                      Close Viewer
                  </Button>
              </div>
            </div>
          </DialogContent>
        </Dialog>

        <Dialog open={!!selectedRuleJson} onOpenChange={(open) => !open && setSelectedRuleJson(null)}>
          <DialogContent className="sm:max-w-[600px] bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden p-0">
            <div className="p-6 border-b border-slate-100 dark:border-slate-800 flex items-center gap-3">
              <DialogTitle className="text-lg font-black tracking-tight uppercase">Rule Definition</DialogTitle>
            </div>
            <div className="p-6">
              <ScrollArea className="h-[300px] w-full rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-4">
                <pre className="text-[11px] font-mono text-slate-700 dark:text-slate-300">{JSON.stringify(selectedRuleJson, null, 2)}</pre>
              </ScrollArea>
            </div>
          </DialogContent>
        </Dialog>

        <IncidentManager 
           open={isIncidentOpen}
           onOpenChange={setIsIncidentOpen}
           asset={incidentAsset ?? { datasource: failure.datasource, table_name: failure.table_name, connection_id }}
           incident={effectiveHdr?.incident}
        />
      </SheetContent>
    </Sheet>
  );
}
