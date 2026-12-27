import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { 
  ShieldAlert, Database, Search, Activity, RefreshCw, Layers, 
  ExternalLink, User, Clock, AlertTriangle, AlertCircle, CheckCircle2,
  TrendingDown, TrendingUp, BarChart3, Ticket, UserPlus,
  LayoutDashboard, X, Download
} from "lucide-react";
import { cn } from "@/lib/utils";
import { formatDistanceToNow } from "date-fns";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { getGovernanceData, type GovernanceAsset, triggerTableExecution, rebuildSummaries } from "@/lib/api-scoring";
import { ExecutionPerformancePanel, type ExecutionPerformanceSummary } from "@/features/rules/ExecutionPerformancePanel";
import { enqueueAssetDrilldownPrefetch } from "@/lib/drilldownPrefetchQueue";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "sonner";
import { IncidentManager } from "./IncidentManager";
import { Progress } from "@/components/ui/progress";
import { useAuth } from "@/contexts/AuthContext";
import { DASHBOARD_ASSETS_ONLY } from "@/lib/demo-config";
import { DownloadMicroIcon } from "@/components/icons/CustomIcons";
import { downloadCsv } from "@/lib/export-utils";

const SLATimer = ({ incident }: { incident: any }) => {
    if (!incident) return null;

    const deadlineRaw =
        incident.sla_resolution_deadline ||
        incident.sla_response_deadline ||
        incident.sla_deadline;
    if (!deadlineRaw) return null;

    const deadline = new Date(deadlineRaw).getTime();
    const created = new Date(incident.created_at).getTime();
    const now = Date.now();
    
    const total = deadline - created;
    const remaining = deadline - now;
    const percent = Math.max(0, Math.min(100, (remaining / total) * 100));
    
    let color = "bg-emerald-500";
    if (percent < 0 || remaining < 0) color = "bg-red-600";
    else if (percent < 50) color = "bg-orange-500";
    
    const hours = Math.floor(Math.abs(remaining) / 3600000);
    const mins = Math.floor((Math.abs(remaining) % 3600000) / 60000);
    
    return (
        <div className="flex flex-col gap-1 w-24">
            <div className="flex justify-between items-center text-[9px] font-bold uppercase tracking-tighter">
                <span className={remaining < 0 ? "text-red-600" : "text-slate-500"}>
                    {remaining < 0 ? "Breached" : "Remaining"}
                </span>
                <span className="tabular-nums">{hours}h {mins}m</span>
            </div>
            <div className="h-1 w-full bg-slate-100 rounded-full overflow-hidden">
                <div 
                    className={cn("h-full transition-all duration-1000", color)} 
                    style={{ width: `${percent}%` }}
                />
            </div>
        </div>
    );
};

import { FilterQuery, timeRangeHubLabel, timeRangeToFailureHours, type DashboardTimeRange } from "@/lib/filter-utils";

/** Background refresh while hub is visible — does not block UI (keepPreviousData). */
const GOVERNANCE_STALE_MS = 60_000;
const GOVERNANCE_REFETCH_INTERVAL_MS = 60_000;

interface GovernanceCenterProps {
    connectionIds?: string[];
    /** When false, polling pauses (e.g. Discovery Feed tab). */
    hubActive?: boolean;
    timeRange?: DashboardTimeRange;
    filters?: FilterQuery;
    onFiltersChange?: (filters: FilterQuery) => void;
    onNavigateToTable: (datasource: string, tableName: string) => void;
    onSelectAsset?: (asset: GovernanceAsset) => void;
    /** Demo mode: table assets only — no incidents, assign user, or raise ticket. */
    assetsOnly?: boolean;
}

