import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  AlertCircle, ArrowRight, ArrowUpRight, Database, Search, ShieldAlert, Sparkles, TrendingDown, TrendingUp, Filter, BarChart2, Activity, RefreshCw, Layers, LayoutDashboard, UserCheck, Columns, CheckCircle2
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { formatDistanceToNow, subDays, subHours, isAfter } from "date-fns";
import { cn } from "@/lib/utils";
import { 
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend, AreaChart, Area,
} from "recharts";
import { useConnectionContext, type Datasource as DatasourceType } from "@/contexts/ConnectionContext";
import { getUserDisplayName, useAuth } from "@/contexts/AuthContext";
import { apiGet } from "@/lib/api";
import { useNavigate, useSearchParams } from "react-router-dom";
import { 
  getDashboardShell,
  getDashboardWidgetKpiContext,
  getDashboardWidgetPriorityAssets,
  getDashboardWidgetFeedFailures,
  getDashboardWidgetRuleTrends,
  type SummariesResponse, 
  type FailureItem 
} from "@/lib/api-scoring";
import { enqueueAssetDrilldownPrefetch } from "@/lib/drilldownPrefetchQueue";
import { ObservationFailureTableRow, ObservationFailureTableRowSkeleton } from "@/components/observations/ObservationFailureTableRow";
import { Skeleton } from "@/components/ui/skeleton";
import { isConnectionAllowed } from "@/lib/auth-utils";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { ObservationDrilldown } from "@/components/observations/ObservationDrilldown";
import { GovernanceCenter } from "@/components/dashboard/GovernanceCenter";
import { FilterQuery, parseFilterQuery, buildFilterString, urlParamsToFilterQuery, filterQueryToURLParams, timeRangeCutoff, timeRangeToTrendDays, timeRangeFailureLabel, failureCountForTimeRange, type DashboardTimeRange } from "@/lib/filter-utils";
import { SmartSearch } from "@/components/dashboard/SmartSearch";
import { X } from "lucide-react";
import { ApplicationsOverview } from "@/components/dashboard/ApplicationsOverview";
import { DASHBOARD_ASSETS_ONLY, INTEGRATION_DATASOURCES } from "@/lib/demo-config";
import {
  AnalyticsChartCardIcon,
  AnalyticsGraphCardIcon,
  AnalyticsLineChartIcon,
  AnalyticsWaveIcon,
  RefreshMicroIcon,
} from "@/components/icons/CustomIcons";
import { downloadCsv } from "@/lib/export-utils";

type DashboardTab = "governance" | "technical";

function getSeverityColor(sev: string | null | undefined) {
  const s = String(sev || "").toUpperCase();
  if (s === "HIGH" || s === "CRITICAL" || s === "ALERT") return "bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-400 dark:border-red-800";
  if (s === "MEDIUM" || s === "WARN") return "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-400 dark:border-blue-800";
  if (s === "LOW" || s === "OK") return "bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-400 dark:border-green-800";
  return "bg-muted text-muted-foreground border-border";
}

function getSeverityBadge(sev: string | null | undefined) {
  const s = String(sev || "MEDIUM").toUpperCase();
  return <Badge variant="outline" className={cn("text-[10px] font-bold uppercase tracking-wider", getSeverityColor(s))}>{s}</Badge>;
}

export default function Dashboard() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { connections, activeConnectionId, setActiveConnectionId, setSelectedDs, setSelectedTable } = useConnectionContext();
  const { user, isSuperAdmin } = useAuth();

  const [searchParams, searchParamsSetter] = useSearchParams();

  // -- Filter State (Initialize from URL)
  const [filters, setFilters] = React.useState<FilterQuery>(() => urlParamsToFilterQuery(searchParams));
  const [timeRange, setTimeRange] = React.useState<DashboardTimeRange>("24H");
  const [activeTab, setActiveTab] = React.useState<DashboardTab>("governance");

  // Sync Filters -> URL
  React.useEffect(() => {
    const newParams = filterQueryToURLParams(filters);
    if (newParams.toString() !== searchParams.toString()) {
      searchParamsSetter(newParams, { replace: true });
    }
  }, [filters, searchParams, searchParamsSetter]);

  const activeIds = React.useMemo(() => {
    return INTEGRATION_DATASOURCES.flatMap((ds) => activeConnectionId?.[ds] ?? []).filter(Boolean);
  }, [activeConnectionId]);

  // Reset filters when activeIds (selected connections) change to prevent stale filters returning empty results
  React.useEffect(() => {
    setFilters({});
  }, [activeIds.join(",")]);


  // -- UI State
  const [selectedFailure, setSelectedFailure] = React.useState<FailureItem | null>(null);

  const filteredConnections = React.useMemo(() => {
    return connections.filter((c) =>
      isConnectionAllowed(
        {
          allowedDatasources: user?.allowedDatasources || [],
          allowedConnections: user?.allowedConnections || [],
          allowedTables: user?.allowedTables || [],
        },
        c.datasource || "",
        c.connection_name,
        c.id,
        isSuperAdmin,
      ),
    );
  }, [connections, user, isSuperAdmin]);

  const queryIds = React.useMemo(() => {
    const allowedIds = filteredConnections.map((c) => c.id).filter(Boolean) as string[];
    const allowed = new Set(allowedIds);
    if (isSuperAdmin) {
      return activeIds.length > 0 ? activeIds : allowedIds;
    }
    const fromActive = activeIds.filter((id) => allowed.has(id));
    if (fromActive.length > 0) return fromActive;
    return allowedIds;
  }, [activeIds, filteredConnections, isSuperAdmin]);

  // Shell is metadata-only; never block the dashboard if it fails.
  const { data: shellData, isLoading: isShellLoading } = useQuery({
    queryKey: ["dashboard_shell", queryIds],
    queryFn: () => getDashboardShell(queryIds.length > 0 ? queryIds : undefined),
    staleTime: 5 * 60 * 1000,
    retry: false,
  });

  const { data: kpiData, isLoading: isKpiLoading, isFetching: isKpiFetching, refetch: refetchKpi } = useQuery({
    queryKey: ["dashboard_kpi", queryIds],
    queryFn: () => getDashboardWidgetKpiContext(queryIds.length > 0 ? queryIds : undefined),
    staleTime: 5 * 60 * 1000,
    retry: 2,
  });

  const trendDays = timeRangeToTrendDays(timeRange);

  const feedFailureLimit = 50;

  const { data: feedFailuresResponse, isLoading: isFeedLoading, isFetching: isFeedFetching, refetch: refetchFeed } = useQuery({
    queryKey: ["dashboard_feed_failures", queryIds, feedFailureLimit],
    queryFn: () => getDashboardWidgetFeedFailures(queryIds.length > 0 ? queryIds : undefined, feedFailureLimit),
    enabled: activeTab === "technical",
    staleTime: 2 * 60 * 1000,
    retry: 1,
  });

  const ruleTrendsDays = Math.min(90, trendDays);

  const {
    data: ruleTrendsData,
    isLoading: isTrendsLoading,
    isFetching: isTrendsFetching,
    isError: isTrendsError,
    error: ruleTrendsError,
    refetch: refetchTrends,
  } = useQuery({
    queryKey: ["dashboard_rule_trends", queryIds, ruleTrendsDays],
    queryFn: () => getDashboardWidgetRuleTrends(queryIds.length > 0 ? queryIds : undefined, ruleTrendsDays),
    enabled: true,
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  const priorityAssetsLimit = 10;

  const { data: priorityAssetsData, isLoading: isPriorityLoading, isFetching: isPriorityFetching, refetch: refetchPriority } = useQuery({
    queryKey: ["dashboard_priority_assets", queryIds, priorityAssetsLimit],
    queryFn: () => getDashboardWidgetPriorityAssets(queryIds.length > 0 ? queryIds : undefined, priorityAssetsLimit),
    enabled: activeTab === "technical",
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  const { data: topAppsData, isLoading: isAppsLoading } = useQuery({
    queryKey: ["top_risk_apps", activeIds],
    queryFn: () => {
      const params = new URLSearchParams();
      if (activeIds.length > 0) {
        activeIds.forEach(id => params.append("connection_ids", id));
      }
      return apiGet<{ apps: any[] }>(`/dashboard/top-risk-apps?${params.toString()}`);
    },
    enabled: activeTab === "technical" && activeIds.length > 0,
    staleTime: 5 * 60 * 1000,
  });

  const isSyncing =
    isKpiFetching ||
    (activeTab === "technical" && (isFeedFetching || isTrendsFetching || isPriorityFetching || isAppsLoading));

  const dashboardMetrics = React.useMemo(() => {
    return (kpiData?.metrics || {}) as Record<string, any>;
  }, [kpiData]);

  const dashboardFailures = React.useMemo(
    () => (feedFailuresResponse?.items || []) as FailureItem[],
    [feedFailuresResponse]
  );

  const dashboardAssets = React.useMemo(() => {
    return (priorityAssetsData?.assets || []) as any[];
  }, [priorityAssetsData]);

  const dashboardHighRiskAssets = React.useMemo(() => {
    const raw = priorityAssetsData?.assets || [];
    return raw.map((t: Record<string, any>) => ({
      ...t,
      risk_score:
        typeof t.risk_score === "number"
          ? t.risk_score
          : Math.min(99, Number(t.fail_count_24h || 0) * 8),
      risk_delta: typeof t.risk_delta === "number" ? t.risk_delta : 0,
      risk_breakdown: (t.risk_breakdown as Record<string, number>) || {},
    }));
  }, [priorityAssetsData]);

  const ruleTrendsSeries = React.useMemo(() => {
    const s = ruleTrendsData?.series;
    return Array.isArray(s) ? s : [];
  }, [ruleTrendsData]);

  const ruleTrendsHasActivity = React.useMemo(
    () => ruleTrendsSeries.some((p) => (p.passed ?? 0) > 0 || (p.failed ?? 0) > 0),
    [ruleTrendsSeries],
  );

  const suggestions = React.useMemo(() => {
    const apps = new Set<string>();

    const extract = (assetList: any[]) => {
      assetList.forEach(a => {
        if (a.application) apps.add(a.application);
      });
    };

    if (dashboardAssets.length) extract(dashboardAssets);

    return {
      apps: Array.from(apps),
      statuses: ["ACTIVE", "BREACHED", "HEALTHY"],
    };
  }, [dashboardAssets]);

  const failuresList = React.useMemo(() => {
    let list: FailureItem[] = dashboardFailures || [];
    
    // 1. Time range filtering
    const cutoff = timeRangeCutoff(timeRange);
    if (cutoff) {
      list = list.filter((f) => isAfter(new Date(f.ts), cutoff));
    }

    // 2. Search Text filtering
    if (filters.searchText) {
      list = list.filter(f => 
        f.table_name.toLowerCase().includes(filters.searchText!.toLowerCase()) || 
        f.rule_id.toLowerCase().includes(filters.searchText!.toLowerCase())
      );
    }

    // 3. Application / Team (Simulated mapping if not directly on failure item)
    if (filters.app) {
       list = list.filter(f => (f as any).application?.toLowerCase() === filters.app?.toLowerCase());
    }

    // 4. Severity filtering
    if (filters.severity) {
      const targetSev = filters.severity.toUpperCase();
      list = list.filter(f => {
        const sev = String(f.details?.severity || "MEDIUM").toUpperCase();
        if (targetSev === "HIGH" || targetSev === "P1" || targetSev === "P2") return sev === "HIGH" || sev === "CRITICAL" || sev === "ALERT";
        if (targetSev === "MEDIUM" || targetSev === "P3") return sev === "MEDIUM" || sev === "WARN";
        if (targetSev === "LOW" || targetSev === "P4") return sev === "LOW" || sev === "OK";
        return sev === targetSev;
      });
    }

    // 5. Impact filtering
    if (filters.impact) {
      const imp = filters.impact.toLowerCase();
      if (imp === "kpi") {
        list = list.filter(f => (f as any).kpi_impact_count > 0);
      } else if (imp === "dashboard") {
        list = list.filter(f => (f as any).dashboard_impact_count > 0);
      } else if (imp === "critical") {
        list = list.filter(f => (f as any).is_critical_impact);
      }
    }

    return list.slice(0, 50);
  }, [dashboardFailures, filters, timeRange]);

  const globalSummaryData = React.useMemo(() => {
    const metrics = dashboardMetrics as Record<string, unknown>;
    const openIncidents = kpiData?.active_incidents_count ?? 0;
    const impactedApps = kpiData?.impacted_apps_count ?? 0;
    const breachCount = kpiData?.breach_count ?? 0;
    const totalIncidents7d = kpiData?.total_incidents_7d ?? 0;
    const totalTables = Number(metrics.total_tables ?? 0);
    const failingTables = Number(metrics.failing_tables_count ?? 0);
    return {
      health_score: kpiData?.dq_health ?? Number(metrics.avg_dq_score ?? 0),
      active_incidents: openIncidents,
      p1_p2_incidents: kpiData?.p1_p2_incidents ?? 0,
      impacted_apps: impactedApps,
      breach_rate: totalIncidents7d > 0 ? Math.round((breachCount / totalIncidents7d) * 1000) / 10 : 0,
      breach_count: breachCount,
      total_incidents_7d: totalIncidents7d,
      failures_in_window: failureCountForTimeRange(metrics, timeRange),
      total_tables: totalTables,
      failing_tables: failingTables,
      coverage_pct:
        totalTables > 0
          ? Math.round((Math.max(0, totalTables - failingTables) / totalTables) * 1000) / 10
          : 100,
    };
  }, [kpiData, dashboardMetrics, timeRange]);
  
  const lowestTables = React.useMemo(() => {
    let all: any[] = dashboardAssets || [];
    if (filters.searchText) {
      all = all.filter(t => t.table_name.toLowerCase().includes(filters.searchText!.toLowerCase()));
    }
    return all;
  }, [dashboardAssets, filters]);

  const handleNavigateToTable = (datasource: string, tableName: string, connectionId?: string) => {
    setSelectedDs(datasource);
    setSelectedTable(tableName);
    if (connectionId) {
      setActiveConnectionId(datasource as DatasourceType, connectionId);
    }
    setSelectedFailure(null);
    navigate("/tables");
  };

  const bqChartSeries = React.useMemo(() => {
    if (ruleTrendsSeries.length > 0) {
      return ruleTrendsSeries.slice(-7).map((pt: any) => {
        const passed = Number(pt.passed ?? 0);
        const failed = Number(pt.failed ?? 0);
        const total = passed + failed;
        const score = total > 0 ? Math.round((passed / total) * 100) : Math.round(globalSummaryData.health_score || 100);
        return {
          label: String(pt.date || "").slice(5) || "Day",
          score,
          passed,
          failed,
        };
      });
    }
    const base = Math.round(globalSummaryData.health_score || 100);
    return [
      { label: "D-5", score: Math.max(70, base - 4) },
      { label: "D-4", score: Math.max(72, base - 2) },
      { label: "D-3", score: Math.max(75, base - 1) },
      { label: "D-2", score: base },
      { label: "D-1", score: base },
      { label: "Now", score: base },
    ];
  }, [ruleTrendsSeries, globalSummaryData.health_score]);

  if (!isShellLoading && queryIds.length === 0 && filteredConnections.length === 0) {
    const hasPlatformConnections = connections.length > 0;
    return (
      <div className="flex h-full w-full flex-col items-center justify-center bg-slate-50 gap-4 animate-in fade-in duration-700">
        <div className="p-8 bg-white rounded-3xl shadow-xl shadow-slate-200/50 border border-slate-100 flex flex-col items-center max-w-md text-center">
          <div className="h-16 w-16 bg-blue-50 rounded-2xl flex items-center justify-center mb-6">
            <Layers className="h-8 w-8 text-sky-600" />
          </div>
          <h2 className="text-2xl font-black tracking-tight text-slate-900 mb-2">
            {hasPlatformConnections ? "No connections in your scope" : "Set up your first connection"}
          </h2>
          <p className="text-sm font-medium text-muted-foreground leading-relaxed">
            {hasPlatformConnections
              ? "Your account does not have access to any data connections yet. Ask a Super Admin to assign connection scope in User Management."
              : "You don't have any data sources integrated yet. Visit the Integrations page to get started."}
          </p>
          <Button
            variant="default"
            className="mt-6"
            onClick={() => navigate(hasPlatformConnections ? "/settings" : "/integrations")}
          >
            {hasPlatformConnections ? "Open settings" : "Go to integrations"}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 w-full flex-col bg-transparent gap-4">
      {/* PILL FILTER BAR */}
      <div className="flex flex-wrap shrink-0 items-center justify-between gap-3 rounded-3xl border border-slate-200/75 bg-white/95 px-5 py-2.5 shadow-[0_6px_24px_-6px_rgba(15,23,42,0.05)] backdrop-blur-md"
        title={shellData ? `Dashboard snapshot contract v${shellData.snapshot_version} (widgets load separately)` : undefined}
      >
        <div className="flex flex-1 flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs font-bold text-slate-800 mr-1 whitespace-nowrap">
            <AnalyticsWaveIcon className="h-6 w-6" />
            Observability
          </div>

          {activeIds.length === 0 && (
            <div className="px-2.5 py-0.5 bg-sky-50 text-sky-700 rounded-full text-[10px] font-bold border border-sky-200/70 flex items-center gap-1 whitespace-nowrap">
              <UserCheck className="w-3 h-3" /> My Workspace Context
            </div>
          )}
          
          <div className="flex flex-wrap items-center gap-2">
            <SmartSearch value={filters} onChange={setFilters} suggestions={suggestions} />

            {/* Filter Chips */}
            {Object.entries(filters).map(([k, v]) => {
              if (k === 'searchText' || !v) return null;
              return (
                <Badge key={k} variant="secondary" className="bg-sky-50 text-sky-700 hover:bg-sky-100 border border-sky-200 rounded-full text-[10px] gap-1 px-2.5 py-0.5 font-bold uppercase cursor-default">
                  {k}:{v}
                  <X 
                    className="h-3 w-3 cursor-pointer opacity-70 hover:opacity-100" 
                    onClick={() => {
                      const newFilters = { ...filters };
                      delete (newFilters as any)[k];
                      setFilters(newFilters);
                    }} 
                  />
                </Badge>
              );
            })}

            {Object.keys(filters).length > 0 && (
              <Button 
                variant="ghost" 
                size="sm" 
                className="h-7 rounded-full text-[10px] font-bold text-slate-500 px-2.5"
                onClick={() => {
                  setFilters({});
                }}
              >
                Clear All
              </Button>
            )}
            
            <Select value={timeRange} onValueChange={(v) => setTimeRange(v as DashboardTimeRange)}>
              <SelectTrigger className="h-8 w-[140px] rounded-full bg-slate-50 border-slate-200/80 shadow-none text-xs font-semibold">
                <SelectValue placeholder="Time Range" />
              </SelectTrigger>
              <SelectContent className="rounded-2xl">
                <SelectItem value="1H">Last 1 hour</SelectItem>
                <SelectItem value="24H">Last 24 hours</SelectItem>
                <SelectItem value="7D">Last 7 days</SelectItem>
                <SelectItem value="30D">Last 30 days</SelectItem>
                <SelectItem value="ALL">All time</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        
        <div className="flex items-center gap-2">
          {!DASHBOARD_ASSETS_ONLY && (
          <div className="flex items-center p-1 bg-slate-100 rounded-full mr-1 border border-slate-200/60">
            <Button 
                variant={activeTab === "governance" ? "default" : "ghost"} 
                size="sm" 
                className={cn("h-7 text-[11px] font-semibold px-3.5 rounded-full", activeTab === "governance" ? "bg-slate-900 text-white shadow-sm" : "text-slate-600")}
                onClick={() => setActiveTab("governance")}
            >
                <ShieldAlert className="w-3 h-3 mr-1.5" /> Governance Hub
            </Button>
            <Button 
                variant={activeTab === "technical" ? "default" : "ghost"} 
                size="sm" 
                className={cn("h-7 text-[11px] font-semibold px-3.5 rounded-full", activeTab === "technical" ? "bg-slate-900 text-white shadow-sm" : "text-slate-600")}
                onClick={() => setActiveTab("technical")}
            >
                <Activity className="w-3 h-3 mr-1.5" /> Discovery Feed
            </Button>
          </div>
          )}
          <Button 
            size="sm" 
            className="h-8 rounded-full px-4 text-xs font-semibold gap-2 bg-slate-900 text-white hover:bg-slate-800 shadow-sm transition-all active:scale-95" 
            onClick={() => {
              void queryClient.invalidateQueries({ queryKey: ["dashboard_shell"] });
              void queryClient.invalidateQueries({ queryKey: ["dashboard_kpi"] });
              void queryClient.invalidateQueries({ queryKey: ["dashboard_feed_failures"] });
              void queryClient.invalidateQueries({ queryKey: ["dashboard_rule_trends"] });
              void queryClient.invalidateQueries({ queryKey: ["dashboard_priority_assets"] });
              void queryClient.invalidateQueries({ queryKey: ["top_risk_apps"] });
              void queryClient.invalidateQueries({ queryKey: ["governance_data"] });
            }}
            disabled={isSyncing}
          >
            <RefreshMicroIcon className="h-3.5 w-3.5" spinning={isSyncing} />
            Sync Dashboard
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-full space-y-5 pb-6">

          {/* LUMINOUS BENTO COMMAND CENTER SHOWCASE */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
            {/* LEFT COLUMN: Narrative Health Insight + Key KPI Cards */}
            <div className="lg:col-span-4 flex flex-col gap-3.5">
              <div className="bento-card bento-aura-mist p-5 flex flex-col justify-between min-h-[175px]">
                <div className="space-y-2">
                  <p className="text-[17px] font-bold tracking-tight text-slate-900 leading-snug">
                    {getUserDisplayName(user) || "Team"},{" "}
                    <span className="text-sky-700">
                      {globalSummaryData.failing_tables === 0
                        ? "your data pipelines are performing reliably."
                        : `${globalSummaryData.failing_tables} monitored table(s) need attention.`}
                    </span>
                  </p>
                  <p className="text-xs text-slate-600 leading-relaxed">
                    Continuous warehouse rules, live column profiling, and anomaly gates across {globalSummaryData.total_tables || 0} monitored table(s) are active.
                  </p>
                </div>
                <div className="flex items-center gap-2 pt-3">
                  <button
                    type="button"
                    onClick={() => navigate("/tables")}
                    className="inline-flex items-center gap-2 rounded-full bg-slate-900 text-white px-4 py-1.5 text-xs font-semibold hover:bg-slate-800 transition-all shadow-sm"
                  >
                    Open Catalog <ArrowUpRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3.5 flex-1">
                <div className="bento-card p-4 flex flex-col justify-between cursor-pointer hover:border-sky-200" onClick={() => navigate("/tables")}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-500">{timeRangeFailureLabel(timeRange)}</span>
                    <span className={cn("px-2 py-0.5 rounded-full text-[10px] font-semibold", globalSummaryData.failures_in_window === 0 ? "pill-excellent" : "pill-critical")}>
                      {globalSummaryData.failures_in_window === 0 ? "Excellent" : "Alert"}
                    </span>
                  </div>
                  <div className="flex items-end justify-between mt-3">
                    {isKpiLoading ? <Skeleton className="h-8 w-16 rounded-xl" /> : (
                      <span className="text-2xl font-extrabold tracking-tight tabular-nums text-slate-900">
                        {globalSummaryData.failures_in_window}
                      </span>
                    )}
                    <span className="ink-circle-btn"><ArrowUpRight className="h-4 w-4" /></span>
                  </div>
                </div>

                <div className="bento-card p-4 flex flex-col justify-between cursor-pointer hover:border-sky-200" onClick={() => navigate("/tables")}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-500">Failing Tables</span>
                    <span className={cn("px-2 py-0.5 rounded-full text-[10px] font-semibold", globalSummaryData.failing_tables === 0 ? "pill-excellent" : "pill-warning")}>
                      {globalSummaryData.failing_tables === 0 ? "Healthy" : "Active"}
                    </span>
                  </div>
                  <div className="flex items-end justify-between mt-3">
                    {isKpiLoading ? <Skeleton className="h-8 w-16 rounded-xl" /> : (
                      <span className="text-2xl font-extrabold tracking-tight tabular-nums text-slate-900">
                        {globalSummaryData.failing_tables}
                        <span className="text-sm font-semibold text-slate-400"> / {globalSummaryData.total_tables}</span>
                      </span>
                    )}
                    <span className="ink-circle-btn"><ArrowUpRight className="h-4 w-4" /></span>
                  </div>
                </div>
              </div>
            </div>

            {/* CENTER COLUMN: Hero Swirling Cyan Aura Health Score + Precision Ruler + Gradient Bento Tiles */}
            <div className="lg:col-span-4 flex flex-col gap-3.5">
              <div className="bento-card p-5 flex flex-col items-center justify-between relative overflow-hidden">
                <div className="relative flex items-center justify-center w-40 h-40">
                  <div className="absolute inset-1 rounded-full bento-aura-ring opacity-85 blur-[2px]" />
                  <div className="relative z-10 w-28 h-28 rounded-full bg-white/95 shadow-inner flex flex-col items-center justify-center text-center">
                    <span className="text-[10px] font-semibold text-slate-500 leading-tight">Platform<br />Health Score</span>
                    {isKpiLoading ? <Skeleton className="h-9 w-16 mt-1 rounded-xl" /> : (
                      <span className="text-4xl font-extrabold tracking-tighter text-slate-900 tabular-nums mt-0.5">
                        {Math.round(globalSummaryData.health_score)}<span className="text-lg font-bold text-sky-500">%</span>
                      </span>
                    )}
                  </div>
                </div>

                <div className="rounded-full border border-slate-200/80 bg-slate-50/90 px-3.5 py-1 text-[11px] font-semibold text-slate-700 mt-1">
                  {globalSummaryData.health_score >= 90 ? "All Systems Optimal" : "Review Suggested"}
                </div>

                {/* Precision ruler tick-mark indicator matching reference */}
                <div className="w-full pt-3 mt-2 border-t border-slate-100">
                  <div className="flex items-end justify-between px-2 h-5">
                    {Array.from({ length: 21 }).map((_, idx) => {
                      const activeIdx = Math.round((Math.min(100, Math.max(0, globalSummaryData.health_score)) / 100) * 20);
                      const isActive = idx === activeIdx;
                      const isMajor = idx % 5 === 0;
                      return (
                        <div
                          key={idx}
                          className={cn(
                            "rounded-full transition-all",
                            isActive
                              ? "w-1 h-5 bg-sky-500 shadow-[0_0_8px_rgba(14,165,233,0.75)]"
                              : isMajor
                                ? "w-[1.5px] h-3.5 bg-slate-300"
                                : "w-[1px] h-2 bg-slate-200",
                          )}
                        />
                      );
                    })}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3.5 flex-1">
                <div
                  className="rounded-3xl bento-aura-cyan p-4 flex flex-col justify-between cursor-pointer hover:shadow-md transition-all border border-sky-200/60"
                  onClick={() => navigate("/tables")}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-sm font-bold text-slate-900 leading-tight">Rule<br />Insights</div>
                    <AnalyticsGraphCardIcon className="h-8 w-8" />
                  </div>
                  <div className="inline-flex items-center justify-between gap-2 bg-white/90 rounded-full px-3 py-1 text-[11px] font-semibold text-slate-800 mt-3 shadow-sm">
                    <span>{globalSummaryData.total_tables} Assets</span>
                    <ArrowRight className="h-3 w-3" />
                  </div>
                </div>

                <div
                  className="rounded-3xl bento-aura-mint p-4 flex flex-col justify-between cursor-pointer hover:shadow-md transition-all border border-teal-200/60"
                  onClick={() => navigate("/alerts")}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-sm font-bold text-slate-900 leading-tight">Action<br />Plan &amp; Gates</div>
                    <AnalyticsChartCardIcon className="h-8 w-8" />
                  </div>
                  <div className="inline-flex items-center justify-between gap-2 bg-white/90 rounded-full px-3 py-1 text-[11px] font-semibold text-slate-800 mt-3 shadow-sm">
                    <span>Policies</span>
                    <ArrowRight className="h-3 w-3" />
                  </div>
                </div>
              </div>
            </div>

            {/* RIGHT COLUMN: Workspace Profile + Smooth Health Trend Spline Curve */}
            <div className="lg:col-span-4 flex flex-col gap-3.5">
              <div className="bento-card p-4 flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="h-11 w-11 rounded-full bg-gradient-to-br from-sky-400 to-cyan-600 p-0.5 shadow-sm shrink-0">
                    <div className="h-full w-full rounded-full bg-white flex items-center justify-center text-xs font-extrabold text-slate-900">
                      {getUserDisplayName(user).substring(0, 2).toUpperCase() || "DA"}
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-slate-900 truncate">{getUserDisplayName(user) || "User"}</div>
                    <div className="text-[11px] text-slate-500 truncate">
                      {filteredConnections.length} Active Connection{filteredConnections.length === 1 ? "" : "s"} · {globalSummaryData.coverage_pct}% Healthy
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => navigate("/integrations")}
                  className="ink-circle-btn"
                  title="Manage Connections"
                >
                  <ArrowUpRight className="h-4 w-4" />
                </button>
              </div>

              <div className="bento-card p-5 flex-1 flex flex-col justify-between min-h-[210px]">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <AnalyticsLineChartIcon className="h-8 w-8" />
                    <div>
                      <div className="text-xs font-medium text-slate-500">Quality Health Curve</div>
                      <div className="text-2xl font-extrabold tracking-tight text-slate-900 tabular-nums">
                        {globalSummaryData.health_score.toFixed(1)}%
                      </div>
                    </div>
                  </div>
                  <span className="text-xs font-semibold text-slate-400 tabular-nums">Target 95 – 100%</span>
                </div>

                <div className="h-[120px] w-full mt-2">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={bqChartSeries} margin={{ top: 8, right: 6, left: -28, bottom: 0 }}>
                      <defs>
                        <linearGradient id="bentoHealthFill" x1="0" y1="0" x2="1" y2="0">
                          <stop offset="0%" stopColor="#38bdf8" stopOpacity={0.28} />
                          <stop offset="60%" stopColor="#2dd4bf" stopOpacity={0.22} />
                          <stop offset="100%" stopColor="#10b981" stopOpacity={0.3} />
                        </linearGradient>
                        <linearGradient id="bentoHealthStroke" x1="0" y1="0" x2="1" y2="0">
                          <stop offset="0%" stopColor="#0ea5e9" />
                          <stop offset="55%" stopColor="#22d3ee" />
                          <stop offset="100%" stopColor="#34d399" />
                        </linearGradient>
                      </defs>
                      <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fontSize: 10, fill: "#94a3b8" }} />
                      <YAxis domain={[0, 105]} axisLine={false} tickLine={false} tick={{ fontSize: 10, fill: "#94a3b8" }} />
                      <Tooltip
                        contentStyle={{ borderRadius: "16px", border: "1px solid #e2e8f0", boxShadow: "0 10px 25px rgba(15,23,42,0.08)", fontSize: "11px" }}
                      />
                      <Area
                        type="monotone"
                        dataKey="score"
                        stroke="url(#bentoHealthStroke)"
                        strokeWidth={3}
                        fill="url(#bentoHealthFill)"
                        dot={{ r: 3.5, fill: "#0ea5e9", stroke: "#ffffff", strokeWidth: 2 }}
                        name="Health %"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>

                <div className="flex items-center justify-center gap-5 pt-2 text-[11px] font-medium text-slate-600">
                  <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-rose-400" />Critical</span>
                  <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-amber-400" />Normal</span>
                  <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-sky-400" />Excellent</span>
                </div>
              </div>
            </div>
          </div>

          {(DASHBOARD_ASSETS_ONLY || activeTab === "governance") ? (
             <GovernanceCenter 
                connectionIds={queryIds}
                hubActive={DASHBOARD_ASSETS_ONLY || activeTab === "governance"}
                timeRange={timeRange}
                filters={filters}
                onFiltersChange={(nf) => {
                   setFilters(nf);
                }}
                onNavigateToTable={handleNavigateToTable} 
                onSelectAsset={(asset) => {
                   enqueueAssetDrilldownPrefetch(
                     queryClient,
                     String(asset.datasource || "").toLowerCase(),
                     asset.table_name,
                     asset.connection_id ?? undefined,
                     "governance",
                   );
                   setSelectedFailure({
                      execution_id: asset.latest_execution_id || "adhoc",
                      ts: asset.latest_ts || new Date().toISOString(),
                      datasource: asset.datasource,
                      table_name: asset.table_name,
                      connection_id: asset.connection_id,
                      rule_id: "overview",
                      status: (asset.fail_count_24h || 0) > 0 ? "FAIL" : "PASS",
                   } as any);
                }}
             />
          ) : (
          <div className="flex flex-col gap-4 animate-in fade-in duration-500 min-h-0">
            <ApplicationsOverview
              apps={topAppsData?.apps || []}
              isLoading={isAppsLoading}
              scrollMaxHeight="max-h-[200px]"
            />

            {/* Discovery Feed: fixed viewport band on xl+; stacked panels scroll on smaller screens */}
            <div className="flex flex-col xl:grid xl:grid-cols-12 gap-4 xl:items-stretch xl:h-[min(720px,calc(100vh-15.5rem))]">
              {/* Observation Feed */}
              <Card className="shadow-none border border-border/60 rounded-xl flex flex-col min-h-0 h-[min(420px,55vh)] xl:h-full bg-white dark:bg-card overflow-hidden xl:col-span-8">
                <CardHeader className="shrink-0 bg-muted/10 px-4 py-2.5 border-b border-border/60 flex flex-row items-center justify-between">
                  <CardTitle className="text-[11px] font-bold uppercase tracking-widest text-foreground flex items-center gap-2">
                    <ShieldAlert className="h-3.5 w-3.5 text-red-500 shrink-0" />
                    Observation Feed
                    {!isFeedLoading && (
                      <Badge variant="secondary" className="text-[9px] font-bold h-5 px-1.5">
                        {failuresList.length}
                      </Badge>
                    )}
                  </CardTitle>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={failuresList.length === 0}
                    className="h-6 text-[10px] font-bold text-muted-foreground tracking-wider uppercase underline-offset-4 hover:underline"
                    onClick={() => {
                      downloadCsv(
                        `dq-observation-feed-${new Date().toISOString().slice(0, 10)}.csv`,
                        [
                          "execution_id",
                          "timestamp",
                          "datasource",
                          "connection_id",
                          "table_name",
                          "rule_id",
                          "expectation",
                          "column",
                          "severity",
                          "status",
                          "unexpected_count",
                          "total_count",
                        ],
                        failuresList.map((f) => [
                          f.execution_id,
                          f.ts,
                          f.datasource,
                          f.connection_id ?? "",
                          f.table_name,
                          f.rule_id,
                          f.expectation,
                          f.column_name ?? "",
                          f.details?.severity ?? "MEDIUM",
                          f.status,
                          f.unexpected_count ?? 0,
                          f.total_count ?? 0,
                        ]),
                      );
                    }}
                  >
                    Export CSV
                  </Button>
                </CardHeader>
                <CardContent className="p-0 flex-1 min-h-0 overflow-hidden">
                  <ScrollArea className="h-full w-full">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-100 dark:bg-slate-900 text-[10px] uppercase tracking-widest font-bold text-slate-600 dark:text-slate-300 sticky top-0 border-b border-slate-200 dark:border-slate-800 z-20">
                        <tr>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-left font-bold w-[25%] text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Table Context</th>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-left font-bold text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Rule / Expectation</th>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-left font-bold w-[15%] text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Column(s)</th>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-center font-bold w-20 text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Severity</th>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-center font-bold w-24 text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Impact</th>
                          <th className="sticky top-0 z-20 bg-slate-100 dark:bg-slate-900 px-4 py-2.5 text-right font-bold w-24 text-slate-800 dark:text-slate-200 border-b border-slate-200 dark:border-slate-800">Last Run</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {isFeedLoading ? (
                          [1, 2, 3, 4, 5].map((i) => <ObservationFailureTableRowSkeleton key={i} />)
                        ) : failuresList.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="px-4 py-12 text-center text-sm font-medium text-muted-foreground">
                              No failure events to display.
                            </td>
                          </tr>
                        ) : (
                          failuresList.map((f) => (
                            <ObservationFailureTableRow
                              key={f.execution_id + f.rule_id}
                              failure={f}
                              onSelect={setSelectedFailure}
                            />
                          ))
                        )}
                      </tbody>
                    </table>
                  </ScrollArea>
                </CardContent>
              </Card>

              {/* Right rail: trends + risk widgets */}
              <div className="flex flex-col gap-4 min-h-0 xl:col-span-4 xl:h-full xl:min-h-0">
                <Card className="shadow-none border border-border/60 rounded-xl overflow-hidden bg-white dark:bg-card shrink-0">
                  <CardHeader className="shrink-0 bg-muted/10 px-4 py-2 border-b border-border/60">
                    <CardTitle className="text-[11px] font-bold uppercase tracking-widest text-foreground flex items-center gap-2">
                      <BarChart2 className="h-3.5 w-3.5 text-blue-500 shrink-0" /> Rule Trends
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="p-2 pt-3 pb-3">
                    {isTrendsLoading ? (
                      <div className="flex flex-col gap-2 h-[168px] justify-end">
                        <div className="flex items-end gap-1 h-full px-2">
                          {[1, 2, 3, 4, 5, 6, 7].map((i) => (
                            <Skeleton key={i} className="flex-1" style={{ height: `${20 + (i % 5) * 12}%` }} />
                          ))}
                        </div>
                        <Skeleton className="h-4 w-full" />
                      </div>
                    ) : isTrendsError ? (
                      <div className="h-[168px] flex flex-col items-center justify-center gap-2 px-4 text-center">
                        <p className="text-[11px] font-bold text-red-600">Could not load rule trends</p>
                        <p className="text-[10px] text-muted-foreground max-w-[240px]">
                          {(ruleTrendsError as Error)?.message || "Request failed. Try Sync Dashboard or check the API."}
                        </p>
                        <Button variant="outline" size="sm" className="h-7 text-[10px]" onClick={() => void refetchTrends()}>
                          Retry
                        </Button>
                      </div>
                    ) : ruleTrendsSeries.length === 0 || !ruleTrendsHasActivity ? (
                      <div className="h-[168px] flex flex-col items-center justify-center gap-1 px-4 text-center text-muted-foreground">
                        <BarChart2 className="h-8 w-8 opacity-30" />
                        <p className="text-[11px] font-bold">No rule run trends in this window</p>
                        <p className="text-[10px] max-w-[260px]">
                          Trends come from Postgres DQ rule results for the last {ruleTrendsDays} day
                          {ruleTrendsDays === 1 ? "" : "s"}
                          {queryIds.length > 0 ? " (selected connections)" : ""}. Run DQ checks or widen the time
                          filter.
                        </p>
                      </div>
                    ) : (
                      <div className="h-[168px] w-full">
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart data={ruleTrendsSeries as any[]} margin={{ top: 5, right: 10, left: -25, bottom: 0 }}>
                            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(226, 232, 240, 0.4)" />
                            <XAxis
                              dataKey="date"
                              axisLine={false}
                              tickLine={false}
                              tick={{ fontSize: 9, fontWeight: 600, fill: "#64748b" }}
                              tickFormatter={(val) => {
                                if (typeof val === "string") {
                                  const parts = val.split("-");
                                  return `${parts[2]}/${parts[1]}`;
                                }
                                return val;
                              }}
                            />
                            <YAxis axisLine={false} tickLine={false} tick={{ fontSize: 9, fontWeight: 600, fill: "#64748b" }} />
                            <Tooltip
                              contentStyle={{
                                borderRadius: "8px",
                                border: "none",
                                boxShadow: "0 4px 6px -1px rgba(0,0,0,0.1)",
                                fontSize: "10px",
                              }}
                            />
                            <Line
                              type="monotone"
                              dataKey="passed"
                              stroke="#10b981"
                              strokeWidth={2}
                              dot={{ r: 3, fill: "#10b981", strokeWidth: 0 }}
                              name="Passed"
                            />
                            <Line
                              type="monotone"
                              dataKey="failed"
                              stroke="#ef4444"
                              strokeWidth={2}
                              dot={{ r: 3, fill: "#ef4444", strokeWidth: 0 }}
                              name="Failed"
                            />
                            <Legend
                              verticalAlign="top"
                              height={24}
                              iconType="circle"
                              wrapperStyle={{ fontSize: "10px", fontWeight: 600 }}
                            />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    )}
                  </CardContent>
                </Card>

                <Card className="shadow-none border border-border/60 rounded-xl bg-white dark:bg-card flex flex-col min-h-[200px] max-h-[280px] xl:max-h-none xl:flex-1 xl:min-h-0 overflow-hidden">
                  <CardHeader className="shrink-0 bg-muted/10 px-4 py-2 border-b border-border/60 flex flex-row items-center justify-between">
                    <CardTitle className="text-[11px] font-bold uppercase tracking-widest text-foreground flex items-center gap-2">
                      <TrendingDown className="h-3.5 w-3.5 text-red-500 shrink-0" />
                      High Risk Assets
                      {!isPriorityLoading && (
                        <Badge variant="secondary" className="text-[9px] font-bold h-5 px-1.5">
                          {dashboardHighRiskAssets.length}
                        </Badge>
                      )}
                    </CardTitle>
                    <Button variant="ghost" size="sm" className="h-6 text-[9px] font-bold text-sky-600 uppercase">
                      View All
                    </Button>
                  </CardHeader>
                  <CardContent className="p-0 flex-1 min-h-0 overflow-hidden">
                    <ScrollArea className="h-full w-full">
                      <div className="divide-y divide-border/30">
                        {isPriorityLoading ? (
                          [1, 2, 3].map((i) => (
                            <div key={i} className="p-3">
                              <Skeleton className="h-10 w-full" />
                            </div>
                          ))
                        ) : dashboardHighRiskAssets.length === 0 ? (
                          <div className="text-[11px] text-center text-muted-foreground py-8 italic">
                            No high risk assets detected.
                          </div>
                        ) : (
                          dashboardHighRiskAssets.map((t: any) => (
                            <div
                              key={t.table_name + t.datasource}
                              className="flex items-center justify-between p-3 hover:bg-slate-50 transition-colors cursor-pointer group"
                              onClick={() => handleNavigateToTable(t.datasource, t.table_name)}
                            >
                              <div className="flex flex-col min-w-0 flex-1 pr-2">
                                <div className="font-bold text-[12px] text-foreground truncate group-hover:text-indigo-600">
                                  {(t.table_name || "").split(".").pop()}
                                </div>
                                <div className="flex items-center gap-1.5 mt-0.5 min-w-0">
                                  <span className="text-[9px] font-bold text-muted-foreground uppercase opacity-70 tracking-tight shrink-0">
                                    {t.datasource}
                                  </span>
                                  <span className="h-1 w-1 rounded-full bg-slate-300 shrink-0" />
                                  <span className="text-[9px] font-medium text-slate-400 truncate">
                                    {t.application || "Unmapped"}
                                  </span>
                                </div>
                              </div>
                              <div className="flex items-center gap-3 shrink-0">
                                <div className="flex flex-col items-end">
                                  <div className="flex items-center gap-1.5">
                                    {t.risk_delta !== 0 && (
                                      <span
                                        className={cn(
                                          "text-[9px] font-bold",
                                          t.risk_delta > 0 ? "text-red-500" : "text-emerald-500",
                                        )}
                                      >
                                        {t.risk_delta > 0 ? "↑" : "↓"}
                                        {Math.abs(t.risk_delta).toFixed(0)}
                                      </span>
                                    )}
                                    <div
                                      className={cn(
                                        "text-[13px] font-black tabular-nums",
                                        t.risk_score >= 70
                                          ? "text-red-600"
                                          : t.risk_score >= 40
                                            ? "text-orange-500"
                                            : "text-emerald-500",
                                      )}
                                    >
                                      {t.risk_score.toFixed(1)}
                                    </div>
                                  </div>
                                  <div className="text-[8px] font-bold uppercase text-muted-foreground tracking-tighter">
                                    Risk Score
                                  </div>
                                </div>
                                <Popover>
                                  <PopoverTrigger asChild>
                                    <div
                                      className={cn(
                                        "w-1.5 h-8 rounded-full cursor-help shrink-0",
                                        t.risk_score >= 70
                                          ? "bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.4)]"
                                          : t.risk_score >= 40
                                            ? "bg-orange-500"
                                            : "bg-emerald-500",
                                      )}
                                    />
                                  </PopoverTrigger>
                                  <PopoverContent className="w-48 p-2" align="end">
                                    <div className="space-y-1.5">
                                      <h4 className="text-[10px] font-black uppercase tracking-widest text-slate-500 border-b pb-1 mb-1">
                                        Risk Breakdown
                                      </h4>
                                      {Object.entries(t.risk_breakdown || {}).map(([key, val]: [string, any]) => (
                                        <div key={key} className="flex justify-between items-center">
                                          <span className="text-[10px] text-muted-foreground capitalize">
                                            {key.replace("_", " ")}
                                          </span>
                                          <span className="text-[10px] font-bold tabular-nums">
                                            {Number(val).toFixed(0)}%
                                          </span>
                                        </div>
                                      ))}
                                    </div>
                                  </PopoverContent>
                                </Popover>
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </ScrollArea>
                  </CardContent>
                </Card>

                <Card className="shadow-none border border-border/60 rounded-xl bg-white dark:bg-card flex flex-col min-h-[200px] max-h-[280px] xl:max-h-none xl:flex-1 xl:min-h-0 overflow-hidden">
                  <CardHeader className="shrink-0 bg-muted/10 px-4 py-2 border-b border-border/60">
                    <CardTitle className="text-[11px] font-bold uppercase tracking-widest text-foreground flex items-center gap-2">
                      <Layers className="h-3.5 w-3.5 text-violet-500 shrink-0" />
                      High Risk Applications
                      {!isAppsLoading && (
                        <Badge variant="secondary" className="text-[9px] font-bold h-5 px-1.5">
                          {(topAppsData?.apps || []).length}
                        </Badge>
                      )}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="p-0 flex-1 min-h-0 overflow-hidden">
                    <ScrollArea className="h-full w-full">
                      <div className="divide-y divide-border/30">
                        {isAppsLoading ? (
                          [1, 2].map((i) => (
                            <div key={i} className="p-3">
                              <Skeleton className="h-10 w-full" />
                            </div>
                          ))
                        ) : (topAppsData?.apps || []).length === 0 ? (
                          <div className="text-[11px] text-center text-muted-foreground py-8 italic">
                            No applications monitored for this connection.
                          </div>
                        ) : (
                          topAppsData?.apps.map((app: any) => (
                            <div
                              key={app.app_id}
                              className="flex items-center justify-between p-3 hover:bg-slate-50 transition-colors cursor-pointer group"
                              onClick={() => navigate(`/applications/${app.app_id}`)}
                            >
                              <div className="flex flex-col min-w-0 flex-1 pr-2">
                                <div className="font-bold text-[12px] text-foreground truncate group-hover:text-violet-600">
                                  {app.name}
                                </div>
                                <span className="text-[9px] font-bold text-muted-foreground uppercase opacity-70 tracking-tight mt-0.5">
                                  {app.incident_count} Incidents
                                </span>
                              </div>
                              <div className="flex items-center gap-3 shrink-0">
                                <div className="flex flex-col items-end">
                                  <div
                                    className={cn(
                                      "text-[13px] font-black tabular-nums",
                                      app.health_score <= 70
                                        ? "text-red-600"
                                        : app.health_score <= 90
                                          ? "text-orange-500"
                                          : "text-emerald-500",
                                    )}
                                  >
                                    {app.health_score}%
                                  </div>
                                  <div className="text-[8px] font-bold uppercase text-muted-foreground tracking-tighter">
                                    Health
                                  </div>
                                </div>
                                <div
                                  className={cn(
                                    "w-1.5 h-8 rounded-full shrink-0",
                                    app.health_score <= 70
                                      ? "bg-red-500"
                                      : app.health_score <= 90
                                        ? "bg-orange-500"
                                        : "bg-emerald-500",
                                  )}
                                />
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </ScrollArea>
                  </CardContent>
                </Card>
              </div>
            </div>
          </div>
      )}
    </div>
  </div>

      {/* REPLACED DIALOG WITH RICH DRILLDOWN */}
      <ObservationDrilldown 
        failure={selectedFailure} 
        open={!!selectedFailure} 
        onOpenChange={(open) => !open && setSelectedFailure(null)}
        onNavigateToTable={handleNavigateToTable}
      />
    </div>
  );
}