export function GovernanceCenter({
    connectionIds,
    hubActive = true,
    timeRange = "24H",
    filters = {},
    onFiltersChange,
    onNavigateToTable,
    onSelectAsset,
    assetsOnly = DASHBOARD_ASSETS_ONLY,
}: GovernanceCenterProps) {
    const queryClient = useQueryClient();
    const { isSuperAdmin } = useAuth();
    const [incidentSheet, setIncidentSheet] = React.useState<{ open: boolean, asset: any, incident?: any }>({
        open: false,
        asset: null
    });
    
    const [viewMode, setViewMode] = React.useState<"monitored" | "all">("all");

    const failureHours = timeRangeToFailureHours(timeRange);

    const { data: govData, isLoading, isError, error, refetch, isFetching } = useQuery({
        queryKey: ["governance_data", connectionIds, viewMode, timeRange],
        queryFn: () => getGovernanceData(connectionIds, viewMode, failureHours),
        enabled: hubActive,
        staleTime: GOVERNANCE_STALE_MS,
        gcTime: 10 * 60_000,
        refetchInterval: hubActive ? GOVERNANCE_REFETCH_INTERVAL_MS : false,
        refetchIntervalInBackground: false,
        refetchOnWindowFocus: hubActive,
        refetchOnReconnect: hubActive,
        placeholderData: keepPreviousData,
        retry: 1,
    });

    const showInitialSkeleton = isLoading && !govData;
    const showBackgroundRefresh = isFetching && !!govData && !showInitialSkeleton;

    const [currentPage, setCurrentPage] = React.useState(1);
    const pageSize = 10;
    
    const [runningDQ, setRunningDQ] = React.useState<Record<string, "running" | "completed" | "failed" | null>>({});
    const [lastRunPerformance, setLastRunPerformance] = React.useState<{
        key: string;
        summary: ExecutionPerformanceSummary;
    } | null>(null);
    
    const handleRunDQ = async (e: React.MouseEvent, asset: GovernanceAsset) => {
        e.stopPropagation();
        const key = `${asset.datasource}:${asset.table_name}:${asset.connection_id || 'legacy'}`;
        
        if (runningDQ[key] === "running") return;
        
        setRunningDQ(prev => ({ ...prev, [key]: "running" }));
        
        // Show immediate feedback
        const toastId = toast.loading(`Initiating Data Quality Scan for ${(asset.table_name || "").split('.').pop()}...`);
        
        try {
            const cid = asset.connection_id || connectionIds?.[0] || "default";
            
            // Call real backend execution API
            const result = await triggerTableExecution(asset.datasource, asset.table_name, cid);
            
            setRunningDQ(prev => ({ ...prev, [key]: "completed" }));
            const perf = result?.execution_performance as ExecutionPerformanceSummary | undefined;
            if (perf) {
                setLastRunPerformance({ key, summary: perf });
            }
            const perfHint = perf
                ? ` · ${perf.engine_used}, ${(perf.total_execution_ms / 1000).toFixed(1)}s`
                : "";
            toast.success(`DQ Scan completed for ${(asset.table_name || "").split('.').pop()}${perfHint}. Dashboard is syncing.`, { id: toastId });
            
            // Refresh data after a short delay to allow background sync to complete
            setTimeout(() => {
                refetch();
                // Reset status after 3s to allow re-run if needed
                setTimeout(() => {
                    setRunningDQ(prev => ({ ...prev, [key]: null }));
                }, 3000);
            }, 1000);
            
        } catch (error: any) {
            console.error("DQ Execution failed:", error);
            setRunningDQ(prev => ({ ...prev, [key]: "failed" }));
            toast.error(`DQ Scan failed: ${error.message || 'Server error'}`, { id: toastId });
            
            // Reset status after 5s
            setTimeout(() => {
                setRunningDQ(prev => ({ ...prev, [key]: null }));
            }, 5000);
        }
    };

    const filteredAssets = React.useMemo(() => {
        if (!govData?.assets) return [];
        let list = govData.assets;

        // Monitored hub ("Failure Tables"): server filters by latest-run failures in ``failure_hours``.
        // All-tables mode ("All Tables"): show all monitored tables regardless of failure status.

        if (filters.searchText) {
            const st = filters.searchText.toLowerCase();
            list = list.filter(a => 
                a.table_name.toLowerCase().includes(st) ||
                a.datasource.toLowerCase().includes(st)
            );
        }
        if (filters.app) {
           list = list.filter(a => (a as any).application?.toLowerCase() === filters.app?.toLowerCase());
        }
        if (filters.severity) {
           const sev = filters.severity.toUpperCase();
           if (sev === "HIGH" || sev === "CRITICAL") {
               list = list.filter(a => a.has_active_incident || (a.fail_count_24h && a.fail_count_24h > 0));
           } else if (sev === "LOW") {
               list = list.filter(a => !a.has_active_incident && (!a.fail_count_24h || a.fail_count_24h === 0));
           }
        }
        if (filters.status) {
           const stat = filters.status.toUpperCase();
           if (stat === "BREACHED") list = list.filter(a => (a as any).sla_status === "BREACHED");
           else if (stat === "ACTIVE" || stat === "HEALTHY") list = list.filter(a => (a as any).sla_status === "ACTIVE" || !(a as any).sla_status);
        }
        
        return list;
    }, [govData, filters]);

    React.useEffect(() => {
        setCurrentPage(1);
    }, [filters, timeRange]);

    const totalPages = Math.ceil(filteredAssets.length / pageSize);
    const paginatedAssets = filteredAssets.slice(
        (currentPage - 1) * pageSize,
        currentPage * pageSize
    );

    // Warm drilldown bundles for visible failing assets so sheet open is instant.
    React.useEffect(() => {
        if (!hubActive || !paginatedAssets.length) return;
        for (const asset of paginatedAssets) {
            if ((asset.fail_count_24h || 0) <= 0 && !asset.has_active_incident) continue;
            if (!asset.table_name || !asset.datasource) continue;
            enqueueAssetDrilldownPrefetch(
                queryClient,
                String(asset.datasource).toLowerCase(),
                asset.table_name,
                asset.connection_id ?? undefined,
                "governance_viewport",
            );
        }
    }, [hubActive, paginatedAssets, queryClient]);

    const getRiskColor = (score: number) => {
        if (score >= 70) return "text-red-600 bg-red-50 border-red-100";
        if (score >= 30) return "text-amber-600 bg-amber-50 border-amber-100";
        return "text-emerald-600 bg-emerald-50 border-emerald-100";
    };

    const getStatusIcon = (asset: GovernanceAsset) => {
        if (assetsOnly) {
            if (asset.status === "NOT_MONITORED") return <Database className="h-4 w-4 text-slate-400" />;
            if (asset.fail_count_24h && asset.fail_count_24h > 0) return <ShieldAlert className="h-4 w-4 text-red-500" />;
            return <CheckCircle2 className="h-4 w-4 text-emerald-500" />;
        }
        if (asset.has_active_incident) return <AlertTriangle className="h-4 w-4 text-amber-500 animate-pulse" />;
        if (asset.fail_count_24h && asset.fail_count_24h > 0) return <ShieldAlert className="h-4 w-4 text-red-500" />;
        return <CheckCircle2 className="h-4 w-4 text-emerald-500" />;
    };

    const colSpan = assetsOnly ? 6 : 9;

    return (
        <div className="flex flex-col gap-4 animate-in fade-in slide-in-from-bottom-2 duration-500">

            {/* MAIN GOVERNANCE GRID */}
            <Card className="bento-card rounded-3xl bg-white dark:bg-card overflow-hidden">
                <CardHeader className="bg-slate-50/50 border-b border-slate-100 px-6 py-4 flex flex-row items-center justify-between">
                    <div className="space-y-1">
                        <CardTitle className="text-sm font-bold tracking-tight flex items-center gap-2 text-slate-900">
                            <Layers className="h-4 w-4 text-sky-500" /> {assetsOnly ? "Table Assets" : "Asset Governance Hub"}
                            {govData?.summary && (
                                <div className="ml-2 flex items-center gap-2">
                                    <Badge variant="secondary" className="rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700 border-slate-200/70">
                                        Tables: {govData.summary.total_tables || 0}
                                    </Badge>
                                    <Badge variant="secondary" className="rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700 border-slate-200/70">
                                        Failing: {(govData.summary as any).failure_tables ?? 0}
                                    </Badge>
                                    <Badge variant="secondary" className={cn("rounded-full text-[10px] font-semibold", 
                                        ((govData.summary.monitored_tables || 0) / (govData.summary.total_tables || 1)) >= 0.8 ? "pill-excellent" : "pill-warning"
                                    )}>
                                        Coverage: {Math.round(((govData.summary.monitored_tables || 0) / (govData.summary.total_tables || 1)) * 100)}%
                                    </Badge>
                                </div>
                            )}
                        </CardTitle>
                        <p className="text-xs text-slate-500 flex items-center gap-2 flex-wrap">
                            <span>
                                {viewMode === "monitored"
                                    ? `Tables with failed rules on their latest DQ run in the ${timeRangeHubLabel(timeRange)} (${filteredAssets.length} shown).`
                                    : `All monitored tables (${filteredAssets.length} shown). Switch to Failure Tables to filter alerts.`}
                            </span>
                            {showBackgroundRefresh && (
                                <span className="inline-flex items-center gap-1 text-sky-600 font-semibold">
                                    <RefreshCw className="h-3 w-3 animate-spin" aria-hidden />
                                    Syncing
                                </span>
                            )}
                        </p>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0">
                        <Button
                            variant="outline"
                            size="sm"
                            className="h-8 px-3.5 rounded-full text-xs font-semibold gap-1.5 border-slate-200/80 hover:bg-slate-50"
                            disabled={filteredAssets.length === 0}
                            onClick={() => {
                                downloadCsv(
                                    `dq-compliance-report-${new Date().toISOString().slice(0, 10)}.csv`,
                                    [
                                        "table_name",
                                        "datasource",
                                        "connection_id",
                                        "dq_score",
                                        "dq_status",
                                        "rules_total",
                                        "failure_count_24h",
                                        "fail_count_7d",
                                        "fail_count_30d",
                                        "last_run_at",
                                    ],
                                    filteredAssets.map((a) => {
                                        const scoreVal = a.latest_dq_score ?? a.dq_score;
                                        return [
                                            a.table_name || "",
                                            a.datasource || "",
                                            a.connection_id || "",
                                            scoreVal != null ? Number(scoreVal).toFixed(1) : "",
                                            a.dq_status || a.last_run_status || a.status || "",
                                            a.rules_total ?? "",
                                            a.failure_count_24h ?? a.fail_count_24h ?? 0,
                                            a.fail_count_7d ?? "",
                                            a.fail_count_30d ?? "",
                                            a.last_run_at || a.latest_ts || "",
                                        ];
                                    }),
                                );
                            }}
                        >
                            <DownloadMicroIcon className="h-3.5 w-3.5" />
                            Export CSV
                        </Button>
                        <div className="flex items-center bg-slate-100 p-1 rounded-full border border-slate-200/70 shrink-0">
                            <Button
                                variant="ghost"
                                size="sm"
                                className={cn(
                                    "h-7 px-3.5 text-[11px] font-semibold rounded-full transition-all",
                                    viewMode === "monitored"
                                      ? "bg-slate-900 text-white shadow-sm hover:bg-slate-800 hover:text-white"
                                      : "text-slate-600 hover:text-slate-900",
                                )}
                                onClick={() => {
                                    setViewMode("monitored");
                                }}
                            >
                                Failure Tables
                            </Button>
                            <Button
                                variant="ghost"
                                size="sm"
                                className={cn(
                                    "h-7 px-3.5 text-[11px] font-semibold rounded-full transition-all",
                                    viewMode === "all"
                                      ? "bg-slate-900 text-white shadow-sm hover:bg-slate-800 hover:text-white"
                                      : "text-slate-600 hover:text-slate-900",
                                )}
                                onClick={() => setViewMode("all")}
                            >
                                All Tables
                            </Button>
                        </div>
                    </div>
                </CardHeader>
                {lastRunPerformance && (
                    <div className="px-6 py-3 border-b border-border/40 bg-muted/10">
                        <ExecutionPerformancePanel summary={lastRunPerformance.summary} />
                    </div>
                )}
                <CardContent className="p-0">
                    <div className="overflow-y-auto max-h-[480px] relative custom-scrollbar">
                        <table className="w-full text-left border-collapse">
                            <thead className="sticky top-0 bg-white z-20 border-b border-border/40 shadow-sm">
                                <tr className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
                                    <th className="px-6 py-2.5 w-12 text-center bg-white">Status</th>
                                    <th className="px-6 py-2.5 bg-white">Table Asset</th>
                                    {!assetsOnly && (
                                      <>
                                    <th className="px-6 py-2.5 bg-white">Application</th>
                                    <th className="px-6 py-2.5 text-center bg-white">
                                        <div className="flex items-center justify-center gap-1">
                                            SLA
                                            <select 
                                                className="ml-1 bg-muted/50 border-none text-[9px] font-bold uppercase rounded cursor-pointer w-16"
                                                value={filters.status || ""}
                                                onChange={e => onFiltersChange?.({ ...filters, status: e.target.value || undefined })}
                                            >
                                                <option value="">All</option>
                                                <option value="ACTIVE">Active</option>
                                                <option value="BREACHED">Breached</option>
                                            </select>
                                        </div>
                                    </th>
                                      </>
                                    )}
                                    {assetsOnly && (
                                    <th className="px-6 py-2.5 text-center bg-white">DQ Status</th>
                                    )}
                                    <th className="px-6 py-2.5 text-center bg-white">DQ Score</th>
                                    <th className="px-6 py-2.5 bg-white">Last Activity</th>
                                    {!assetsOnly && <th className="px-6 py-2.5 bg-white">Owner</th>}
                                    <th className="px-6 py-2.5 text-right bg-white">
                                        {!assetsOnly && Object.keys(filters).length > 0 && (
                                            <Button variant="ghost" size="sm" className="h-6 text-[9px] px-2 text-muted-foreground hover:text-foreground" onClick={() => onFiltersChange?.({})}>
                                                Clear Filters
                                            </Button>
                                        )}
                                        {assetsOnly && "Open"}
                                    </th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-border/30">
                                {isError ? (
                                    <tr>
                                        <td colSpan={colSpan} className="px-6 py-12 text-center">
                                            <div className="flex flex-col items-center justify-center space-y-3">
                                                <div className="h-12 w-12 bg-red-50 text-red-500 rounded-full flex items-center justify-center">
                                                    <AlertCircle className="h-6 w-6" />
                                                </div>
                                                <div className="text-sm font-bold text-red-800">Failed to load governance data</div>
                                                <p className="text-[10px] text-red-600 font-medium max-w-[300px] mx-auto">
                                                    {(error as any)?.message || "The server encountered an error while processing asset metadata."}
                                                </p>
                                                <Button variant="outline" size="sm" className="mt-2 h-7 text-[10px] border-red-200 text-red-700 hover:bg-red-50" onClick={() => refetch()}>
                                                    Try Again
                                                </Button>
                                            </div>
                                        </td>
                                    </tr>
                                ) : showInitialSkeleton ? (
                                    [1,2,3,4,5].map(i => (
                                        <tr key={i}><td colSpan={colSpan} className="px-6 py-4"><Skeleton className="h-12 w-full rounded-lg" /></td></tr>
                                    ))
                                ) : paginatedAssets.length === 0 ? (
                                    <tr>
                                      <td colSpan={colSpan} className="px-6 py-16 text-center">
                                        {(govData?.summary?.monitored_tables === 0 && viewMode === "monitored") ? (
                                            <div className="flex flex-col items-center justify-center space-y-4 max-w-sm mx-auto">
                                                <div className="h-16 w-16 bg-indigo-50 text-indigo-600 rounded-full flex items-center justify-center mb-2">
                                                    <Layers className="h-8 w-8" />
                                                </div>
                                                <h3 className="text-lg font-black text-slate-800">Activate Your Governance</h3>
                                                <p className="text-sm font-medium text-slate-500">
                                                    We found <span className="text-indigo-600 font-bold">{govData?.summary?.total_tables || 0} tables</span> across your connections, but none are currently monitored.
                                                </p>
                                                <div className="flex flex-col items-center gap-3 mt-4">
                                                    <Button className="font-bold uppercase tracking-wider text-[10px] h-10 px-8 bg-indigo-600 hover:bg-indigo-700 shadow-lg shadow-indigo-100 transition-all hover:scale-105" onClick={() => setViewMode("all")}>
                                                        View & Activate Tables
                                                    </Button>
                                                    <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest italic">Run DQ on any table to activate observability</p>
                                                </div>
                                            </div>
                                        ) : (
                                            <div className="flex flex-col items-center justify-center space-y-4 py-8">
                                              <div className="h-12 w-12 bg-slate-50 text-slate-400 rounded-full flex items-center justify-center">
                                                  <Layers className="h-6 w-6" />
                                              </div>
                                              <div className="text-center">
                                                <div className="text-sm font-black text-slate-800">No assets found for current context</div>
                                                <p className="text-[10px] text-slate-500 font-medium max-w-[200px] mx-auto mt-1">
                                                  Try adjusting your filters or selecting a different connection from the header.
                                                </p>
                                              </div>
                                              
                                              {Object.keys(filters).length > 0 ? (
                                                <Button variant="outline" size="sm" className="h-8 text-[10px] font-bold uppercase tracking-wider" onClick={() => onFiltersChange?.({})}>
                                                    Clear All Filters
                                                </Button>
                                              ) : (
                                                isSuperAdmin && connectionIds && connectionIds.length === 1 && (
                                                    <Button 
                                                        variant="outline" 
                                                        size="sm" 
                                                        className="h-9 gap-2 text-[10px] font-bold uppercase tracking-wider border-amber-200 text-amber-700 hover:bg-amber-50"
                                                        onClick={async () => {
                                                            const tid = toast.loading("Repairing connection metadata...");
                                                            try {
                                                                await rebuildSummaries(connectionIds[0]);
                                                                toast.success("Connection sync repaired. Refreshing...", { id: tid });
                                                                setTimeout(() => refetch(), 1000);
                                                            } catch (e: any) {
                                                                toast.error(`Repair failed: ${e.message}`, { id: tid });
                                                            }
                                                        }}
                                                    >
                                                        <RefreshCw className="h-3.5 w-3.5" />
                                                        Repair Connection Sync
                                                    </Button>
                                                )
                                              )}
                                            </div>
                                        )}
                                      </td>
                                    </tr>
                                ) : (
                                    paginatedAssets.map((asset) => (
                                                <tr 
                                                  key={`${asset.datasource}:${asset.table_name}:${asset.connection_id || 'legacy'}`} 
                                                  className="hover:bg-slate-50/80 transition-all cursor-pointer group border-b border-border/30"
                                                  onClick={() => onSelectAsset?.(asset)}
                                                >
                                                    <td className="px-6 py-4">
                                                        <div className="flex justify-center">{getStatusIcon(asset)}</div>
                                                    </td>
                                                    <td className="px-6 py-4">
                                                        <div className="flex flex-col min-w-0">
                                                            <div className="font-bold text-[13px] text-slate-900 truncate group-hover:text-indigo-600 transition-colors">{(asset.table_name || "unknown").split('.').pop()}</div>
                                                            <div className="flex items-center gap-1.5 mt-0.5">
                                                                <Database className="h-3 w-3 text-slate-400" />
                                                                <span className="text-[10px] font-bold uppercase tracking-tighter text-slate-400">{asset.datasource}</span>
                                                                <span className="h-1 w-1 rounded-full bg-slate-300" />
                                                                <span className="text-[10px] font-medium text-slate-400 truncate max-w-[150px]">{asset.table_name}</span>
                                                                {asset.connection_id && (
                                                                    <Badge variant="outline" className="text-[8px] font-black uppercase px-1 py-0 border-slate-200 text-slate-400 bg-slate-50/50 scale-90 origin-left">
                                                                        {asset.connection_id.length > 8 ? asset.connection_id.substring(0, 8) + '...' : asset.connection_id}
                                                                    </Badge>
                                                                )}
                                                            </div>
                                                        </div>
                                                    </td>
                                                    {!assetsOnly && (
                                                    <td className="px-6 py-4">
                                                        <div className="flex items-center gap-1.5">
                                                            <Layers className="h-3.5 w-3.5 text-indigo-400" />
                                                            <Badge variant="secondary" className="bg-indigo-50 text-indigo-700 hover:bg-indigo-100 border border-indigo-100 w-fit px-2 py-0.5 text-[10px] font-bold uppercase tracking-tight">
                                                                {asset.application || "Unmapped"}
                                                            </Badge>
                                                        </div>
                                                    </td>
                                                    )}
                                                    <td className="px-6 py-4 text-center">
                                                        {asset.status === "NOT_MONITORED" ? (
                                                            <Badge className="bg-slate-100 text-slate-500 border-slate-200 text-[9px] font-black px-2 py-0.5 rounded shadow-sm uppercase">
                                                                Not Monitored
                                                            </Badge>
                                                        ) : assetsOnly ? (
                                                            <Badge className={cn(
                                                                "text-[10px] font-semibold px-3 py-0.5 rounded-full uppercase",
                                                                asset.fail_count_24h && asset.fail_count_24h > 0
                                                                    ? "pill-critical"
                                                                    : "pill-excellent"
                                                            )}>
                                                                {asset.fail_count_24h && asset.fail_count_24h > 0 ? "Failing" : "Healthy"}
                                                            </Badge>
                                                        ) : (
                                                            <div className="flex flex-col items-center gap-1.5">
                                                                <Badge className={cn(
                                                                    "text-[9px] font-black px-2 py-0.5 rounded border shadow-sm",
                                                                    (asset as any).sla_status === "BREACHED" ? "bg-red-600 text-white border-red-700" :
                                                                    (asset as any).sla_status === "APPROACHING" ? "bg-orange-500 text-white border-orange-600 animate-pulse" :
                                                                    (asset as any).sla_status === "ACTIVE" ? "bg-blue-500 text-white border-blue-600" :
                                                                    "bg-emerald-500 text-white border-emerald-600"
                                                                )}>
                                                                    {(asset as any).sla_status || "HEALTHY"}
                                                                </Badge>
                                                                {asset.incident?.status && (
                                                                    <Badge variant="outline" className="text-[8px] font-black uppercase tracking-widest border-slate-200 text-slate-500 bg-white">
                                                                        {asset.incident.status}
                                                                    </Badge>
                                                                )}
                                                                {asset.incident?.escalation_queue && (
                                                                    <div className="text-[9px] font-bold text-slate-500 uppercase tracking-wider">
                                                                        {asset.incident.escalation_queue}
                                                                    </div>
                                                                )}
                                                                {asset.incident && <SLATimer incident={asset.incident} />}
                                                            </div>
                                                        )}
                                                    </td>
                                                    <td className="px-6 py-4 text-center">
                                                        {(() => {
                                                            const rawScore = asset.latest_dq_score ?? asset.dq_score;
                                                            if (rawScore == null || asset.status === "NOT_MONITORED") {
                                                                return <span className="text-[11px] font-semibold text-slate-400">—</span>;
                                                            }
                                                            const scoreNum = Number(rawScore);
                                                            const pillClass =
                                                                scoreNum >= 90
                                                                    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                                                    : scoreNum >= 70
                                                                        ? "bg-amber-50 text-amber-700 border-amber-200"
                                                                        : "bg-red-50 text-red-700 border-red-200";
                                                            return (
                                                                <Badge variant="outline" className={cn("text-[11px] font-bold tabular-nums rounded-full px-2.5 py-0.5", pillClass)}>
                                                                    {scoreNum.toFixed(1)}%
                                                                </Badge>
                                                            );
                                                        })()}
                                                    </td>
                                                    <td className="px-6 py-4">
                                                        <div className="flex flex-col gap-1 max-w-[180px]">
                                                            <span className="text-[11px] font-bold text-slate-700 truncate">
                                                                {(asset as any).last_activity || "No recent activity"}
                                                            </span>
                                                            {!assetsOnly && (asset as any).failure_source && (
                                                                <span className="text-[9px] text-slate-400 font-medium">Source: {(asset as any).failure_source}</span>
                                                            )}
                                                        </div>
                                                    </td>
                                                    {!assetsOnly && (
                                                    <td className="px-6 py-4">
                                                        <div className="flex items-center gap-2">
                                                            {asset.status === "NOT_MONITORED" ? (
                                                                <span className="text-[10px] text-slate-300 font-bold uppercase tracking-widest">—</span>
                                                            ) : (asset.incident?.assigned_user || asset.incident?.assignee) ? (
                                                                <>
                                                                    <div className="h-7 w-7 rounded-full bg-indigo-100 flex items-center justify-center">
                                                                        <User className="h-3.5 w-3.5 text-indigo-600" />
                                                                    </div>
                                                                    <div className="flex flex-col">
                                                                         <span className="text-[11px] font-bold text-slate-700">{((asset.incident.assigned_user || asset.incident.assignee || "Unassigned") as string).split('@')[0]}</span>
                                                                         <span className="text-[9px] font-medium text-slate-400">Assigned</span>
                                                                    </div>
                                                                </>
                                                            ) : asset.fail_count_24h && asset.fail_count_24h > 0 ? (
                                                                <Button variant="ghost" size="sm" className="h-7 gap-1.5 text-indigo-600 hover:text-indigo-700 hover:bg-indigo-50 px-2 rounded-lg">
                                                                    <UserPlus className="h-3 w-3" />
                                                                    <span className="text-[10px] font-bold uppercase tracking-wider">Assign Fix</span>
                                                                </Button>
                                                            ) : (
                                                                <span className="text-[10px] text-slate-400 font-bold uppercase tracking-widest">Unassigned</span>
                                                            )}
                                                        </div>
                                                    </td>
                                                    )}
                                                    <td className="px-6 py-4 text-right">
                                                        <div className="flex justify-end gap-2">
                                                            {asset.status === "NOT_MONITORED" ? (
                                                                <Button 
                                                                    variant={runningDQ[`${asset.datasource}:${asset.table_name}`] === "completed" ? "outline" : "default"} 
                                                                    size="sm" 
                                                                    className={cn(
                                                                        "h-8 gap-1.5 text-[10px] font-black uppercase tracking-wider px-3",
                                                                        runningDQ[`${asset.datasource}:${asset.table_name}`] === "completed" ? "border-emerald-200 text-emerald-700 bg-emerald-50" :
                                                                        runningDQ[`${asset.datasource}:${asset.table_name}`] === "failed" ? "bg-red-600 hover:bg-red-700" :
                                                                        "bg-indigo-600 hover:bg-indigo-700"
                                                                    )}
                                                                    onClick={(e) => handleRunDQ(e, asset)}
                                                                    disabled={runningDQ[`${asset.datasource}:${asset.table_name}`] === "running"}
                                                                >
                                                                    {runningDQ[`${asset.datasource}:${asset.table_name}`] === "running" ? (
                                                                        <><RefreshCw className="h-3 w-3 animate-spin" /> Running...</>
                                                                    ) : runningDQ[`${asset.datasource}:${asset.table_name}`] === "completed" ? (
                                                                        <><CheckCircle2 className="h-3 w-3" /> Done</>
                                                                    ) : runningDQ[`${asset.datasource}:${asset.table_name}`] === "failed" ? (
                                                                        <><ShieldAlert className="h-3 w-3" /> Retry</>
                                                                    ) : (
                                                                        <><Activity className="h-3 w-3" /> Run DQ</>
                                                                    )}
                                                                </Button>
                                                            ) : !assetsOnly && asset.fail_count_24h && asset.fail_count_24h > 0 && !asset.has_active_incident ? (
                                                                <Button 
                                                                    variant="default" 
                                                                    size="sm" 
                                                                    className="h-8 gap-1.5 bg-red-600 hover:bg-red-700 text-[10px] font-black uppercase tracking-wider px-3"
                                                                    onClick={(e) => {
                                                                        e.stopPropagation();
                                                                        setIncidentSheet({ open: true, asset });
                                                                    }}
                                                                >
                                                                    <Ticket className="h-3 w-3" /> Raise Incident
                                                                </Button>
                                                            ) : !assetsOnly && asset.has_active_incident ? (
                                                                <Button 
                                                                    variant="outline" 
                                                                    size="sm" 
                                                                    className="h-8 gap-1.5 border-blue-200 text-blue-700 hover:bg-blue-50 text-[10px] font-black uppercase tracking-wider px-3"
                                                                    onClick={(e) => {
                                                                        e.stopPropagation();
                                                                        setIncidentSheet({ open: true, asset, incident: asset.incident });
                                                                    }}
                                                                >
                                                                    Manage
                                                                </Button>
                                                            ) : null}
                                                            <Button 
                                                                variant="ghost" 
                                                                size="icon" 
                                                                className="h-8 w-8 p-0 hover:bg-slate-200/50"
                                                                onClick={(e) => {
                                                                    e.stopPropagation();
                                                                    onNavigateToTable(asset.datasource, asset.table_name);
                                                                }}
                                                            >
                                                                <ExternalLink className="h-3.5 w-3.5 text-slate-400" />
                                                            </Button>
                                                        </div>
                                                    </td>
                                                </tr>
                                    ))
                                )
                            }
                            </tbody>
                        </table>
                    </div>

                    {/* PAGINATION CONTROLS */}
                    {totalPages > 1 && (
                        <div className="px-6 py-3 border-t border-border/40 flex items-center justify-between bg-muted/5">
                            <div className="text-[10px] font-bold text-muted-foreground uppercase tracking-wider">
                                Page <span className="text-foreground">{currentPage}</span> of {totalPages}
                                <span className="ml-4 opacity-50">Showing {paginatedAssets.length} of {filteredAssets.length} assets</span>
                            </div>
                            <div className="flex items-center gap-2">
                                <Button
                                    variant="outline"
                                    size="sm"
                                    className="h-8 px-3 text-[10px] font-bold uppercase tracking-widest bg-white disabled:opacity-40"
                                    onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                                    disabled={currentPage === 1}
                                >
                                    Previous
                                </Button>
                                <Button
                                    variant="outline"
                                    size="sm"
                                    className="h-8 px-3 text-[10px] font-bold uppercase tracking-widest bg-white disabled:opacity-40"
                                    onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
                                    disabled={currentPage === totalPages}
                                >
                                    Next
                                </Button>
                            </div>
                        </div>
                    )}
                </CardContent>
            </Card>


            {!assetsOnly && (
            <IncidentManager 
                open={incidentSheet.open}
                onOpenChange={(open) => setIncidentSheet(prev => ({ ...prev, open }))}
                asset={incidentSheet.asset}
                incident={incidentSheet.incident}
            />
            )}
        </div>
    );
}
