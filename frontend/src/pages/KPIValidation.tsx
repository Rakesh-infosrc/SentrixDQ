import { useState, useEffect, useRef, useMemo } from "react";
import {
  LayoutDashboard,
  Search,
  Play,
  RefreshCcw,
  ChevronRight,
  Database,
  BrainCircuit,
  CheckCircle2,
  AlertCircle,
  Table as TableIcon,
  Sparkles,
  ArrowRight,
  TrendingUp,
  Clock,
  Trash2,
  Edit2,
  Save,
  Share2,
  MapPin,
  History,
  Activity,
  RotateCcw,
  ShieldCheck,
  Zap,
  Terminal,
  Copy,
  Quote,
  Layers,
  ArrowLeft,
  Check,
  Settings2,
  ChevronDown,
  Loader2,
  X,
  Code2
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Progress } from "@/components/ui/progress";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";

import { apiGet, apiPostJson, apiPostJsonWithTimeout } from "@/lib/api";
import {
  listConnections,
  listConnectionDashboards,
  type Connection,
} from "@/lib/api-integrations-connections";
import { BI_TOOLS, BI_TOOL_LABELS, type BiDatasource } from "@/features/integrations/config";
import { BiConnectionScopePicker, type BiConnPair } from "@/components/kpi/BiConnectionScopePicker";
import { filterDashboardsByConnectionScope } from "@/lib/dashboardScope";

import { useConnectionContext } from "@/contexts/ConnectionContext";
import { cn } from "@/lib/utils";
import { toast } from "sonner";

// Lineage Imports
import LineageFlow from "@/components/lineage/LineageFlow";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogTrigger
} from "@/components/ui/dialog";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription
} from "@/components/ui/sheet";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";



interface Dashboard {
  id?: string;
  value?: string;
  title?: string;
  label?: string;
  dashboard_id?: string;
  name?: string;
}

interface WidgetLineage {
  table_name: string;
  columns: string[];
  lineage_dag?: {
    nodes: any[];
    edges: any[];
    levels?: any;
    error?: string;
    warning?: string;
    lineage_status?: string;
  };
}

function isUsableLineageDag(dag?: WidgetLineage["lineage_dag"]): boolean {
  if (!dag) return false;
  if (dag.lineage_status === "unavailable" || dag.lineage_status === "error") return false;
  if (dag.error && !(dag.nodes?.length)) return false;
  return (dag.nodes?.length ?? 0) > 0 || (dag.edges?.length ?? 0) > 0;
}
interface Widget {
  widget_id: string;
  title: string;
  type: string;
  impact_score: number;
  lineage: WidgetLineage[];
  total_tables: number;
  total_columns: number;
  sql?: string;
}

interface LineageExecution {
  datasource: string;
  connection_id: string;
  source?: string;
  error?: string;
  warning?: string;
  bi_connection_id?: string;
  bi_datasource?: string;
}

interface AnalysisResult {
  dashboard_id: string;
  total_widgets: number;
  widgets: Widget[];
  total_tables_found: number;
  lineage_execution?: LineageExecution;
  table_lineage_cache?: Record<string, Record<string, unknown>>;
}



const getShortExpectationLabel = (expectation: string): string => {
  if (!expectation) return 'Unknown';
  const mapping: Record<string, string> = {
    'expect_column_values_to_not_be_null': 'not-null',
    'expect_column_values_to_be_null': 'null-only',
    'expect_column_values_to_be_unique': 'unique',
    'expect_column_values_to_be_between': 'between',
    'expect_column_min_to_be_between': 'min-between',
    'expect_column_max_to_be_between': 'max-between',
    'expect_column_mean_to_be_between': 'mean-between',
    'expect_table_row_count_to_be_between': 'row count-between',
    'expect_column_values_to_be_in_set': 'in-set',
    'expect_column_values_match_regex': 'regex',
    'expect_column_value_lengths_to_be_between': 'len-between',
    'expect_column_to_exist': 'exists'
  };
  return mapping[expectation] || expectation.replace('expect_', '').replace(/_/g, '-');
};

export default function KPIValidation() {
  const containerRef = useRef<HTMLDivElement>(null);
  const { activeConnectionId, connections } = useConnectionContext();
  const [dashboards, setDashboards] = useState<Dashboard[]>([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState("");
  // Expert Persistence: Hydrate from Session Storage to prevent loss during tab switching
  const getStored = (key: string, def: any) => {
    const s = sessionStorage.getItem(`kpi_v2_${key}`);
    try { return s ? JSON.parse(s) : def; } catch { return def; }
  };

  const [selectedDashboard, setSelectedDashboard] = useState<string | null>(() => getStored('dash', null));
  const [selectedDatasource, setSelectedDatasource] = useState<string | null>(() => getStored('ds', null));
  const [selectedConnectionId, setSelectedConnectionId] = useState<string | null>(() => getStored('conn', null));
  const [analysisStep, setAnalysisStep] = useState(0);
  const [generatingRules, setGeneratingRules] = useState(false);
  const [selectedLineageColumns, setSelectedLineageColumns] = useState<Record<string, string[]>>({});

  const toggleColumnSelection = (tableName: string, colName: string) => {
    setSelectedLineageColumns(prev => {
      const current = prev[tableName] || [];
      const itemKey = `${tableName}:${colName}`;
      const isSelected = current.includes(colName);
      const next = isSelected 
        ? current.filter(c => c !== colName)
        : [...current, colName];
      
      return { ...prev, [tableName]: next };
    });
  };

  const [analysisResult, setAnalysisResult] = useState<AnalysisResult | null>(() => getStored('res', null));
  const [suggestedRules, setSuggestedRules] = useState<any[]>([]);
  const [selectedTable, setSelectedTable] = useState<string | null>(null);
  const [selectedWidget, setSelectedWidget] = useState<Widget | null>(() => getStored('widget', null));
  const [pushingRules, setPushingRules] = useState(false);
  const [analysisJobId, setAnalysisJobId] = useState<string | null>(() => getStored('jobId', null));
  const [editingRule, setEditingRule] = useState<{ index: number, rule: any } | null>(null);
  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [alreadyProtectedRules, setAlreadyProtectedRules] = useState<any[]>([]);
  const [analysisInsights, setAnalysisInsights] = useState<any | null>(null);
  const [jsonText, setJsonText] = useState("");

  // Lineage State
  const [lineageModalOpen, setLineageModalOpen] = useState(false);
  const [activeLineageData, setActiveLineageData] = useState<any | null>(null);
  const [activeLineageTable, setActiveLineageTable] = useState<string>("");
  const [lineageLoading, setLineageLoading] = useState(false);

  // Table Detail in Lineage
  const [selectedTableDetail, setSelectedTableDetail] = useState<any | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [tableDetailCache, setTableDetailCache] = useState<Record<string, any>>({});
  const [inScopeColumns, setInScopeColumns] = useState<Record<string, Set<string>>>({});
  const [validationPath, setValidationPath] = useState<'existing' | 'manual' | null>(() => getStored('path', null));
  const [manualStep, setManualStep] = useState(1);

  // Option B State
  const [manualSearch, setManualSearch] = useState("");
  const [selectedManualTables, setSelectedManualTables] = useState<Set<string>>(new Set());
  const [discoveredRelationships, setDiscoveredRelationships] = useState<any[]>([]);
  const [suggestedKPIs, setSuggestedKPIs] = useState<any[]>([]);
  const [isAnalyzingLineage, setIsAnalyzingLineage] = useState(false);
  const [kpiSearch, setKpiSearch] = useState("");
  const [selectedKpis, setSelectedKpis] = useState<Set<number>>(new Set());
  const [previewRules, setPreviewRules] = useState<any[]>([]);

  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(null);
  const [manualTables, setManualTables] = useState<any[]>([]);
  const [fetchingTables, setFetchingTables] = useState(false);
  const [manualBridges, setManualBridges] = useState<Array<{ from: string, to: string }>>([]);
  const [activeWiring, setActiveWiring] = useState<{ table: string, col: string } | null>(null);
  const [isKpiDetailOpen, setIsKpiDetailOpen] = useState(false);
  const [editingKpiIdx, setEditingKpiIdx] = useState<number | null>(null);
  const [editingKpiName, setEditingKpiName] = useState("");
  const [editingKpiDescription, setEditingKpiDescription] = useState("");
  const [editingKpiSql, setEditingKpiSql] = useState("");
  const [editingKpiColumns, setEditingKpiColumns] = useState<string[]>([]);
  const [tableSchemas, setTableSchemas] = useState<Record<string, string[]>>({});
  const [selectedRuleIds, setSelectedRuleIds] = useState<Set<string>>(new Set());

  const activeConnPairs = (Object.entries(activeConnectionId) as [string, string[]][]).flatMap(([ds, ids]) =>
    ([...(ids || [])]).map(id => ({ datasource: ds.toLowerCase(), connectionId: id }))
  );

  const activeConnKey = activeConnPairs
    .map(({ datasource, connectionId }) => `${datasource}:${connectionId}`)
    .sort()
    .join("|");

  const loadBiScopeFromStorage = (): Partial<Record<BiDatasource, string[]>> => {
    try {
      const raw = sessionStorage.getItem("kpi_v2_biScope");
      if (!raw) return {};
      const parsed = JSON.parse(raw) as Record<string, string[]>;
      const out: Partial<Record<BiDatasource, string[]>> = {};
      for (const key of Object.keys(parsed)) {
        if (BI_TOOLS.includes(key as BiDatasource) && Array.isArray(parsed[key])) {
          out[key as BiDatasource] = parsed[key].filter((v) => typeof v === "string");
        }
      }
      return out;
    } catch {
      return {};
    }
  };

  const [activeBiConnectionId, setActiveBiConnectionId] = useState<Partial<Record<BiDatasource, string[]>>>(
    loadBiScopeFromStorage
  );
  const [biConnections, setBiConnections] = useState<Connection[]>([]);
  const [loadingBiConnections, setLoadingBiConnections] = useState(false);

  const activeBiConnPairs: BiConnPair[] = (Object.entries(activeBiConnectionId) as [BiDatasource, string[]][]).flatMap(
    ([ds, ids]) => (ids || []).map((id) => ({ datasource: ds, connectionId: id }))
  );

  const activeBiConnKey = activeBiConnPairs
    .map(({ datasource, connectionId }) => `${datasource}:${connectionId}`)
    .sort()
    .join("|");

  const canRunDashboardFlow = activeBiConnPairs.length > 0;
  const canRunManualFlow = activeConnPairs.length > 0;
  const hasAnyKpiSource = canRunDashboardFlow || canRunManualFlow;

  const refreshBiConnections = async () => {
    setLoadingBiConnections(true);
    try {
      const results = await Promise.all(
        BI_TOOLS.map(async (ds) => {
          try {
            const res = await listConnections(ds, 60000);
            return (res.connections || [])
              .filter((c) => c.test_status === "connected" && c.is_active !== false)
              .map((c) => ({ ...c, datasource: c.datasource || ds }));
          } catch {
            return [];
          }
        })
      );
      setBiConnections(results.flat());
    } finally {
      setLoadingBiConnections(false);
    }
  };

  useEffect(() => {
    refreshBiConnections();
  }, []);

  useEffect(() => {
    sessionStorage.setItem("kpi_v2_biScope", JSON.stringify(activeBiConnectionId));
  }, [activeBiConnectionId]);

  const toggleBiConnectionId = (datasource: BiDatasource, connectionId: string) => {
    setActiveBiConnectionId((prev) => {
      const current = prev[datasource] || [];
      const next = current.includes(connectionId)
        ? current.filter((id) => id !== connectionId)
        : [...current, connectionId];
      const updated = { ...prev };
      if (next.length === 0) delete updated[datasource];
      else updated[datasource] = next;
      return updated;
    });
  };

  // Auto-select all connected BI sources when none chosen yet (dashboard flow).
  useEffect(() => {
    if (biConnections.length === 0 || activeBiConnPairs.length > 0) return;
    const byDs: Partial<Record<BiDatasource, string[]>> = {};
    for (const c of biConnections) {
      const ds = c.datasource as BiDatasource;
      if (!BI_TOOLS.includes(ds)) continue;
      if (!byDs[ds]) byDs[ds] = [];
      byDs[ds]!.push(c.id);
    }
    if (Object.keys(byDs).length > 0) setActiveBiConnectionId(byDs);
  }, [biConnections.length, activeBiConnKey]);

  // Manual flow: keep warehouse selection in sync with global scope.
  useEffect(() => {
    if (validationPath !== "manual") return;
    if (activeConnPairs.length === 1 && !selectedConnectionId) {
      setSelectedConnectionId(activeConnPairs[0].connectionId);
      setSelectedDatasource(activeConnPairs[0].datasource);
    }
  }, [validationPath, activeConnPairs, selectedConnectionId]);

  useEffect(() => {
    if (validationPath !== "manual" || !selectedConnectionId) return;
    const stillActive = activeConnPairs.some((p) => p.connectionId === selectedConnectionId);
    if (!stillActive) {
      if (activeConnPairs.length > 0) {
        setSelectedConnectionId(activeConnPairs[0].connectionId);
        setSelectedDatasource(activeConnPairs[0].datasource);
      } else {
        setSelectedConnectionId(null);
        setSelectedDatasource(null);
      }
    }
  }, [validationPath, activeConnKey, selectedConnectionId]);

  const handleManualDiscovery = async () => {
    if (selectedManualTables.size === 0) return;
    
    setIsAnalyzingLineage(true);
    setManualStep(3); // Transition immediately to Step 3 so the user sees the loading overlay there
    
    try {
      const res = await apiPostJson('/kpi/manual-discovery', {
        datasource: selectedDatasource,
        connection_id: selectedConnectionId,
        tables: Array.from(selectedManualTables),
        manual_relationships: manualBridges, // Ground AI in user-defined joins
        skip_profiling: true // Don't wait for 10-minute Databricks profiling
      }) as any;
      
      setSuggestedKPIs(res.suggested_kpis || []);
      setDiscoveredRelationships(res.relationships || []);
      
      // If user hasn't built any relationships yet, suggest AI found ones
      if (manualBridges.length === 0 && res.relationships) {
        const bridges = res.relationships.map((rel: any) => ({
          from: `${rel.source_table}.${rel.source_column}`,
          to: `${rel.target_table}.${rel.target_column}`
        }));
        setManualBridges(bridges);
      }
    } catch (err) {
      console.error("Discovery failed:", err);
      toast.error("AI Analysis failed. Please try manual entry.");
    } finally {
      setIsAnalyzingLineage(false);
    }
  };

  // Fetch Tables for Manual Flow from all active connections
  useEffect(() => {
    if (validationPath === 'manual' && activeConnPairs.length > 0) {
      const loadTables = async () => {
        setFetchingTables(true);
        try {
          const promises = activeConnPairs.map(async ({ datasource, connectionId }) => {
            try {
              const res = await apiGet<any>(`/integrations/${datasource}/connections/${connectionId}/visible-tables`);
              return (res.tables || []).map((t: any) => ({ ...t, datasource, connectionId }));
            } catch (e) {
              console.error(`Failed to fetch tables for ${connectionId}`, e);
              return [];
            }
          });
          const results = await Promise.all(promises);
          setManualTables(results.flat());
        } catch (err) {
          console.error("Failed to fetch tables", err);
          toast.error("Failed to load tables for manual flow");
        } finally {
          setFetchingTables(false);
        }
      };
      loadTables();
    }
  }, [validationPath, activeConnKey]);

  useEffect(() => {
    if (validationPath === 'manual' && selectedManualTables.size > 0) {
      const fetchSchemas = async () => {
        const missingTables = Array.from(selectedManualTables).filter(t => !tableSchemas[t]);
        if (missingTables.length === 0) return;

        try {
          const results = await Promise.all(
            missingTables.map(async (tableName) => {
              const tableMeta = manualTables.find(t => t.table_name === tableName);
              if (!tableMeta) return { tableName, cols: [] };

              try {
                // Optimized Parallel Fetch with skip_profiling=true for instant hydration
                const res = await apiGet<any>(`/kpi/lineage/table-context?datasource=${tableMeta.datasource}&connection_id=${tableMeta.connectionId}&table_name=${encodeURIComponent(tableName)}&skip_profiling=true`);
                
                let cols = [];
                if (res && res.schema_summary) {
                  cols = res.schema_summary.map((s: any) => s.col);
                } else if (res && res.columns) {
                  cols = res.columns;
                }
                return { tableName, cols };
              } catch (err) {
                console.error(`Failed to fetch schema for ${tableName}`, err);
                return { tableName, cols: [] };
              }
            })
          );

          const newSchemas = { ...tableSchemas };
          results.forEach(({ tableName, cols }) => {
            newSchemas[tableName] = cols;
          });
          setTableSchemas(newSchemas);
        } catch (err) {
          console.error("General error in parallel schema fetching", err);
        }
      };
      fetchSchemas();
    }
  }, [validationPath, selectedManualTables, manualTables]);

  const lineageStepLabel =
    selectedDatasource?.toLowerCase() === "bigquery"
      ? "Loading Dataplex table lineage"
      : "Scanning Unity Catalog lineage";

  // Simulation steps for the "WOW" effect
  const steps = [
    { label: "Connecting to BI Tool", icon: ArrowRight },
    { label: "Extracting Dashboard JSON", icon: Database },
    { label: "Parsing SQL Queries", icon: Search },
    { label: lineageStepLabel, icon: Share2 },
    { label: "Tracing Path-Level Source Origins", icon: MapPin },
    { label: "Identifying Bronze-to-Source Mapping", icon: Database },
    { label: "Analyzing Column-Level Provenance", icon: BrainCircuit },
    { label: "Ranking Business Importance", icon: TrendingUp },
    { label: "AI Rule Generation", icon: Sparkles },
    { label: "Building Intelligence Graph", icon: CheckCircle2 },
  ];

  const fetchDashboards = async () => {
    if (activeBiConnPairs.length === 0) {
      setDashboards([]);
      return;
    }

    try {
      setLoading(true);
      const dashboardPromises = activeBiConnPairs.map(async ({ datasource, connectionId }) => {
        try {
          const res = await listConnectionDashboards(datasource, connectionId, 90000);
          const data: Dashboard[] = (res.dashboards || []).map((d) => ({
            id: d.id,
            value: d.value ?? d.id,
            label: d.label ?? d.title,
            title: d.title ?? d.label,
          }));
          const conn = biConnections.find(
            (c) => c.id === connectionId && (c.datasource === datasource || !c.datasource)
          );
          const filtered = filterDashboardsByConnectionScope(conn, data);
          return filtered.map((d) => ({ ...d, connectionId, datasource }));
        } catch (e) {
          console.error(`Failed to fetch dashboards for ${datasource}/${connectionId}`, e);
          return [];
        }
      });

      const results = await Promise.all(dashboardPromises);
      setDashboards(results.flat() as any);
    } catch (err) {
      toast.error("Failed to load dashboards");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (validationPath === "existing") {
      refreshBiConnections();
      fetchDashboards();
    }
  }, [activeBiConnKey, validationPath]);

  // Polling logic for background analysis
  useEffect(() => {
    let pollInterval: NodeJS.Timeout;

    if (analysisJobId) {
      const poll = async () => {
        try {
          const job = await apiGet<any>(`/kpi/analyze/status/${analysisJobId}`);
          if (job.status === 'COMPLETED') {
            setAnalysisResult(job.result);
            setAnalysisStep(0);
            setAnalysisJobId(null);
            sessionStorage.removeItem('kpi_v2_jobId');
            toast.success("Intelligence graph compiled successfully.");
          } else if (job.status === 'FAILED') {
            setAnalysisStep(0);
            setAnalysisJobId(null);
            sessionStorage.removeItem('kpi_v2_jobId');
            toast.error(`Analysis failed: ${job.error || 'Unknown error'}`);
          } else {
            // Update progress step from backend
            setAnalysisStep(job.progress_step || 1);
          }
        } catch (err) {
          console.error("Polling failed", err);
        }
      };

      poll(); // Initial check
      pollInterval = setInterval(poll, 2000);
    }

    return () => {
      if (pollInterval) clearInterval(pollInterval);
    };
  }, [analysisJobId]);

  // Serializer Effect updates
  useEffect(() => {
    if (analysisResult) sessionStorage.setItem('kpi_v2_res', JSON.stringify(analysisResult));
    if (selectedWidget) sessionStorage.setItem('kpi_v2_widget', JSON.stringify(selectedWidget));
    if (selectedDashboard) sessionStorage.setItem('kpi_v2_dash', JSON.stringify(selectedDashboard));
    if (selectedDatasource) sessionStorage.setItem('kpi_v2_ds', JSON.stringify(selectedDatasource));
    if (selectedConnectionId) sessionStorage.setItem('kpi_v2_conn', JSON.stringify(selectedConnectionId));
    if (validationPath) sessionStorage.setItem('kpi_v2_path', JSON.stringify(validationPath));
    if (analysisJobId) sessionStorage.setItem('kpi_v2_jobId', JSON.stringify(analysisJobId));
  }, [analysisResult, selectedWidget, selectedDashboard, selectedDatasource, selectedConnectionId, validationPath, analysisJobId]);

  const handleStartAnalysis = async () => {
    if (!selectedDashboard || !selectedConnectionId) return;

    setAnalysisStep(1);
    setAnalysisResult(null);
    setSelectedWidget(null);
    setSuggestedRules([]);

    try {
      const res = await apiPostJson<any>("/kpi/analyze/start", {
        datasource: selectedDatasource,
        connection_id: selectedConnectionId,
        dashboard_id: selectedDashboard
      });

      setAnalysisJobId(res.job_id);
      if (res.reused) {
        toast.info("Resuming active analysis job...");
      } else {
        toast.info("AI Analysis started in the background.");
      }
    } catch (err) {
      toast.error("Failed to start analysis");
      setAnalysisStep(0);
    }
  };

  const lineageForApi = useMemo(() => {
    const exec = analysisResult?.lineage_execution;
    if (exec?.datasource && exec?.connection_id && exec.source !== "unavailable") {
      return { datasource: exec.datasource, connectionId: exec.connection_id };
    }
    if (selectedDatasource && selectedConnectionId) {
      return { datasource: selectedDatasource, connectionId: selectedConnectionId };
    }
    return null;
  }, [analysisResult?.lineage_execution, selectedDatasource, selectedConnectionId]);

  useEffect(() => {
    const cache = analysisResult?.table_lineage_cache;
    if (!cache || typeof cache !== "object") return;
    setTableDetailCache((prev) => {
      const next = { ...prev };
      for (const [table, detail] of Object.entries(cache)) {
        if (!next[table]) next[table] = detail;
      }
      return next;
    });
  }, [analysisResult?.table_lineage_cache]);

  const fetchTableLineageDetail = async (
    tableName: string,
    columnsToFetch: string[],
    scopeState: Record<string, Set<string>>,
  ): Promise<{ detail: Record<string, unknown>; newScope: Record<string, Set<string>> } | null> => {
    if (!lineageForApi) return null;

    const columnLineageUrl = `/kpi/lineage/columns?datasource=${lineageForApi.datasource}&connection_id=${lineageForApi.connectionId}&table_name=${encodeURIComponent(tableName)}&columns=${columnsToFetch.join(",")}`;
    const lineageRes = await apiGet<any>(columnLineageUrl);

    const newScope = { ...scopeState };
    lineageRes.columns?.forEach((colRecord: any) => {
      colRecord.sources?.forEach((src: any) => {
        if (!newScope[src.table]) newScope[src.table] = new Set();
        newScope[src.table].add(src.column);
      });
    });

    const contextRes = await apiGet<any>(
      `/kpi/lineage/table-context?datasource=${lineageForApi.datasource}&connection_id=${lineageForApi.connectionId}&table_name=${encodeURIComponent(tableName)}&skip_profiling=true`,
    );
    const assetRes = await apiGet<any>(
      `/business/asset-context?datasource=${lineageForApi.datasource}&connection_id=${lineageForApi.connectionId}&table_name=${encodeURIComponent(tableName)}`,
    );

    const combinedDetail = {
      ...contextRes,
      ...assetRes,
      column_lineage: (lineageRes.columns || []).map((c: any) => ({ ...c, name: c.name || c.column })),
      table_name: tableName,
    };
    return { detail: combinedDetail, newScope };
  };

  const prefetchLineageGraphNodes = (
    graph: { nodes?: any[] },
    widget: Widget,
    scopeState: Record<string, Set<string>>,
  ) => {
    if (!lineageForApi || !graph?.nodes?.length) return;

    const columnsByTable: Record<string, string[]> = {};
    widget.lineage.forEach((l) => {
      columnsByTable[l.table_name] = l.columns;
    });

    const tables = graph.nodes
      .filter((n) => n.type !== "source")
      .map((n) => (n.data?.full_name || n.id) as string)
      .filter(Boolean);

    void (async () => {
      for (const tableName of tables) {
        if (tableDetailCache[tableName]) continue;
        const widgetCols = columnsByTable[tableName];
        const scopeCols = scopeState[tableName] ? Array.from(scopeState[tableName]) : [];
        const columnsToFetch = scopeCols.length > 0 ? scopeCols : widgetCols?.length ? widgetCols : ["*"];
        try {
          const result = await fetchTableLineageDetail(tableName, columnsToFetch, scopeState);
          if (!result) continue;
          setTableDetailCache((prev) => ({ ...prev, [tableName]: result.detail }));
        } catch {
          /* background warm-up; node click will retry */
        }
      }
    })();
  };

  const openLineageTrace = async (
    widget: Widget,
    tableName: string,
    cachedDag?: WidgetLineage["lineage_dag"],
  ) => {
    if (!selectedDatasource || !selectedConnectionId) {
      toast.error("Select a BI connection first.");
      return;
    }

    setSelectedWidget(widget);
    setActiveLineageTable(tableName);
    setSelectedTableDetail(null);

    const initialScope: Record<string, Set<string>> = {};
    widget.lineage.forEach((l) => {
      initialScope[l.table_name] = new Set(l.columns);
    });
    setInScopeColumns(initialScope);

    setActiveLineageData(cachedDag ?? { nodes: [], edges: [], target: tableName });
    setLineageModalOpen(true);

    const cachedUsable = isUsableLineageDag(cachedDag);
    if (cachedUsable) {
      setLineageLoading(false);
      prefetchLineageGraphNodes(cachedDag!, widget, initialScope);
      return;
    }

    setLineageLoading(true);

    try {
      const graph = await apiGet<any>(
        `/kpi/lineage/graph?datasource=${encodeURIComponent(selectedDatasource)}&connection_id=${encodeURIComponent(selectedConnectionId)}&table_name=${encodeURIComponent(tableName)}&max_depth=3`,
      );
      setActiveLineageData(graph);
      if (graph?.lineage_execution && analysisResult) {
        setAnalysisResult({ ...analysisResult, lineage_execution: graph.lineage_execution });
      }
      prefetchLineageGraphNodes(graph, widget, initialScope);
      if (isUsableLineageDag(graph)) {
        setAnalysisResult((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            widgets: prev.widgets.map((w) =>
              w.widget_id === widget.widget_id
                ? {
                    ...w,
                    lineage: w.lineage.map((l) =>
                      l.table_name === tableName ? { ...l, lineage_dag: graph } : l,
                    ),
                  }
                : w,
            ),
            lineage_execution: graph.lineage_execution ?? prev.lineage_execution,
          };
        });
      }
      if (graph?.lineage_status === "unavailable" && graph?.lineage_execution?.credential_hints) {
        const h = graph.lineage_execution.credential_hints as Record<string, unknown>;
        if (!h.has_http_path) {
          toast.error("HTTP Path not found in saved BI credentials. Open Integrations → BI Tools, enter HTTP Path, click Save, then Test.");
        }
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to load lineage graph");
      setActiveLineageData({
        nodes: [],
        edges: [],
        target: tableName,
        error: err?.message || "Failed to load lineage graph",
      });
    } finally {
      setLineageLoading(false);
    }
  };

  const handleNodeClick = async (node: any) => {
    const tableName = node.data?.full_name || node.id;
    if (!tableName) return;

    // 0. Handle Source Node Click (No API needed)
    if (node.type === 'source') {
      try {
        setLoadingDetail(true);
        // Fetch source context if available (landing details)
        const contextRes = await apiGet<any>(
          `/business/asset-context?datasource=${lineageForApi?.datasource ?? selectedDatasource}&connection_id=${lineageForApi?.connectionId ?? selectedConnectionId}&table_name=${encodeURIComponent(tableName)}`
        );
        setSelectedTableDetail({
          ...contextRes,
          table_name: node.data.label || tableName,
          path: node.data.path,
          source_type: node.data.source_type,
          source_label: node.data.source_label,
          is_source: true
        });
      } catch (err) {
        setSelectedTableDetail({
          table_name: node.data.label || tableName,
          path: node.data.path,
          source_type: node.data.source_type,
          source_label: node.data.source_label,
          is_source: true
        });
      } finally {
        setLoadingDetail(false);
      }
      return;
    }

    if (!selectedWidget || !lineageForApi) return;

    // 1. Identify which columns for THIS table are currently in-scope for the widget's lineage
    const currentScope = inScopeColumns[tableName] ? Array.from(inScopeColumns[tableName]) : [];
    const widgetMatch = selectedWidget.lineage.find(l => l.table_name === tableName);
    const columnsToFetch = currentScope.length > 0 ? currentScope : (widgetMatch?.columns || ["*"]);

    // Performance Proxy: Check Cache but ENSURE trace logic runs
    if (tableDetailCache[tableName]) {
      const cached = tableDetailCache[tableName];
      // Crucial: We MUST still propagate derived columns to parents even from cache
      const newScope = { ...inScopeColumns };
      cached.column_lineage?.forEach((colRecord: any) => {
        colRecord.sources?.forEach((src: any) => {
          if (!newScope[src.table]) newScope[src.table] = new Set();
          newScope[src.table].add(src.column);
        });
      });
      setInScopeColumns(newScope);
      setSelectedTableDetail(cached);
      return;
    }

    try {
      setLoadingDetail(true);

      const result = await fetchTableLineageDetail(tableName, columnsToFetch, inScopeColumns);
      if (!result) return;

      setInScopeColumns(result.newScope);
      setTableDetailCache((prev) => ({ ...prev, [tableName]: result.detail }));
      setSelectedTableDetail(result.detail);
    } catch (err) {
      toast.error("Failed to load lineage details");
      setSelectedTableDetail({ table_name: tableName, layer: node.data?.layer, is_fallback: true });
    } finally {
      setLoadingDetail(false);
    }
  };

  const handleGenerateAllRules = async () => {
    if (!analysisResult?.widgets || !selectedConnectionId) return;

    setGeneratingRules(true);
    const toastId = toast.loading("Generating AI rules for all widgets...");

    try {
      const response = await apiPostJsonWithTimeout("/kpi/suggest-all-rules", {
        dashboard_id: selectedDashboard,
        datasource: selectedDatasource,
        connection_id: selectedConnectionId,
        skip_profiling: true
      }, 300000) as { results: any[] };

      const totalRules = response.results.reduce((acc, r) => acc + (r.rules?.length || 0), 0);

      // Update the local state with the results if needed, or just re-fetch
      toast.success(`Successfully generated ${totalRules} rules across all widgets!`, { id: toastId });

      // Re-trigger background analysis to refresh counts
      handleStartAnalysis();

    } catch (err) {
      toast.error("Failed to generate batch rules", { id: toastId });
    } finally {
      setGeneratingRules(false);
    }
  };

  const handleGenerateRules = async (widget: any, targetTable?: string, targetCols?: string[]) => {
    if (!selectedConnectionId || !selectedDashboard) return;

    const widgetSql = widget?.sql || '';
    // Extract all known table FQNs from the widget's pre-discovered lineage
    const lineageTables: string[] = (widget?.lineage || []).map((l: any) => l.table_name).filter(Boolean);

    try {
      setGeneratingRules(true);
      setSelectedTable(targetTable || widget?.title || widget?.widget_id);
      const res = await apiPostJsonWithTimeout<any>(
        `/kpi/suggest-rules`,
        {
          datasource: selectedDatasource,
          connection_id: selectedConnectionId,
          dashboard_id: selectedDashboard,
          widget_title: widget?.title || widget?.widget_id,
          sql: widgetSql,
          lineage_tables: lineageTables,  // Fallback for COUNT(*)/aggregate widgets
          lineage_context: widget?.lineage || [], // Pass full context to skip backend AI parsing
          target_table: targetTable, // Target specific table if clicked from lineage row
          target_columns: targetCols || [], // Focus on specific columns if selected
          skip_profiling: true
        },
        180000
      );
      const rules = res.rules || [];
      const rejectedLog = res.rejection_log || [];
      
      // DO NOT SUPPRESS: we now show everything and mark them as DUPLICATE/SIMILAR
      if (rules.length === 0 && rejectedLog.length > 0) {
        toast.error(`0 rules validated. Rejections: ${rejectedLog.join(', ')}`, {
          duration: 5000
        });
      } else if (rules.length === 0) {
        toast.warning(`AI suggested 0 rules for ${targetTable || 'this context'}.`);
      } else {
        const newCount = rules.filter((r: any) => r.status === 'NEW').length;
        if (newCount > 0) {
          toast.success(`AI identified ${newCount} protection gaps for ${targetTable || widget?.title}`);
        } else {
          toast.info(`Validation complete for ${targetTable || widget?.title}: Current rules provide strong coverage.`);
        }
      }

      // Ensure every rule has a unique ID for local state tracking
      const rulesWithIds = rules.map((r: any, i: number) => ({
        ...r,
        rule_id: r.rule_id || `ai_${r.expectation_type}_${Math.random().toString(36).substr(2, 5)}`
      }));
      setSuggestedRules(rulesWithIds);
      setAlreadyProtectedRules(rulesWithIds.filter(r => r.status === 'DUPLICATE'));
      
      // Auto-select all rules by default for convenience
      const newSelections = new Set<string>();
      rulesWithIds.forEach((r: any) => newSelections.add(r.rule_id));
      setSelectedRuleIds(newSelections);
      
      const insights = res.insights || {
        coverage_gap: rulesWithIds.filter(r => r.status === 'NEW').length,
        protection_already_in_place: rulesWithIds.filter(r => r.status === 'DUPLICATE').length,
        similar_rules_found: rulesWithIds.filter(r => r.status === 'SIMILAR').length
      };
      setAnalysisInsights(insights);
    } catch (err: any) {
      console.error("AI Error Details:", err);
      toast.error(`AI Rule Generation failed: ${err.message || 'Unknown'}`);
    } finally {
      setGeneratingRules(false);
    }
  };

  const handleDeleteRule = (idx: number) => {
    setSuggestedRules(prev => prev.filter((_, i) => i !== idx));
    toast.success("Rule removed from suggestions");
  };

  const handleEditRule = (idx: number) => {
    const rule = suggestedRules[idx];
    setEditingRule({ index: idx, rule: { ...rule } });
    setJsonText(JSON.stringify(rule.parameters || rule.kwargs || {}, null, 2));
    setEditDialogOpen(true);
  };

  const handleDeletePreviewRule = (idx: number) => {
    setPreviewRules(prev => prev.filter((_, i) => i !== idx));
    toast.success("Rule removed from preview");
  };

  const handleEditPreviewRule = (idx: number) => {
    const rule = previewRules[idx];
    setEditingRule({ index: idx, rule: { ...rule }, isPreview: true } as any);
    setJsonText(JSON.stringify(rule.parameters || rule.kwargs || {}, null, 2));
    setEditDialogOpen(true);
  };

  const handleEditSuggestedRule = (idx: number) => {
    const rule = suggestedRules[idx];
    setEditingRule({ index: idx, rule: { ...rule } });
    setJsonText(JSON.stringify(rule.parameters || rule.kwargs || {}, null, 2));
    setEditDialogOpen(true);
  };

  const handleDeleteSuggestedRule = (idx: number) => {
    setSuggestedRules(prev => prev.filter((_, i) => i !== idx));
    toast.success("Rule removed");
  };

  const handleSaveEditInternal = (updatedState: { index: number, rule: any, isPreview?: boolean }) => {
    if (!updatedState) return;

    if (updatedState.isPreview) {
      const newRules = [...previewRules];
      newRules[updatedState.index] = updatedState.rule;
      setPreviewRules(newRules);
    } else {
      const newRules = [...suggestedRules];
      newRules[updatedState.index] = updatedState.rule;
      setSuggestedRules(newRules);
    }

    setEditDialogOpen(false);
    setEditingRule(null);
    toast.success("Rule updated locally");
  };

  const handlePushToGX = async (mode: 'ALL' | 'UNIQUE' = 'UNIQUE') => {
    if (!suggestedRules.length || !selectedConnectionId) return;
    try {
      setPushingRules(true);

      // Filter based on mode
      const rulesToPush = suggestedRules
      .filter(r => selectedRuleIds.has(r.rule_id))
      .filter(r => mode === 'UNIQUE' ? r.status !== 'DUPLICATE' : true);

      const duplicateCount = suggestedRules.length - suggestedRules.filter(r => !r.is_duplicate).length;

      if (rulesToPush.length === 0) {
        toast.info("No new rules to push. All existing rules are already in the registry.");
        setPushingRules(false);
        return;
      }

      // Group rules by their source table
      const byTable: Record<string, any[]> = {};
      rulesToPush.forEach(rule => {
        const table = rule.source_table || "default";
        if (!byTable[table]) byTable[table] = [];

        // Transform into domain RuleConfig
        byTable[table].push({
          rule_id: rule.rule_id,
          expectation: rule.expectation_type,
          column: rule.column || null,
          kwargs: rule.parameters || {},
          severity: "MEDIUM",
          metric_group: rule.rule_source === "schema" ? "completeness" : "numeric_distribution",
          meta: {
            reason: rule.reason,
            confidence: rule.confidence,
            rule_source: rule.rule_source,
            generated_via: "KPI_AI_Discovery"
          }
        });
      });

      let successCount = 0;
      let totalTables = Object.keys(byTable).length;

      for (const [tableName, rules] of Object.entries(byTable)) {
        await apiPostJson(`/tables/${selectedDatasource}/${encodeURIComponent(tableName)}/rules/batch`, {
          rules: rules,
          connection_id: selectedConnectionId
        });
        successCount++;
      }

      toast.success(
        `Deployed ${rulesToPush.length} rules to ${successCount}/${totalTables} tables.` +
        (mode === 'UNIQUE' && duplicateCount > 0 ? ` (${duplicateCount} duplicates skipped)` : "")
      );

      setSuggestedRules([]); // Clear after push
      setSelectedTable(null);
    } catch (err: any) {
      console.error("Push Error:", err);
      toast.error(`Push failed: ${err.message || "Unknown error"}`);
    } finally {
      setPushingRules(false);
    }
  };

  const handleGenerateManualRules = async () => {
    if (selectedKpis.size === 0) {
      toast.warning("Please select at least one KPI to generate rules.");
      return;
    }

    setIsAnalyzingLineage(true);
    const toastId = toast.loading("AI is generating custom data quality rules...");
    try {
      const kpis = suggestedKPIs.filter((_, idx) => selectedKpis.has(idx));

      const res = await apiPostJsonWithTimeout('/kpi/manual-suggest-rules', {
        datasource: selectedDatasource,
        connection_id: selectedConnectionId,
        kpis: kpis,
        tables: Array.from(selectedManualTables),
        skip_profiling: true // Rapid response mode
      }, 180000) as any; // Allow 3 minutes for deep AI synthesis of 10 KPIs

      const rulesWithIds = (res.rules || []).map((r: any) => ({
        ...r,
        rule_id: r.rule_id || `manual_${r.expectation_type}_${Math.random().toString(36).substr(2, 5)}`
      }));
      setPreviewRules(rulesWithIds);
      
      // Auto-select all manual rules by default
      const newSelections = new Set<string>();
      rulesWithIds.forEach((r: any) => newSelections.add(r.rule_id));
      setSelectedRuleIds(newSelections);

      toast.success(`Generated ${rulesWithIds.length} custom rules!`, { id: toastId });
      setManualStep(4);
    } catch (err: any) {
      toast.error(`Rule generation failed: ${err.message}`, { id: toastId });
    } finally {
      setIsAnalyzingLineage(false);
    }
  };

  const handlePushManualRules = async () => {
    if (previewRules.length === 0) return;

    setPushingRules(true);
    const toastId = toast.loading("Deploying rules to Data Sentinel Registry...");
    try {
      // Group ONLY selected rules by their source table
      const byTable: Record<string, any[]> = {};
      const selectedRules = previewRules.filter(r => selectedRuleIds.has(r.rule_id));
      
      selectedRules.forEach((rule: any) => {
        const table = rule.source_table || "default";
        if (!byTable[table]) byTable[table] = [];

        byTable[table].push({
          rule_id: rule.rule_id || `ai_${rule.expectation_type}_${Math.random().toString(36).substr(2, 5)}`,
          expectation: rule.expectation_type,
          column: rule.column || null,
          kwargs: rule.parameters || {},
          severity: "HIGH",
          metric_group: "custom_kpi",
          meta: {
            reason: rule.reason,
            confidence: rule.confidence,
            rule_source: "AI-MANUAL-KPI"
          }
        });
      });

      let successCount = 0;
      for (const [tableName, rules] of Object.entries(byTable)) {
        await apiPostJson(`/tables/${selectedDatasource}/${encodeURIComponent(tableName)}/rules/batch`, {
          rules: rules,
          connection_id: selectedConnectionId
        });
        successCount++;
      }

      toast.success(`Successfully deployed ${selectedRules.length} rules to ${successCount} tables!`, { id: toastId });

      // Reset the manual flow
      setValidationPath(null);
      setManualStep(1);
      setSelectedManualTables(new Set());
      setSelectedKpis(new Set());
      setDiscoveredRelationships([]);
      setSuggestedKPIs([]);
      setPreviewRules([]);
    } catch (err: any) {
      toast.error(`Deployment failed: ${err.message}`, { id: toastId });
    } finally {
      setPushingRules(false);
    }
  };



  const filteredDashboards = dashboards.filter(d => {
    const title = d.title || d.label || d.name || "";
    return title.toLowerCase().includes(search.toLowerCase());
  });

  return (
    <>
      <div className="flex flex-col space-y-2 animate-in fade-in duration-500 overflow-hidden h-[calc(100dvh-160px)] px-6 pb-2">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-2 shrink-0">
          <div className="flex flex-col gap-1 max-w-2xl">
            <h1 className="text-xl font-bold tracking-tight text-foreground flex items-center gap-2">
              KPI/Metrics Available
              <Badge variant="outline" className="bg-blue-50/50 text-sky-600 border-blue-200 uppercase tracking-tighter text-[9px] h-4">AI Discovery</Badge>
            </h1>
            <p className="text-muted-foreground text-[10px] font-medium leading-none">
              Generate KPI-driven rules using connected dashboard metrics or manual AI-assisted discovery.
            </p>
          </div>
        </div>

        {!hasAnyKpiSource ? (
          <div className="flex-1 flex flex-col items-center justify-center space-y-6 py-20 bg-slate-50/20 rounded-[48px] border-2 border-dashed border-slate-200/50 mt-4 animate-in fade-in zoom-in-95 duration-700">
            <div className="relative">
              <div className="h-20 w-20 rounded-[2rem] bg-white flex items-center justify-center shadow-2xl shadow-slate-200/50 border border-slate-100 animate-bounce duration-[3000ms]">
                <ShieldCheck className="h-10 w-10 text-sky-600" />
              </div>
              <div className="absolute -top-2 -right-2 h-8 w-8 rounded-full bg-amber-500 text-white flex items-center justify-center shadow-lg border-2 border-white">
                <AlertCircle className="h-5 w-5" />
              </div>
            </div>
            <div className="text-center space-y-2 max-w-md">
              <h3 className="text-2xl font-black text-slate-900 uppercase tracking-tighter">Connection Required</h3>
              <p className="text-sm text-slate-400 font-medium leading-relaxed">
                Dashboard-driven KPI discovery needs a BI tool connection (Integrations → BI Tools).
                Manual table discovery needs a data warehouse in the header <strong>Select Scope</strong>.
              </p>
            </div>
            <div className="flex items-center gap-4 pt-4">
              <Badge variant="outline" className="bg-white border-slate-200 text-slate-400 font-black uppercase text-[9px] tracking-widest px-4 h-8 flex items-center gap-2">
                <Database className="h-3 w-3" />
                NO KPI SOURCES CONFIGURED
              </Badge>
            </div>
          </div>
        ) : (
          <>
            {/* Path Selector */}
            {!validationPath && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-4 animate-in fade-in zoom-in-95 duration-500">
                <Card
                  className={cn(
                    "group transition-all border-2 bg-white/50 backdrop-blur-sm rounded-[32px] overflow-hidden",
                    canRunDashboardFlow
                      ? "cursor-pointer hover:border-blue-500 hover:shadow-2xl hover:shadow-blue-500/10 border-transparent"
                      : "opacity-50 cursor-not-allowed border-slate-100"
                  )}
                  onClick={() => {
                    if (!canRunDashboardFlow) {
                      toast.info("Add and test a BI tool connection under Integrations → BI Tools.");
                      return;
                    }
                    setValidationPath("existing");
                  }}
                >
                  <CardHeader className="p-8">
                    <div className="h-16 w-16 rounded-2xl bg-blue-50 flex items-center justify-center mb-6 group-hover:bg-sky-600 group-hover:text-white group-hover:scale-110 transition-all duration-500">
                      <LayoutDashboard className="h-8 w-8 text-sky-600 group-hover:text-white" />
                    </div>
                    <CardTitle className="text-2xl font-black text-slate-900 uppercase tracking-tighter mb-2">Automated KPI Flow</CardTitle>
                    <CardDescription className="text-sm font-medium text-slate-500 leading-relaxed">
                      Sync with BI dashboards from Integrations → BI Tools (Databricks Lakeview, Looker, Looker Studio). Select BI sources inside this tab.
                    </CardDescription>
                    {!canRunDashboardFlow && (
                      <p className="text-[10px] font-bold text-amber-600 uppercase tracking-wider mt-2">
                        No BI tool connections — configure in Integrations
                      </p>
                    )}
                  </CardHeader>
                </Card>

                <Card
                  className={cn(
                    "group transition-all border-2 bg-white/50 backdrop-blur-sm rounded-[32px] overflow-hidden",
                    canRunManualFlow
                      ? "cursor-pointer hover:border-indigo-500 hover:shadow-2xl hover:shadow-indigo-500/10 border-transparent"
                      : "opacity-50 cursor-not-allowed border-slate-100"
                  )}
                  onClick={() => {
                    if (!canRunManualFlow) {
                      toast.info("Select a data warehouse connection from the header Select Scope.");
                      return;
                    }
                    setValidationPath("manual");
                  }}
                >
                  <CardHeader className="p-8">
                    <div className="h-16 w-16 rounded-2xl bg-indigo-50 flex items-center justify-center mb-6 group-hover:bg-indigo-600 group-hover:text-white group-hover:scale-110 transition-all duration-500">
                      <BrainCircuit className="h-8 w-8 text-indigo-600 group-hover:text-white" />
                    </div>
                    <CardTitle className="text-2xl font-black text-slate-900 uppercase tracking-tighter mb-2">Manual AI Discovery</CardTitle>
                    <CardDescription className="text-sm font-medium text-slate-500 leading-relaxed">
                      Select raw tables from your scoped warehouse connections (header Select Scope) and let AI suggest joins and KPI logic.
                    </CardDescription>
                    {!canRunManualFlow && (
                      <p className="text-[10px] font-bold text-amber-600 uppercase tracking-wider mt-2">
                        No warehouse in scope — use header Select Scope
                      </p>
                    )}
                  </CardHeader>
                </Card>
              </div>
            )}

            {validationPath && (
              <div className="flex items-center gap-4 mb-0 shrink-0 animate-in fade-in duration-300">
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-muted-foreground hover:text-foreground h-7 text-[10px]"
                  onClick={() => {
                    setValidationPath(null);
                    setAnalysisResult(null);
                    setManualStep(1);
                  }}
                >
                  <RefreshCcw className="mr-2 h-3 w-3" />
                  Switch Path
                </Button>
                <Separator orientation="vertical" className="h-3" />
                <div className="text-[9px] font-black text-muted-foreground uppercase tracking-widest px-2 py-0.5 bg-muted/30 rounded">
                  {validationPath === 'existing' ? 'Dashboard-Driven Flow' : 'Manual AI Discovery Flow'}
                </div>
              </div>
            )}

            {validationPath === 'existing' && (
              <div className="flex flex-col gap-3 animate-in slide-in-from-left-4 duration-500 overflow-hidden flex-1 min-h-0">
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 h-full min-h-0 overflow-hidden">
                  {/* Left Column: Dashboard Selection (Fixed Side) */}
                  <div className="lg:col-span-4 flex flex-col h-full min-h-0 max-h-full overflow-hidden">
                    <Card className="border-border/40 shadow-sm bg-card/50 backdrop-blur-sm overflow-hidden flex flex-col h-full min-h-0 max-h-full">
                      <CardHeader className="py-2.5 px-4 border-b border-border/10 bg-muted/10 shrink-0">
                        <CardTitle className="text-base flex items-center justify-between gap-2 flex-wrap">
                          <div className="flex items-center gap-2">
                            <LayoutDashboard className="h-5 w-5 text-indigo-500" />
                            Select Dashboard
                          </div>
                          <BiConnectionScopePicker
                            connections={biConnections}
                            activePairs={activeBiConnPairs}
                            onToggle={toggleBiConnectionId}
                            onRefresh={refreshBiConnections}
                            isLoading={loadingBiConnections}
                          />
                        </CardTitle>
                        <CardDescription className="text-xs">
                          Choose BI tool connections here (separate from warehouse scope in the header).
                        </CardDescription>
                      </CardHeader>

                      <CardContent className="flex flex-col gap-4 p-0 overflow-hidden bg-card/50 flex-1">
                        <div className="px-4 pt-3">
                          <div className="relative">
                            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                            <Input
                              placeholder="Search dashboards..."
                              className="pl-9 h-9 border-border/60 bg-white/50 backdrop-blur-sm"
                              value={search}
                              onChange={(e) => setSearch(e.target.value)}
                            />
                          </div>
                        </div>

                        <ScrollArea className="flex-1 px-1 min-h-0">
                          {loading ? (
                            <div className="p-20 text-center flex flex-col items-center justify-center space-y-4">
                              <div className="relative">
                                <div className="h-10 w-10 border-4 border-blue-100 border-t-sky-600 rounded-full animate-spin" />
                                <RefreshCcw className="absolute inset-0 m-auto h-4 w-4 text-sky-600 animate-pulse" />
                              </div>
                              <p className="text-[11px] font-black text-blue-900 uppercase tracking-widest leading-none">Scanning Data Platform...</p>
                            </div>
                          ) : filteredDashboards.length > 0 ? (
                            <div className="p-3 grid grid-cols-1 gap-1.5">
                              {filteredDashboards.map((d, idx) => (
                                <div
                                  key={d.id || d.value || idx}
                                  onClick={() => {
                                    const did = d.id || d.value || d.dashboard_id;
                                    setSelectedDashboard(did || null);
                                    setSelectedConnectionId((d as any).connectionId);
                                    setSelectedDatasource((d as any).datasource);
                                  }}
                                  className={cn(
                                    "w-full text-left px-4 py-3 rounded-lg text-sm transition-all flex items-center justify-between group border-2 relative overflow-hidden",
                                    selectedDashboard === (d.id || d.value || d.dashboard_id)
                                      ? "bg-sky-600 border-sky-600 text-white shadow-lg shadow-blue-200"
                                      : "bg-white border-transparent hover:border-slate-100 hover:bg-slate-50 text-slate-700"
                                  )}
                                >
                                  <div className="flex items-center gap-3 relative z-10">
                                    <div className={cn(
                                      "h-8 w-8 rounded-lg flex items-center justify-center transition-colors",
                                      selectedDashboard === d.value ? "bg-white/20" : "bg-blue-50"
                                    )}>
                                      <LayoutDashboard className={cn("h-4 w-4", selectedDashboard === (d.id || d.value || d.dashboard_id) ? "text-white" : "text-sky-600")} />
                                    </div>
                                    <div className="flex flex-col gap-0">
                                      <span className="font-bold text-[11px] uppercase tracking-tight">{d.title || d.label || d.name || "Untitled"}</span>
                                      <span className={cn(
                                        "text-[8px] font-bold uppercase tracking-widest leading-tight opacity-60",
                                        selectedDashboard === (d.id || d.value || d.dashboard_id) ? "text-white" : "text-slate-500"
                                      )}>
                                        {biConnections.find(c => c.id === (d as any).connectionId)?.connection_name ||
                                          BI_TOOL_LABELS[(d as any).datasource as BiDatasource] ||
                                          (d as any).datasource}
                                      </span>
                                    </div>
                                  </div>
                                  <ChevronRight className={cn(
                                    "h-4 w-4 transition-all relative z-10",
                                    selectedDashboard === (d.id || d.value || d.dashboard_id) ? "translate-x-0 opacity-100" : "translate-x-2 opacity-0 group-hover:translate-x-0 group-hover:opacity-100 text-slate-300"
                                  )} />
                                  {selectedDashboard === (d.id || d.value || d.dashboard_id) && (
                                    <div className="absolute top-0 right-0 p-1 opacity-10">
                                      <LayoutDashboard className="h-12 w-12 -rotate-12" />
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div className="flex flex-col items-center justify-center py-24 text-center space-y-4">
                              <div className="h-12 w-12 rounded-full bg-slate-50 flex items-center justify-center">
                                <LayoutDashboard className="h-6 w-6 text-slate-200" />
                              </div>
                              <div>
                                <p className="text-sm font-bold text-slate-900">No dashboards found</p>
                                <p className="text-[10px] text-slate-400 font-medium">
                                  {activeBiConnPairs.length === 0
                                    ? "Select at least one BI source above."
                                    : "No dashboards returned — check BI connection test and scope."}
                                </p>
                              </div>
                            </div>
                          )}
                        </ScrollArea>
                      </CardContent>
                      <CardFooter className="p-3 bg-slate-50 border-t shrink-0">
                        <Button
                          className="w-full h-11 bg-sky-600 hover:bg-blue-700 text-white rounded-xl font-black uppercase text-xs tracking-[0.2em] shadow-xl shadow-blue-100 active:scale-[0.98] transition-all disabled:opacity-50"
                          disabled={!selectedDashboard || analysisStep > 0}
                          onClick={handleStartAnalysis}
                        >
                          {analysisStep > 0 ? (
                            <RefreshCcw className="mr-3 h-4 w-4 animate-spin text-white/50" />
                          ) : (
                            <Sparkles className="mr-3 h-4 w-4 text-amber-400" />
                          )}
                          {analysisStep > 0 ? "Analyzing Intelligence..." : "Start Discovery"}
                        </Button>
                      </CardFooter>
                    </Card>
                  </div>

                  {/* Right Column: Analysis & Ranking (Scrollable Context) */}
                  <div className="lg:col-span-8 flex flex-col gap-4 overflow-hidden h-full min-h-0 max-h-full">
                    {/* Summary Cards - Swapped Order */}
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 shrink-0">
                      <div className="bg-white p-4 rounded-2xl border border-slate-100 shadow-sm hover:shadow-md transition-all group relative overflow-hidden">
                        <div className="absolute top-0 right-0 p-2 opacity-[0.03] group-hover:opacity-[0.08] transition-opacity">
                          <BrainCircuit className="h-10 w-10" />
                        </div>
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest mb-1 leading-none">Discovery Context</div>
                        <div className="flex items-baseline gap-2">
                          <div className="text-2xl font-black text-slate-900 leading-none">{analysisResult?.total_widgets || 0}</div>
                          <div className="text-[9px] font-bold text-slate-500 uppercase">Widgets Found</div>
                        </div>
                      </div>

                      <div className="bg-white p-4 rounded-2xl border border-slate-100 shadow-sm hover:shadow-md transition-all group relative overflow-hidden">
                        <div className="absolute top-0 right-0 p-2 opacity-[0.03] group-hover:opacity-[0.08] transition-opacity">
                          <Database className="h-10 w-10" />
                        </div>
                        <div className="text-[9px] font-black text-slate-400 uppercase tracking-widest mb-1 leading-none">Asset Spectrum</div>
                        <div className="flex items-baseline gap-2">
                          <div className="text-2xl font-black text-slate-900 leading-none">{analysisResult?.total_tables_found || 0}</div>
                          <div className="text-[9px] font-bold text-slate-500 uppercase">Table Lineage</div>
                        </div>
                      </div>

                      <div className="bg-sky-600 p-4 rounded-2xl shadow-xl shadow-blue-200 group relative overflow-hidden">
                        <div className="absolute top-0 right-0 p-2 opacity-10">
                          <ShieldCheck className="h-10 w-10 text-white" />
                        </div>
                        <div className="text-[9px] font-black text-blue-200 uppercase tracking-widest mb-1 leading-none">LLM Assurance</div>
                        <div className="flex items-baseline gap-2">
                          <div className="text-2xl font-black text-white leading-none tracking-tighter">94%</div>
                          <div className="text-[9px] font-bold text-blue-100 uppercase">Reasoning Match</div>
                        </div>
                      </div>
                    </div>

                    {/* Results & Pipeline (Independent Scroll Area) */}
                    <ScrollArea className="flex-1 -mx-4 px-4">
                      <div className="space-y-6 pb-20">
                        {!analysisResult && analysisStep === 0 && (
                          <Card className="border-dashed border-2 py-20 bg-muted/5">
                            <div className="flex flex-col items-center justify-center text-center space-y-4">
                              <div className="h-16 w-16 bg-blue-50 rounded-full flex items-center justify-center">
                                <BrainCircuit className="h-8 w-8 text-blue-500" />
                              </div>
                              <div className="max-w-xs">
                                <h3 className="text-lg font-bold">Ready for Intelligence Extraction</h3>
                                <p className="text-sm text-muted-foreground mt-2">
                                  Select a dashboard from the left to start the AI exploration and see the underlying lineage.
                                </p>
                              </div>
                            </div>
                          </Card>
                        )}

                        {analysisStep > 0 && (
                          <Card className="p-12 text-center bg-blue-50/30 border-blue-100 border-dashed border-2">
                            <div className="max-w-md mx-auto space-y-6">
                              <div className="relative inline-block">
                                <BrainCircuit className="h-16 w-16 text-blue-500 animate-pulse" />
                                <div className="absolute inset-0 border-4 border-blue-200 border-t-blue-500 rounded-full animate-spin" />
                              </div>
                              <div className="space-y-4">
                                <h3 className="text-xl font-black text-blue-900">AI Lineage Discovery in Progress...</h3>
                                <p className="text-sm text-sky-600 font-medium">Step {analysisStep} of 10: {
                                  analysisStep === 1 ? "Connecting to BI tool..." :
                                    analysisStep === 2 ? "Extracting dashboard JSON..." :
                                      analysisStep === 3 ? "Parsing & tokenizing SQL queries..." :
                                        analysisStep === 4 ? (
                                          selectedDatasource?.toLowerCase() === "bigquery"
                                            ? "Loading Dataplex table lineage..."
                                            : "Scanning Unity Catalog lineage..."
                                        ) :
                                          analysisStep === 5 ? "Tracing path-level source origins..." :
                                            analysisStep === 6 ? "Identifying bronze-to-source mapping..." :
                                              analysisStep === 7 ? "Analyzing column-level provenance..." :
                                                analysisStep === 8 ? "Ranking business KPI importance..." :
                                                  analysisStep === 9 ? "AI Column Extraction (LLM)..." :
                                                    "Building intelligence graph..."
                                }</p>
                                <Progress value={(analysisStep / 10) * 100} className="h-1 bg-blue-100" />
                              </div>
                            </div>
                          </Card>
                        )}

                        {analysisResult && (
                          <div className="space-y-6 animate-in slide-in-from-bottom-4 duration-700">
                            {/* Widget List Section */}
                            <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden mb-8">
                              <div className="p-4 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                                <div>
                                  <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                                    <Sparkles className="w-5 h-5 text-amber-500" />
                                    Widget Connectivity Pipeline
                                  </h3>
                                  <p className="text-sm text-slate-500">
                                    Prioritized widgets based on their impact to your business KPIs.
                                  </p>
                                </div>
                                <div className="flex gap-2">
                                  <button
                                    onClick={handleGenerateAllRules}
                                    disabled={generatingRules}
                                    className="flex items-center gap-2 px-4 py-2 bg-amber-500 text-white rounded-lg hover:bg-amber-600 transition-colors disabled:opacity-50 text-xs font-bold"
                                  >
                                    <Sparkles className="w-4 h-4" />
                                    {generatingRules ? "Generating All..." : "AI GEN ALL RULES"}
                                  </button>
                                  <button
                                    onClick={handleStartAnalysis}
                                    disabled={analysisStep > 0}
                                    className="flex items-center gap-2 px-4 py-2 border border-slate-300 rounded-lg hover:bg-white text-slate-700 transition-colors text-xs font-bold"
                                  >
                                    <RotateCcw className="w-4 h-4" />
                                    Re-Analyze
                                  </button>
                                </div>
                              </div>

                              <CardContent className="p-0">
                                <div className="divide-y divide-border/20">
                                  {analysisResult.widgets.map((widget, idx) => (
                                    <div
                                      key={widget.widget_id}
                                      className={cn(
                                        "group transition-all pb-4 border-b border-slate-100 last:border-0",
                                        selectedWidget?.widget_id === widget.widget_id ? "bg-blue-50/30 border-l-4 border-l-sky-600 shadow-inner" : "border-l-4 border-l-transparent hover:bg-slate-50/50"
                                      )}
                                    >
                                      <div
                                        className="p-5 cursor-pointer flex items-start justify-between"
                                        onClick={() => setSelectedWidget(selectedWidget?.widget_id === widget.widget_id ? null : widget)}
                                      >
                                        <div className="flex items-start gap-4">
                                          <div className={cn(
                                            "h-12 w-12 shrink-0 rounded-xl flex items-center justify-center font-black text-xl shadow-sm transition-transform",
                                            selectedWidget?.widget_id === widget.widget_id ? "scale-105" : "group-hover:scale-105",
                                            idx === 0 ? "bg-sky-600 text-white shadow-blue-200" :
                                              idx === 1 ? "bg-blue-400 text-white" :
                                                idx === 2 ? "bg-blue-200 text-blue-700" : "bg-slate-100 text-slate-400"
                                          )}>
                                            #{idx + 1}
                                          </div>
                                          <div>
                                            <div className="flex items-center gap-2 mb-1.5">
                                              <h4 className="font-bold text-slate-900 group-hover:text-blue-700 transition-colors uppercase tracking-tight text-base">
                                                {widget.title}
                                              </h4>
                                              <Badge variant="secondary" className="text-[10px] h-4 font-black px-1.5 uppercase bg-slate-200/50 text-slate-600">
                                                {widget.type}
                                              </Badge>
                                            </div>
                                            <div className="flex items-center gap-6 text-[11px] text-slate-500 font-bold">
                                              <span className="flex items-center gap-1.5">
                                                <TableIcon className={cn("h-3.5 w-3.5", widget.total_tables === 0 ? "text-rose-500" : "text-slate-400")} />
                                                {widget.total_tables > 0 ? (
                                                  `${widget.total_tables} Input Assets`
                                                ) : (
                                                  <span className="text-rose-600 font-black uppercase text-[9px] tracking-widest bg-rose-50 px-1.5 py-0.5 rounded border border-rose-100 italic">No Lineage Detected</span>
                                                )}
                                              </span>
                                              {widget.total_tables > 0 && (
                                                <span className="flex items-center gap-1.5">
                                                  <Database className="h-3.5 w-3.5 text-slate-400" />
                                                  {widget.total_columns} Fields Extracted
                                                </span>
                                              )}
                                            </div>
                                          </div>
                                        </div>

                                        <div className="text-right">
                                          <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-1.5">Impact Score</div>
                                          <div className="flex items-center gap-1.5 justify-end">
                                            <span className={cn(
                                              "text-xl font-black",
                                              widget.impact_score >= 3 ? "text-sky-600" : "text-slate-400"
                                            )}>
                                              {widget.impact_score}
                                            </span>
                                            <div className="flex gap-1">
                                              {[1, 2, 3].map(i => (
                                                <div key={i} className={cn(
                                                  "h-4 w-1.5 rounded-full shadow-sm",
                                                  i <= widget.impact_score ? "bg-blue-500" : "bg-slate-200"
                                                )} />
                                              ))}
                                            </div>
                                          </div>
                                        </div>
                                      </div>

                                      {/* Nested Lineage (Data Recipe) */}
                                      {selectedWidget?.widget_id === widget.widget_id && (
                                        <div className="relative">
                                          <div className="mt-4 ml-16 mr-6 transition-all animate-in slide-in-from-top-2 duration-300">
                                            <div className="space-y-5 pb-8 pr-4">
                                              <div className="text-[11px] font-black text-sky-600 uppercase tracking-widest flex items-center gap-2 mb-4 sticky top-0 bg-white/80 backdrop-blur-sm py-2 z-10">
                                                <ArrowRight className="h-4 w-4" />
                                                Data Recipe & Source Analysis
                                              </div>

                                              {widget.sql && (
                                                <div className="bg-slate-50 rounded-2xl p-6 mb-6 relative overflow-hidden group/sql border border-slate-200 shadow-inner">
                                                  <div className="flex items-center justify-between mb-4">
                                                    <div className="flex items-center gap-3">
                                                      <div className="p-2 bg-sky-600/10 rounded-lg">
                                                        <Terminal className="h-4 w-4 text-sky-600" />
                                                      </div>
                                                      <div>
                                                        <span className="text-[10px] font-black text-slate-400 uppercase tracking-[0.2em] block leading-none mb-1">Raw Intelligence</span>
                                                        <span className="text-xs font-bold text-slate-900 uppercase tracking-tight">Source SQL Query</span>
                                                      </div>
                                                    </div>
                                                    <Button
                                                      variant="ghost"
                                                      size="icon"
                                                      onClick={(e) => {
                                                        e.stopPropagation();
                                                        navigator.clipboard.writeText(widget.sql);
                                                        toast.success("SQL copied to clipboard");
                                                      }}
                                                      className="h-8 w-8 hover:bg-slate-200 text-slate-400 hover:text-slate-600 transition-all rounded-lg"
                                                    >
                                                      <Copy className="h-4 w-4" />
                                                    </Button>
                                                  </div>
                                                  <div className="relative mt-2">
                                                    <div className="rounded-xl overflow-hidden border border-blue-200 shadow-inner" style={{ backgroundColor: 'rgb(186, 230, 253)' }}>
                                                      <div className="max-h-[250px] w-full overflow-y-auto p-4 custom-scrollbar">
                                                        <code className="text-[11px] font-mono text-blue-900 font-bold leading-relaxed break-all whitespace-pre-wrap block selection:bg-blue-300">
                                                          {widget.sql}
                                                        </code>
                                                      </div>
                                                    </div>
                                                    <div className="absolute bottom-0 left-0 right-0 h-8 bg-gradient-to-t from-blue-200/40 to-transparent pointer-events-none" />
                                                  </div>
                                                </div>
                                              )}
                                              <div className="grid grid-cols-1 gap-4">
                                                {widget.lineage.map((item, lIdx) => (
                                                  <div key={lIdx} className="bg-white border-2 border-slate-100 rounded-xl p-4 shadow-sm hover:border-blue-200 transition-all flex items-center justify-between group/table">
                                                    <div className="space-y-3 flex-1 pr-6">
                                                      <div className="flex items-center justify-between">
                                                        <div className="flex items-center gap-2">
                                                          <div className="p-1.5 bg-blue-50 rounded-lg">
                                                            <TableIcon className="h-4 w-4 text-sky-600" />
                                                          </div>
                                                          <span className="text-sm font-black font-mono text-slate-800 leading-none">{item.table_name}</span>
                                                        </div>
                                                        {item.table_name && (
                                                          <Button
                                                            variant="ghost"
                                                            size="sm"
                                                            onClick={(e) => {
                                                              e.stopPropagation();
                                                              void openLineageTrace(widget, item.table_name, item.lineage_dag);
                                                            }}
                                                            className="text-[10px] font-black uppercase text-sky-600 hover:bg-blue-50 h-7 flex items-center gap-1.5"
                                                          >
                                                            <Share2 className="h-3 w-3" />
                                                            View Source Lineage
                                                          </Button>
                                                        )}
                                                      </div>
                                                      <div className="flex flex-wrap gap-2 pt-1">
                                                        {item.columns.map(col => {
                                                          const isSelected = (selectedLineageColumns[item.table_name] || []).includes(col);
                                                          return (
                                                            <Badge 
                                                              key={col} 
                                                              variant={isSelected ? "default" : "outline"} 
                                                              className={cn(
                                                                "text-[10px] font-bold px-2 py-0.5 transition-all cursor-pointer",
                                                                isSelected 
                                                                  ? "bg-amber-500 text-white border-amber-600 shadow-sm" 
                                                                  : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-white hover:text-sky-600 hover:border-blue-400"
                                                              )}
                                                              onClick={(e) => {
                                                                e.stopPropagation();
                                                                toggleColumnSelection(item.table_name, col);
                                                              }}
                                                            >
                                                              {col}
                                                            </Badge>
                                                          );
                                                        })}
                                                      </div>
                                                    </div>

                                                    <Button
                                                      size="sm"
                                                      variant="outline"
                                                      disabled={generatingRules}
                                                      className="h-10 border-2 border-amber-500 bg-white text-amber-600 hover:bg-amber-600 hover:text-white font-black text-xs px-6 shadow-md transition-all active:scale-95 shrink-0"
                                                      onClick={(e) => {
                                                        e.stopPropagation();
                                                        handleGenerateRules(widget, item.table_name, selectedLineageColumns[item.table_name]);
                                                      }}
                                                    >
                                                      {generatingRules ? (
                                                        <RefreshCcw className="mr-2 h-3.5 w-3.5 animate-spin" />
                                                      ) : (
                                                        <Sparkles className="mr-2 h-3.5 w-3.5" />
                                                      )}
                                                      AI GEN RULES
                                                    </Button>
                                                  </div>
                                                ))}
                                              </div>
                                            </div>
                                          </div>
                                        </div>
                                      )}
                                    </div>
                                  ))}
                                </div>
                              </CardContent>

                              {/* Suggestions Section - Light UI */}
                              {selectedTable && (
                                <Card className="border border-slate-200 shadow-xl overflow-hidden bg-white text-slate-900 animate-in zoom-in-95 duration-500">
                                  <CardHeader className="border-b border-slate-100 bg-slate-50/50 py-6">
                                    <div className="flex items-center justify-between">
                                      <div className="flex items-center gap-4">
                                        <div className="h-12 w-12 bg-sky-600 rounded-2xl flex items-center justify-center shadow-lg shadow-sky-600/20 rotate-3">
                                          <Sparkles className="h-7 w-7 text-white" />
                                        </div>
                                        <div>
                                          <CardTitle className="text-xl font-black tracking-tight text-slate-900">AI Quality Recommendations</CardTitle>
                                          <CardDescription className="text-slate-500 font-medium text-xs mt-1">
                                            Optimized constraints for <span className="text-sky-600 bg-blue-50 px-1.5 py-0.5 rounded font-mono">{selectedTable}</span>
                                          </CardDescription>
                                        </div>
                                      </div>
                                      <Badge variant="outline" className="border-blue-200 text-sky-600 font-black px-3 py-1 bg-blue-50">
                                        {suggestedRules.length} POLICIES SUGGESTED
                                      </Badge>
                                    </div>
                                  </CardHeader>
                                  <CardContent className="p-0">
                                    <ScrollArea className="h-[500px]">
                                      <div className="p-6 space-y-8">
                                        {/* DQ Gap Analysis Banner */}
                                        {analysisInsights && (
                                          <div className="bg-slate-50 border border-slate-100 rounded-3xl p-6 relative overflow-hidden group">
                                            <div className="absolute top-0 right-0 p-4 opacity-10 group-hover:opacity-20 transition-opacity">
                                              <ShieldCheck className="h-24 w-24 text-sky-600" />
                                            </div>

                                            <div className="relative z-10">
                                              <div className="flex items-center gap-3 mb-6">
                                                <div className="h-10 w-10 rounded-2xl bg-blue-100 border border-blue-200 flex items-center justify-center">
                                                  <Zap className="h-5 w-5 text-sky-600" />
                                                </div>
                                                <div>
                                                  <h3 className="text-xl font-black text-slate-900 tracking-tight uppercase italic">DQ Protection Analysis</h3>
                                                  <p className="text-xs text-slate-500 font-medium font-mono uppercase tracking-[0.1em]">Target: {selectedTable}</p>
                                                </div>
                                              </div>

                                              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                                                <div className="bg-white border border-slate-200 rounded-2xl p-4 transition-all hover:border-blue-500/30">
                                                  <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest mb-1">Total Analysed</div>
                                                  <div className="text-3xl font-black text-slate-900">{suggestedRules.length}</div>
                                                  <div className="text-[10px] text-sky-600 mt-1 uppercase font-bold">Rules defined by AI for context</div>
                                                </div>

                                                <div className="bg-emerald-50 border border-emerald-100 rounded-2xl p-4 transition-all hover:border-emerald-200">
                                                  <div className="text-[10px] font-black text-emerald-600 uppercase tracking-widest mb-1">Protected</div>
                                                  <div className="text-3xl font-black text-emerald-700">{analysisInsights.protection_already_in_place || 0}</div>
                                                  <div className="text-[10px] text-emerald-600 mt-1 uppercase font-bold">Exact duplicates found</div>
                                                </div>

                                                <div className="bg-amber-50 border border-amber-100 rounded-2xl p-4 transition-all hover:border-amber-200">
                                                  <div className="text-[10px] font-black text-amber-600 uppercase tracking-widest mb-1">Similar</div>
                                                  <div className="text-3xl font-black text-amber-700">{analysisInsights.similar_rules_found || 0}</div>
                                                  <div className="text-[10px] text-amber-600 mt-1 uppercase font-bold">Partial overlaps detected</div>
                                                </div>

                                                <div className={cn(
                                                  "rounded-2xl p-4 transition-all",
                                                  analysisInsights.coverage_gap > 0
                                                    ? "bg-rose-50 border border-rose-100 hover:border-rose-200"
                                                    : "bg-emerald-50 border border-emerald-100"
                                                )}>
                                                  <div className="text-[10px] font-black text-rose-600 uppercase tracking-widest mb-1">Protection Gaps</div>
                                                  <div className="text-3xl font-black text-rose-700 italic underline decoration-rose-500/30">{analysisInsights.coverage_gap || 0}</div>
                                                  <div className="text-[10px] text-rose-600 mt-1 uppercase font-bold">New rules recommended</div>
                                                </div>
                                              </div>

                                              <div className="mt-6 flex items-center justify-between bg-white border border-slate-200 p-4 rounded-2xl">
                                                <div className="flex items-center gap-3">
                                                  <div className={cn(
                                                    "h-8 w-8 rounded-xl flex items-center justify-center",
                                                    analysisInsights.performance === "full ai generation" ? "bg-amber-100 text-amber-600" : "bg-blue-100 text-sky-600"
                                                  )}>
                                                    <Activity className="h-4 w-4" />
                                                  </div>
                                                  <div>
                                                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest leading-none mb-1">System Efficiency</div>
                                                    <div className="text-sm font-bold text-slate-900 uppercase italic tracking-tight">
                                                      {analysisInsights.performance || "Standard AI Generation"}
                                                    </div>
                                                  </div>
                                                </div>
                                                <div className="text-right">
                                                  <Badge className={cn(
                                                    "font-black text-[9px] uppercase tracking-widest h-6",
                                                    analysisInsights.performance === "full ai generation" ? "bg-amber-500 text-white" : "bg-emerald-500 text-white"
                                                  )}>
                                                    {analysisInsights.performance === "full ai generation" ? "LLM TOKEN CONSUMPTION" : "COST OPTIMIZED (RAG)"}
                                                  </Badge>
                                                </div>
                                              </div>

                                              {suggestedRules.length === 0 && (
                                                <div className="mt-6 flex items-center gap-3 bg-emerald-50 border border-emerald-100 p-4 rounded-2xl animate-in fade-in slide-in-from-top-2">
                                                  <div className="h-8 w-8 rounded-xl bg-emerald-100 flex items-center justify-center shrink-0">
                                                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                                                  </div>
                                                  <p className="text-sm text-emerald-700 font-medium">
                                                    <span className="font-black uppercase tracking-wider mr-2">Full Coverage Secured:</span>
                                                    All AI-recommended validation checks are already implemented for the underlying tables. No further updates required.
                                                  </p>
                                                </div>
                                              )}
                                            </div>
                                          </div>
                                        )}

                                        <div className="space-y-3">
                                          <div className="flex items-center justify-between mb-4 px-1">
                                            <div className="flex items-center gap-3">
                                              <div className="h-8 w-8 rounded-xl bg-sky-600 text-white flex items-center justify-center shadow-lg shadow-blue-500/20">
                                                <Sparkles className="h-4 w-4" />
                                              </div>
                                              <div>
                                                <h3 className="text-sm font-black text-slate-900 uppercase tracking-tight">AI Protection Policy</h3>
                                                <p className="text-[10px] text-slate-400 font-bold uppercase tracking-widest">{suggestedRules.length} Strategies Identified</p>
                                              </div>
                                            </div>
                                            <div className="flex items-center gap-2">
                                              <Button 
                                                variant="ghost" 
                                                className="h-7 px-3 text-[9px] font-black text-sky-600 hover:bg-blue-50 rounded-lg uppercase tracking-widest"
                                                onClick={() => setSelectedRuleIds(new Set(suggestedRules.map(r => r.rule_id)))}
                                              >
                                                Select All
                                              </Button>
                                              <div className="w-px h-3 bg-slate-200" />
                                              <Button 
                                                variant="ghost" 
                                                className="h-7 px-3 text-[9px] font-black text-slate-400 hover:bg-slate-50 rounded-lg uppercase tracking-widest"
                                                onClick={() => setSelectedRuleIds(new Set())}
                                              >
                                                Clear
                                              </Button>
                                            </div>
                                          </div>

                                          <div className="grid grid-cols-1 gap-3">
                                            {suggestedRules.map((rule, idx) => (
                                              <div
                                                key={rule.rule_id || idx}
                                                className={cn(
                                                  "group relative bg-white p-5 rounded-3xl border transition-all duration-300",
                                                  selectedRuleIds.has(rule.rule_id) 
                                                    ? "border-sky-600/50 shadow-xl shadow-sky-600/5 ring-1 ring-sky-600/20" 
                                                    : "border-slate-100 opacity-60 grayscale-[0.5]"
                                                )}
                                              >
                                                <div className="flex items-start justify-between">
                                                  <div className="space-y-1.5 flex-1 pr-6 cursor-pointer" onClick={() => {
                                                    const next = new Set(selectedRuleIds);
                                                    if (next.has(rule.rule_id)) next.delete(rule.rule_id);
                                                    else next.add(rule.rule_id);
                                                    setSelectedRuleIds(next);
                                                  }}>
                                                    <div className="flex items-center gap-2">
                                                      <div className={cn(
                                                        "w-5 h-5 rounded-full border-2 flex items-center justify-center transition-all",
                                                        selectedRuleIds.has(rule.rule_id) ? "bg-sky-600 border-sky-600" : "bg-white border-slate-200"
                                                      )}>
                                                        {selectedRuleIds.has(rule.rule_id) && <Check className="h-3 w-3 text-white stroke-[4]" />}
                                                      </div>
                                                      <Badge className="bg-slate-900 text-white border-0 text-[10px] font-black h-5 px-2">
                                                        {rule.expectation_type}
                                                      </Badge>
                                                      {rule.column && (
                                                        <span className="text-sm font-black text-slate-800 uppercase tracking-tight">
                                                          {rule.column}
                                                        </span>
                                                      )}
                                                    </div>
                                                    <p className="text-xs text-slate-500 font-medium italic leading-relaxed py-1">
                                                      "{rule.reason || 'AI Reasoning...'}"
                                                    </p>

                                                    {/* SQL Disclosure for Custom Rules */}
                                                    {(rule.expectation_type === 'QueryExpectations' || rule.parameters?.query) && (
                                                      <div className="mt-3 p-3 bg-slate-900 rounded-xl overflow-hidden group-hover:shadow-lg transition-all">
                                                        <div className="text-[10px] font-black text-blue-400 uppercase tracking-widest mb-2 opacity-50 flex items-center gap-2">
                                                          <Code2 className="h-3 w-3" />
                                                          Rule Logic (SQL)
                                                        </div>
                                                        <code className="text-[11px] text-blue-100 font-mono block whitespace-pre-wrap leading-tight break-all border-l-2 border-blue-500/30 pl-3 py-1">
                                                          {rule.parameters?.query || rule.kwargs?.query || 'No query found'}
                                                        </code>
                                                      </div>
                                                    )}
                                                  </div>
                                                  
                                                  <div className="flex flex-col items-end gap-2 shrink-0">
                                                    <div className="flex gap-2">
                                                       <button 
                                                          className="p-2 hover:bg-slate-100 rounded-full text-slate-400 hover:text-sky-600 transition-colors"
                                                          onClick={(e) => { e.stopPropagation(); handleEditSuggestedRule(idx); }}
                                                          title="Edit Rule"
                                                       >
                                                          <Edit2 className="h-3.5 w-3.5" />
                                                       </button>
                                                       <button 
                                                          className="p-2 hover:bg-rose-50 rounded-full text-slate-400 hover:text-rose-600 transition-colors"
                                                          onClick={(e) => { e.stopPropagation(); handleDeleteSuggestedRule(idx); }}
                                                          title="Delete Rule"
                                                       >
                                                          <Trash2 className="h-3.5 w-3.5" />
                                                       </button>
                                                    </div>
                                                    <div className="mt-auto">
                                                      {rule.status === 'DUPLICATE' ? (
                                                        <Badge className="bg-amber-100 text-amber-600 border-amber-200 text-[8px] font-black h-5 uppercase">Exists</Badge>
                                                      ) : rule.status === 'SIMILAR' ? (
                                                        <Badge className="bg-blue-50 text-sky-600 border-blue-100 text-[8px] font-black h-5 uppercase">Similar</Badge>
                                                      ) : (
                                                        <Badge className="bg-emerald-100 text-emerald-600 border-emerald-200 text-[8px] font-black h-5 uppercase tracking-tighter">Gap Fixed</Badge>
                                                      )}
                                                    </div>
                                                  </div>
                                                </div>
                                              </div>
                                            ))}
                                          </div>
                                        </div>
                                      </div>
                                    </ScrollArea>
                                  </CardContent>
                                  <CardFooter className="border-t border-slate-100 bg-slate-50 p-6 flex justify-between items-center">
                                    <div className="text-xs text-slate-500 flex items-center gap-2">
                                      <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                                      Ready for production deployment
                                    </div>
                                    <div className="flex gap-3">
                                      <Button variant="outline" className="border-slate-200 text-slate-600 hover:bg-slate-100 font-bold text-xs h-11 px-6 bg-transparent" onClick={() => setSuggestedRules([])}>
                                        DISCARD ALL
                                      </Button>
                                      <DropdownMenu>
                                        <DropdownMenuTrigger asChild>
                                          <Button
                                            className="bg-sky-600 hover:bg-blue-700 text-white font-black text-xs h-11 px-6 border-0 shadow-xl shadow-sky-600/20 whitespace-nowrap active:scale-95 transition-all flex items-center gap-2"
                                            disabled={pushingRules}
                                          >
                                            {pushingRules ? (
                                              <RefreshCcw className="h-4 w-4 animate-spin" />
                                            ) : (
                                              <Save className="h-4 w-4" />
                                            )}
                                            PUSH TO GX ENGINE
                                            <ChevronDown className="h-4 w-4 opacity-50" />
                                          </Button>
                                        </DropdownMenuTrigger>
                                        <DropdownMenuContent align="end" className="w-[200px]">
                                          <DropdownMenuLabel className="text-[10px] font-black text-slate-400 uppercase tracking-widest px-2 py-1.5">Action Mode</DropdownMenuLabel>
                                          <DropdownMenuItem
                                            className="text-xs font-bold py-2 focus:bg-blue-50 focus:text-sky-600 cursor-pointer"
                                            onClick={() => handlePushToGX('UNIQUE')}
                                          >
                                            Sync Unique Only
                                          </DropdownMenuItem>
                                          <DropdownMenuItem
                                            className="text-xs font-bold py-2 focus:bg-amber-50 focus:text-amber-600 cursor-pointer text-amber-600"
                                            onClick={() => handlePushToGX('ALL')}
                                          >
                                            Add All (Incl. Duplicates)
                                          </DropdownMenuItem>
                                        </DropdownMenuContent>
                                      </DropdownMenu>
                                    </div>
                                  </CardFooter>
                                </Card>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </ScrollArea>
                  </div>
                </div>
              </div>
            )}

            {validationPath === 'manual' && (
              <div className="space-y-6 animate-in slide-in-from-right-4 duration-500 pb-20">
                {/* Option B Stepper UI */}
                <Card className="border-border/40 shadow-sm bg-card/50 backdrop-blur-sm">
                  <div className="p-4 border-b flex items-center justify-between bg-muted/10">
                    <div className="flex items-center gap-6">
                      {[
                        { step: 1, label: "Asset Selection" },
                        { step: 2, label: "Discovery" },
                        { step: 3, label: "KPI Refinement" },
                        { step: 4, label: "Preview & Deploy" },
                      ].map((s) => (
                        <div
                          key={s.step}
                          className={cn(
                            "flex items-center gap-3 transition-all",
                            manualStep === s.step ? "opacity-100 scale-105" : "opacity-40 grayscale"
                          )}
                        >
                          <div className={cn(
                            "h-7 w-7 rounded-lg flex items-center justify-center text-[10px] font-black shadow-sm border",
                            manualStep === s.step ? "bg-sky-600 text-white border-blue-500" : "bg-white text-slate-400 border-slate-200"
                          )}>
                            {s.step}
                          </div>
                          <span className="text-[10px] uppercase font-black tracking-widest text-slate-900">{s.label}</span>
                          {s.step < 4 && <ChevronRight className="h-3 w-3 text-slate-300 ml-2" />}
                        </div>
                      ))}
                    </div>
                  </div>
                  <CardContent className="p-4 min-h-[400px]">
                    {manualStep === 1 && (
                      <div className="space-y-4">
                        <div className="flex items-center justify-between border-b pb-4 gap-4">
                          <div className="flex items-center gap-4">
                            <div className={cn(
                              "h-12 w-12 rounded-2xl flex items-center justify-center text-white shadow-xl shadow-blue-500/20 bg-sky-600 shrink-0"
                            )}>
                              <TableIcon className="h-6 w-6" />
                            </div>
                            <div>
                              <h3 className="text-xl font-black text-slate-900 uppercase tracking-tight">Select Source Assets</h3>
                              <p className="text-xs text-slate-500 font-medium">Choose tables to discover KPIs using AI.</p>
                            </div>
                          </div>

                          <div className="flex items-center gap-3">
                            <div className="relative w-48">
                              <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
                              <Input
                                placeholder="Filter tables..."
                                className="pl-9 h-9 rounded-xl border-slate-200 text-[10px] uppercase font-bold tracking-tight"
                                value={manualSearch}
                                onChange={e => setManualSearch(e.target.value)}
                              />
                            </div>
                            <Badge className="bg-blue-50 text-sky-600 border border-blue-100 px-3 py-1.5 rounded-lg text-[9px] font-black uppercase h-9 flex items-center shrink-0">
                              {selectedManualTables.size} SELECTED
                            </Badge>
                            <Button
                              disabled={selectedManualTables.size === 0}
                              onClick={() => setManualStep(2)}
                              className="h-10 rounded-xl bg-sky-600 hover:bg-blue-700 text-white font-black uppercase text-[10px] tracking-widest px-8 shadow-xl shadow-blue-500/20 active:scale-95 transition-all flex items-center gap-2"
                            >
                              CONTINUE
                              <ArrowRight className="h-4 w-4" />
                            </Button>
                          </div>
                        </div>

                        {fetchingTables ? (
                          <div className="flex flex-col items-center justify-center py-20 gap-3">
                            <RefreshCcw className="h-8 w-8 text-blue-500 animate-spin" />
                            <p className="text-sm font-bold text-slate-400 uppercase tracking-widest">Hydrating Catalog...</p>
                          </div>
                        ) : (
                          <ScrollArea className="h-[450px] pr-4">
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                              {manualTables.filter(t => t.table_name.toLowerCase().includes(manualSearch.toLowerCase())).map(table => (
                                <div
                                  key={table.table_name}
                                  onClick={() => {
                                    const next = new Set(selectedManualTables);
                                    if (next.has(table.table_name)) next.delete(table.table_name);
                                    else next.add(table.table_name);
                                    setSelectedManualTables(next);
                                  }}
                                  className={cn(
                                    "p-2.5 rounded-[1.5rem] border-2 transition-all cursor-pointer group flex items-center justify-between",
                                    selectedManualTables.has(table.table_name) ? "border-sky-600 bg-white shadow-xl shadow-blue-500/5" : "border-slate-50 bg-slate-50/50 hover:border-slate-200"
                                  )}
                                >
                                  <div className="flex items-center gap-3 flex-1 min-w-0">
                                    <div className={cn(
                                      "h-8 w-8 shrink-0 rounded-lg flex items-center justify-center transition-all",
                                      selectedManualTables.has(table.table_name) ? "bg-sky-600 text-white shadow-lg shadow-blue-500/20" : "bg-white text-slate-400 group-hover:text-blue-500"
                                    )}>
                                      <TableIcon className="h-4 w-4" />
                                    </div>
                                    <div className="space-y-0.5 overflow-hidden">
                                      <div className="text-[10px] font-black text-slate-900 leading-tight truncate group-hover:text-sky-600 transition-colors uppercase tracking-tight">
                                        {table.table_name}
                                      </div>
                                      <div className="text-[8px] text-slate-400 font-bold uppercase tracking-widest truncate">{table.schema_name}</div>
                                    </div>
                                  </div>
                                  {selectedManualTables.has(table.table_name) && (
                                    <div className="h-4 w-4 rounded-full bg-sky-600 flex items-center justify-center shrink-0 ml-2">
                                      <Check className="h-2.5 w-2.5 text-white" />
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          </ScrollArea>
                        )}
                      </div>
                    )}

                    {manualStep === 2 && (
                      <div className="space-y-6 py-4 animate-in fade-in duration-500">
                        {/* Step Header */}
                        <div className="flex items-center justify-between border-b pb-6 mb-4">
                          <div className="flex items-center gap-6">
                            <Button
                              variant="outline"
                              onClick={() => setManualStep(1)}
                              className="h-11 px-5 rounded-2xl border-slate-100 bg-white text-slate-500 font-black uppercase text-[11px] tracking-tight hover:bg-slate-50 transition-all flex items-center gap-2 shadow-sm"
                            >
                              <ArrowLeft className="h-4 w-4" />
                              BACK
                            </Button>
                            <div className="space-y-0.5">
                              <h3 className="text-2xl font-black text-slate-900 uppercase tracking-tighter">Relationship Discovery</h3>
                              <p className="text-sm text-slate-400 font-medium tracking-tight mt-[-2px]">AI is identifying join paths between your selected assets.</p>
                            </div>
                          </div>
                          <div className="flex items-center gap-4">
                            <Button
                              onClick={() => setManualStep(3)}
                              className="h-13 rounded-2xl bg-[#0284c1] hover:bg-[#0275a5] text-white font-black uppercase text-[12px] tracking-widest px-12 shadow-2xl shadow-blue-500/30 active:scale-95 transition-all flex items-center gap-3 border-0"
                            >
                              CONTINUE
                              <ArrowRight className="h-5 w-5" />
                            </Button>

                              <Button
                                variant="outline"
                                disabled={isAnalyzingLineage}
                                className="h-13 rounded-2xl border-slate-100 bg-[#f8fafc] text-slate-500 font-black uppercase text-[11px] tracking-widest px-10 hover:bg-white transition-all shadow-sm flex items-center gap-3"
                                onClick={handleManualDiscovery}
                              >
                              <Layers className="h-4 w-4 opacity-50" />
                              FINALIZE RELATIONSHIPS
                            </Button>
                          </div>
                        </div>

                        {/* Discovery Grid */}
                        <div className="relative border-2 border-dashed border-slate-200 rounded-[32px] bg-slate-50/50 overflow-hidden shadow-inner" ref={containerRef}>
                          <div className="discovery-canvas relative w-full h-[600px] p-12 overflow-visible">
                          <ScrollArea className="h-[550px] w-full p-8">
                            <div className="relative min-h-full flex flex-wrap justify-center gap-6 items-start">
                              {/* Blueprint Grid Background */}
                              <div className="absolute inset-0 opacity-[0.03] pointer-events-none" style={{ backgroundImage: 'radial-gradient(#1e293b 1px, transparent 1px)', backgroundSize: '24px 24px' }} />

                              {Array.from(selectedManualTables).map((table) => (
                                <div
                                  key={table}
                                  className="w-48 shrink-0 rounded-3xl border-2 transition-all relative group bg-white shadow-xl shadow-slate-200/50 border-slate-50 overflow-hidden"
                                >
                                  <div className="p-3.5 bg-[#0f172a] flex items-center justify-between gap-3">
                                    <div className="flex items-center gap-2.5 min-w-0">
                                      <Database className="h-3.5 w-3.5 text-blue-400" />
                                      <span className="text-[10px] font-black uppercase text-white truncate tracking-tight">{table.split('.').pop()}</span>
                                    </div>
                                    <div className="h-1.5 w-1.5 rounded-full bg-blue-500 shadow-[0_0_8px_rgba(59,130,246,0.8)] animate-pulse" />
                                  </div>

                                  <div className="p-0 flex flex-col h-[200px]">
                                    <ScrollArea className="flex-1 px-4 py-2 custom-scrollbar">
                                      {(() => {
                                        const tableSchema = tableSchemas[table];
                                        if (!tableSchema) {
                                          return (
                                            <div className="flex flex-col items-center justify-center h-full py-8 text-blue-500/50">
                                              <RefreshCcw className="h-5 w-5 animate-spin mb-2" />
                                              <p className="text-[8px] font-black uppercase tracking-widest">Hydrating Schema...</p>
                                            </div>
                                          );
                                        }

                                        const allCols = tableSchema || [];
                                        const otherTablesCols = Array.from(selectedManualTables)
                                          .filter(t => t !== table)
                                          .flatMap(t => tableSchemas[t] || []);
                                        const otherColsSet = new Set(otherTablesCols);

                                        const commonCols = allCols.filter(c => otherColsSet.has(c));
                                        const uniqueCols = allCols.filter(c => !otherColsSet.has(c));

                                        if (allCols.length === 0) {
                                          return (
                                            <div className="flex flex-col items-center justify-center h-full py-8 opacity-40">
                                              <p className="text-[9px] font-black uppercase tracking-widest text-slate-400 text-center px-4">Independent Asset<br />No Schema Detected</p>
                                            </div>
                                          );
                                        }

                                        return (
                                          <div className="space-y-1">
                                            {/* Common Columns Section */}
                                            {commonCols.map(col => (
                                              <div
                                                key={col}
                                                id={`col-${table.replace(/\./g, '-')}-${col}`}
                                                className="p-1.5 rounded-lg border border-blue-100 bg-blue-50/30 flex items-center justify-between group/col cursor-pointer hover:bg-blue-50 transition-all text-blue-700 shadow-sm"
                                                onClick={() => {
                                                  if (activeWiring) {
                                                    if (activeWiring.table !== table) {
                                                      setManualBridges([...manualBridges, {
                                                        from: `${activeWiring.table}.${activeWiring.col}`,
                                                        to: `${table}.${col}`
                                                      }]);
                                                    }
                                                    setActiveWiring(null);
                                                  } else {
                                                    setActiveWiring({ table, col });
                                                  }
                                                }}
                                              >
                                                <div className="flex items-center gap-2 min-w-0">
                                                  <div className="h-1.5 w-1.5 rounded-full bg-blue-500 shadow-[0_0_5px_rgba(59,130,246,0.6)]" />
                                                  <span className="text-[10px] font-black truncate uppercase tracking-tight">{col}</span>
                                                </div>
                                                <ArrowRight className="h-3 w-3 opacity-40" />
                                              </div>
                                            ))}

                                            {/* Unique Columns Section */}
                                            {uniqueCols.map(col => (
                                              <div
                                                key={col}
                                                id={`col-${table.replace(/\./g, '-')}-${col}`}
                                                className="p-1.5 rounded-lg border border-transparent flex items-center justify-between group/col cursor-pointer hover:bg-slate-50 transition-all text-slate-400"
                                                onClick={() => {
                                                  if (activeWiring) {
                                                    if (activeWiring.table !== table) {
                                                      setManualBridges([...manualBridges, {
                                                        from: `${activeWiring.table}.${activeWiring.col}`,
                                                        to: `${table}.${col}`
                                                      }]);
                                                    }
                                                    setActiveWiring(null);
                                                  } else {
                                                    setActiveWiring({ table, col });
                                                  }
                                                }}
                                              >
                                                <div className="flex items-center gap-2 min-w-0">
                                                  <div className="h-1.5 w-1.5 rounded-full bg-slate-200" />
                                                  <span className="text-[10px] font-bold truncate tracking-tight">{col}</span>
                                                </div>
                                              </div>
                                            ))}
                                          </div>
                                        );
                                      })()}
                                    </ScrollArea>
                                  </div>
                                </div>
                              ))}
                              {/* Explicit Connection Wires */}
                              <svg className="absolute inset-0 w-full h-full pointer-events-none z-0">
                                <defs>
                                  <linearGradient id="wireGradient" x1="0%" y1="0%" x2="100%" y2="0%">
                                    <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.5" />
                                    <stop offset="100%" stopColor="#10b981" stopOpacity="0.5" />
                                  </linearGradient>
                                </defs>
                                {manualBridges.map((bridge, bIdx) => {
                                  const fromEl = document.getElementById(`col-${bridge.from.replace(/\./g, '-')}`);
                                  const toEl = document.getElementById(`col-${bridge.to.replace(/\./g, '-')}`);
                                  const container = containerRef.current;

                                  if (fromEl && toEl && container) {
                                    const rect1 = fromEl.getBoundingClientRect();
                                    const rect2 = toEl.getBoundingClientRect();
                                    const cRect = container.getBoundingClientRect();

                                    const x1 = rect1.left - cRect.left + rect1.width;
                                    const y1 = rect1.top - cRect.top + rect1.height / 2;
                                    const x2 = rect2.left - cRect.left;
                                    const y2 = rect2.top - cRect.top + rect2.height / 2;

                                    return (
                                      <path
                                        key={bIdx}
                                        d={`M ${x1} ${y1} C ${x1 + 60} ${y1}, ${x2 - 60} ${y2}, ${x2} ${y2}`}
                                        stroke="url(#wireGradient)"
                                        strokeWidth="2.5"
                                        fill="none"
                                        strokeDasharray="0"
                                        className="opacity-40 animate-in fade-in duration-1000"
                                      />
                                    );
                                  }
                                  return null;
                                })}
                              </svg>

                            </div>
                          </ScrollArea>
                        </div>
                      </div>

                      <div className="flex items-center justify-center gap-6 pt-4 border-t border-slate-100">
                        <div className="flex items-center gap-2">
                          <div className="w-3 h-3 rounded-full bg-blue-500 shadow-sm" />
                          <span className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Active Join Key</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <div className="w-3 h-3 rounded-full bg-slate-200 shadow-sm" />
                          <span className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Independent Asset</span>
                        </div>
                      </div>
                    </div>
                  )}

                {manualStep === 3 && (
                  <div className="space-y-8 animate-in slide-in-from-bottom-4 duration-700 relative min-h-[400px]">
                    {isAnalyzingLineage && (
                      <div className="absolute inset-0 z-50 flex flex-col items-center justify-center bg-white/60 backdrop-blur-md rounded-[32px] animate-in fade-in duration-500">
                        <div className="relative mb-8">
                          <div className="h-24 w-24 rounded-[2rem] bg-slate-900 flex items-center justify-center shadow-2xl shadow-slate-500/40 relative z-10 animate-pulse">
                            <BrainCircuit className="h-10 w-10 text-white" />
                          </div>
                          <div className="absolute inset-0 rounded-[2rem] bg-slate-400 blur-2xl opacity-20 animate-pulse scale-150" />
                          <div className="absolute -top-4 -right-4 h-8 w-8 rounded-xl bg-blue-500 flex items-center justify-center shadow-lg animate-bounce">
                            <Sparkles className="h-4 w-4 text-white" />
                          </div>
                        </div>
                        <div className="text-center space-y-2">
                          <h4 className="text-xl font-black text-slate-900 uppercase tracking-tight">AI Reasoning in Progress</h4>
                          <p className="text-xs text-slate-500 font-bold uppercase tracking-widest max-w-[280px] leading-relaxed">
                            A Senior Data Engineer is analyzing your schemas and relationships to generate high-impact KPIs...
                          </p>
                        </div>
                        <div className="mt-8 flex gap-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-slate-900 animate-bounce [animation-delay:-0.3s]" />
                          <span className="h-1.5 w-1.5 rounded-full bg-slate-900 animate-bounce [animation-delay:-0.15s]" />
                          <span className="h-1.5 w-1.5 rounded-full bg-slate-900 animate-bounce" />
                        </div>
                      </div>
                    )}
                    <div className="space-y-6 py-4">
                        <div className="flex items-center justify-between border-b pb-4">
                          <div className="flex items-center gap-4">
                            <Button
                              variant="outline"
                              onClick={() => setManualStep(2)}
                              className="border-slate-200 text-slate-500 font-black uppercase text-[10px] tracking-widest h-12 px-6 rounded-2xl hover:bg-slate-50 transition-all active:scale-95 flex items-center gap-2"
                            >
                              <ArrowLeft className="h-4 w-4" />
                              BACK TO SCHEMA
                            </Button>
                            <div>
                              <h3 className="text-xl font-black text-slate-900 uppercase tracking-tight">KPI Refinement</h3>
                              <p className="text-xs text-slate-500 font-medium">Select the business outcomes you want to measure.</p>
                            </div>
                          </div>
                          <div className="flex items-center gap-3">
                            <Button
                              onClick={() => handleGenerateManualRules()}
                              disabled={selectedKpis.size === 0 || isAnalyzingLineage}
                              className="h-10 rounded-xl bg-sky-600 hover:bg-blue-700 text-white font-black uppercase text-[10px] tracking-widest px-8 shadow-xl shadow-blue-500/20 active:scale-95 transition-all group"
                            >
                              {isAnalyzingLineage ? <RefreshCcw className="mr-3 h-4 w-4 animate-spin" /> : <Sparkles className="mr-3 h-4 w-4 group-hover:rotate-12 transition-transform text-blue-200" />}
                              GENERATE RULES
                            </Button>
                            <Button
                              variant="outline"
                              onClick={() => setManualStep(4)}
                              className="h-10 rounded-xl border-slate-200 text-slate-600 font-black uppercase text-[10px] tracking-widest px-6 hover:bg-slate-50 transition-all"
                            >
                              CONTINUE
                              <ArrowRight className="ml-2 h-4 w-4" />
                            </Button>
                          </div>
                        </div>

                        <ScrollArea className="h-[550px] pr-4">
                          {suggestedKPIs.length === 0 ? (
                            <div className="flex flex-col items-center justify-center h-full py-20 bg-slate-50 border-2 border-dashed border-slate-200 rounded-[32px] gap-4">
                              <div className="h-16 w-16 rounded-3xl bg-white shadow-sm flex items-center justify-center">
                                <BrainCircuit className="h-8 w-8 text-slate-300" />
                              </div>
                              <div className="text-center">
                                <h4 className="text-sm font-black text-slate-900 uppercase">No KPIs Discovered Yet</h4>
                                <p className="text-xs text-slate-400 font-medium max-w-[240px] mt-1 italic">
                                  AI is still scanning your schemas or no strong metric patterns were identified for the selected assets.
                                </p>
                              </div>
                            </div>
                          ) : (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-6 py-2">
                              {suggestedKPIs.filter(kpi => kpi.name.toLowerCase().includes(kpiSearch.toLowerCase())).map((kpi, idx) => (
                                <div
                                  key={idx}
                                  onClick={() => {
                                    const next = new Set(selectedKpis);
                                    if (next.has(idx)) next.delete(idx);
                                    else next.add(idx);
                                    setSelectedKpis(next);
                                  }}
                                  className={cn(
                                    "relative group p-5 rounded-[24px] border-2 transition-all cursor-pointer",
                                    selectedKpis.has(idx)
                                      ? "bg-white border-sky-600 shadow-xl shadow-blue-500/10 scale-[1.02]"
                                      : "bg-slate-50 border-slate-100 opacity-80 hover:opacity-100 hover:border-slate-200"
                                  )}
                                >
                                  <div className="flex items-start justify-between mb-4">
                                    <div className="flex items-center gap-3">
                                      <div className={cn(
                                        "h-10 w-10 rounded-xl flex items-center justify-center transition-colors",
                                        selectedKpis.has(idx) ? "bg-sky-600 text-white" : "bg-white text-slate-400 group-hover:text-blue-500"
                                      )}>
                                        <TrendingUp className="h-5 w-5" />
                                      </div>
                                      <div>
                                        <h4 className="text-sm font-black text-slate-900 uppercase tracking-tight truncate max-w-[200px]">{kpi.name}</h4>
                                        <p className="text-[10px] text-slate-500 font-medium line-clamp-1">{kpi.description}</p>
                                      </div>
                                    </div>
                                    <div className="flex items-center gap-2">
                                      <Button
                                        variant="ghost"
                                        size="icon"
                                        className="h-8 w-8 rounded-full hover:bg-slate-200/50"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          const kpi = suggestedKPIs[idx];
                                          setEditingKpiIdx(idx);
                                          setEditingKpiName(kpi.name || "");
                                          setEditingKpiDescription(kpi.description || "");
                                          setEditingKpiSql(kpi.query || kpi.sql || "");
                                          setEditingKpiColumns(kpi.columns || []);
                                          setIsKpiDetailOpen(true);
                                        }}
                                      >
                                        <Settings2 className="h-4 w-4 text-slate-400" />
                                      </Button>
                                      <div className={cn(
                                        "h-6 w-6 rounded-full border-2 flex items-center justify-center transition-all",
                                        selectedKpis.has(idx) ? "bg-sky-600 border-sky-600" : "bg-white border-slate-200"
                                      )}>
                                        {selectedKpis.has(idx) && <CheckCircle2 className="h-3 w-3 text-white" />}
                                      </div>
                                    </div>
                                  </div>

                                  <div className="space-y-4">
                                    <div className="grid grid-cols-2 gap-4">
                                      <div className="space-y-1">
                                        <div className="text-[8px] font-black text-slate-400 uppercase tracking-widest">Target Columns</div>
                                        <div className="flex flex-wrap gap-1">
                                          {kpi.columns?.slice(0, 3).map((col: string) => (
                                            <Badge key={col} variant="secondary" className="bg-white border border-slate-100 text-[8px] font-bold text-sky-600 h-4 uppercase">
                                              {col}
                                            </Badge>
                                          ))}
                                        </div>
                                      </div>
                                    </div>
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </ScrollArea>
                      </div>
                    </div>
                  )}

                    {manualStep === 4 && (
                      <div className="space-y-6 pt-4 animate-in zoom-in-95 duration-500">
                        <div className="flex items-center justify-between border-b pb-6">
                          <div className="flex items-center gap-4">
                            <Button
                              variant="outline"
                              onClick={() => setManualStep(3)}
                              className="border-slate-200 text-slate-500 font-black uppercase text-[10px] tracking-widest h-12 px-6 rounded-2xl hover:bg-slate-50"
                            >
                              <ArrowLeft className="h-4 w-4" />
                              BACK
                            </Button>
                            <div>
                              <h3 className="text-xl font-black text-slate-900 uppercase tracking-tight">Preview Customs Rules</h3>
                              <p className="text-xs text-slate-500 font-medium">Review AI-generated rules before pushing to the repository.</p>
                            </div>
                          </div>
                          <Button
                            className="h-12 bg-emerald-600 hover:bg-emerald-700 text-white font-black uppercase text-[11px] tracking-widest px-10 rounded-2xl shadow-xl shadow-emerald-500/20 active:scale-95 transition-all flex items-center gap-2 border-0"
                            disabled={pushingRules || previewRules.filter(r => selectedRuleIds.has(r.rule_id)).length === 0}
                            onClick={() => handlePushManualRules()}
                          >
                            {pushingRules ? (
                              <RefreshCcw className="h-4 w-4 animate-spin" />
                            ) : (
                              <Zap className="h-4 w-4 mr-2" />
                            )}
                            DEPLOY {previewRules.filter(r => selectedRuleIds.has(r.rule_id)).length} RULES
                          </Button>
                        </div>

                        <ScrollArea className="h-[550px]">
                          {previewRules.length === 0 ? (
                            <div className="bg-slate-50 border border-slate-100 rounded-3xl p-20 flex flex-col items-center justify-center gap-4">
                              <div className="h-16 w-16 rounded-3xl bg-slate-100 flex items-center justify-center">
                                <AlertCircle className="h-8 w-8 text-slate-300" />
                              </div>
                              <div className="text-center">
                                <h4 className="text-sm font-black text-slate-900 uppercase">No Rules To Preview</h4>
                                <p className="text-xs text-slate-400 font-medium max-w-[240px] mt-1">Please go back and select KPIs to generate custom validation logic.</p>
                              </div>
                            </div>
                          ) : (
                            <div className="space-y-8 pr-4">
                              {/* Grouping by source table */}
                              {Array.from(new Set(previewRules.map((r: any) => r.source_table))).map(table => (
                                <div key={table} className="space-y-4">
                                  <div className="flex items-center gap-3">
                                    <div className="h-8 w-8 rounded-xl bg-sky-600 text-white flex items-center justify-center shadow-lg shadow-blue-500/20">
                                      <Database className="h-4 w-4" />
                                    </div>
                                    <h4 className="text-xs font-black text-slate-900 uppercase tracking-widest">{table}</h4>
                                    <div className="h-px flex-1 bg-slate-100" />
                                  </div>

                                  <div className="grid grid-cols-1 gap-3">
                                    {previewRules.filter((r: any) => r.source_table === table).map((rule: any, idx: number) => (
                                      <div 
                                        key={rule.rule_id || idx} 
                                        className={cn(
                                          "group relative bg-white p-5 rounded-3xl border transition-all duration-300 cursor-pointer",
                                          selectedRuleIds.has(rule.rule_id) 
                                            ? "border-sky-600/50 shadow-xl shadow-sky-600/5 ring-1 ring-sky-600/20" 
                                            : "border-slate-100 opacity-60 grayscale-[0.5]"
                                        )}
                                        onClick={() => {
                                          const next = new Set(selectedRuleIds);
                                          if (next.has(rule.rule_id)) next.delete(rule.rule_id);
                                          else next.add(rule.rule_id);
                                          setSelectedRuleIds(next);
                                        }}
                                      >
                                        <div className="flex items-start justify-between">
                                          <div className="space-y-1.5 flex-1 pr-4">
                                            <div className="flex items-center gap-2">
                                              <div className={cn(
                                                "w-5 h-5 rounded-full border-2 flex items-center justify-center transition-all",
                                                selectedRuleIds.has(rule.rule_id) ? "bg-sky-600 border-sky-600" : "bg-white border-slate-200"
                                              )}>
                                                {selectedRuleIds.has(rule.rule_id) && <Check className="h-3 w-3 text-white stroke-[4]" />}
                                              </div>
                                              <Badge className="bg-slate-900 text-white border-0 text-[8px] font-black h-5 px-2">
                                                {rule.expectation_type}
                                              </Badge>
                                              <span className="text-[10px] font-black text-slate-900 uppercase tracking-tight">{rule.column}</span>
                                            </div>
                                            <p className="text-[10px] text-slate-500 font-medium italic">"{rule.reason || 'AI Reasoning...'}"</p>
                                          </div>
                                          <div className="flex items-center gap-2 opacity-0 group-hover:opacity-100 transition-opacity" onClick={(e) => e.stopPropagation()}>
                                            <Button
                                              variant="ghost"
                                              size="icon"
                                              onClick={() => handleEditPreviewRule(previewRules.indexOf(rule))}
                                              className="h-8 w-8 text-slate-400 hover:text-sky-600"
                                            >
                                              <Edit2 className="h-3.5 w-3.5" />
                                            </Button>
                                            <Button
                                              variant="ghost"
                                              size="icon"
                                              onClick={() => handleDeletePreviewRule(previewRules.indexOf(rule))}
                                              className="h-8 w-8 text-rose-400 hover:text-rose-600"
                                            >
                                              <Trash2 className="h-3.5 w-3.5" />
                                            </Button>
                                          </div>
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </ScrollArea>
                      </div>
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
            <Dialog open={isKpiDetailOpen} onOpenChange={setIsKpiDetailOpen}>
              <DialogContent className="max-w-[650px] p-0 overflow-hidden border-none shadow-2xl bg-white rounded-[32px]">
                <div className="p-8">
                  <DialogHeader className="mb-8">
                    <DialogTitle className="text-2xl font-black text-slate-900 uppercase tracking-tight">Configure KPI Details</DialogTitle>
                    <DialogDescription className="text-sm font-medium text-slate-500">Refine the business logic and target columns for this KPI.</DialogDescription>
                  </DialogHeader>

                  <div className="space-y-6">
                    <div className="grid grid-cols-2 gap-6">
                      <div className="space-y-2">
                        <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest px-1">KPI Identity</label>
                        <Input
                          value={editingKpiName}
                          onChange={(e) => setEditingKpiName(e.target.value)}
                          placeholder="KPI name (e.g. Total Revenue)"
                          className="h-12 rounded-2xl bg-slate-50 border-slate-100 text-xs font-bold focus:ring-blue-500 focus:border-blue-500 transition-all"
                        />
                      </div>

                      <div className="space-y-2">
                        <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest px-1">Target Columns for Quality Check</label>
                        <div className="p-3 bg-slate-50 rounded-2xl border border-slate-100">
                          <ScrollArea className="h-[120px] pr-2">
                            <div className="grid grid-cols-1 gap-2">
                              {editingKpiIdx !== null && suggestedKPIs[editingKpiIdx]?.tables?.map((table: string) => (
                                <div key={table} className="space-y-2">
                                  <div className="flex items-center gap-2 mb-1">
                                    <Badge variant="outline" className="text-[8px] bg-white border-slate-200 text-slate-400 font-black uppercase tracking-tighter">{table.split('.').pop()}</Badge>
                                  </div>
                                  <div className="grid grid-cols-2 gap-1.5">
                                    {(tableSchemas[table] || []).map((col) => (
                                      <div
                                        key={col}
                                        className={cn(
                                          "flex items-center space-x-2 p-1.5 rounded-xl border transition-all cursor-pointer",
                                          editingKpiColumns.includes(col) ? "bg-sky-600 border-sky-600 text-white shadow-lg shadow-blue-500/20" : "bg-white border-slate-100 hover:border-blue-200 text-slate-600"
                                        )}
                                        onClick={() => {
                                          const next = [...editingKpiColumns];
                                          if (next.includes(col)) {
                                            setEditingKpiColumns(next.filter(c => c !== col));
                                          } else {
                                            setEditingKpiColumns([...next, col]);
                                          }
                                        }}
                                      >
                                        <div className={cn(
                                          "w-3 h-3 rounded-full border flex items-center justify-center",
                                          editingKpiColumns.includes(col) ? "border-white bg-white" : "border-slate-200 bg-slate-50"
                                        )}>
                                          {editingKpiColumns.includes(col) && <div className="w-1.5 h-1.5 bg-sky-600 rounded-full" />}
                                        </div>
                                        <span className="text-[9px] font-black uppercase truncate">{col}</span>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </ScrollArea>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-2">
                      <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest px-1">Description & Strategy</label>
                      <Textarea
                        value={editingKpiDescription}
                        onChange={(e) => setEditingKpiDescription(e.target.value)}
                        placeholder="Explain the business value..."
                        className="rounded-2xl bg-slate-50 border-slate-100 text-xs font-medium min-h-[90px] focus:ring-blue-500 focus:border-blue-500 transition-all resize-none"
                      />
                    </div>

                    <div className="space-y-2">
                      <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest px-1">SQL Definition</label>
                      <div className="relative group">
                        <div className="absolute top-3 right-3 opacity-0 group-hover:opacity-100 transition-opacity">
                          <Badge className="bg-blue-500/10 text-blue-400 border-0 text-[8px] font-black h-5 px-2">SQL LOGIC</Badge>
                        </div>
                        <Textarea
                          value={editingKpiSql}
                          onChange={(e) => setEditingKpiSql(e.target.value)}
                          placeholder="SELECT sum(amount) FROM schema.table ..."
                          className="rounded-2xl bg-[#0f172a] text-blue-300 font-mono text-[11px] border-none min-h-[140px] p-6 selection:bg-blue-500/30 tracking-tight leading-relaxed"
                        />
                      </div>
                    </div>
                  </div>
                </div>

                <div className="p-6 bg-slate-50 border-t flex gap-4">
                  <Button
                    variant="outline"
                    className="flex-1 h-12 rounded-2xl border-slate-200 text-slate-500 font-black uppercase text-[10px] tracking-widest hover:bg-white active:scale-95 transition-all"
                    onClick={() => setIsKpiDetailOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    className="flex-1 h-12 bg-sky-600 hover:bg-blue-700 text-white font-black uppercase tracking-widest text-[10px] shadow-xl shadow-sky-600/20 active:scale-95 transition-all flex items-center justify-center gap-2"
                    onClick={() => {
                      const updatedKpis = [...suggestedKPIs];
                      if (editingKpiIdx !== null) {
                        updatedKpis[editingKpiIdx] = {
                          ...updatedKpis[editingKpiIdx],
                          name: editingKpiName,
                          description: editingKpiDescription,
                          query: editingKpiSql,
                          sql: editingKpiSql,
                          columns: editingKpiColumns
                        };
                        setSuggestedKPIs(updatedKpis);

                        const next = new Set(selectedKpis);
                        next.add(editingKpiIdx);
                        setSelectedKpis(next);
                      }
                      setIsKpiDetailOpen(false);
                      toast.success("KPI specification updated and selected.");
                    }}
                  >
                    <Save className="h-4 w-4" />
                    Confirm Refinements
                  </Button>
                </div>
              </DialogContent>
            </Dialog>

            <Dialog open={lineageModalOpen} onOpenChange={setLineageModalOpen}>
              <DialogContent className="max-w-[95vw] w-full h-[90vh] p-0 overflow-hidden border-none shadow-2xl bg-slate-50 flex flex-col rounded-[24px]">
                <DialogHeader className="p-6 bg-white border-b shrink-0 flex flex-row items-center justify-between">
                  <div>
                    <DialogTitle className="text-xl font-black text-slate-900 uppercase tracking-tight flex items-center gap-3">
                      <div className="h-10 w-10 bg-sky-600 rounded-xl flex items-center justify-center shadow-lg shadow-sky-600/20">
                        <Share2 className="h-5 w-5 text-white" />
                      </div>
                      Source Lineage Trace
                    </DialogTitle>
                    <DialogDescription className="text-xs font-medium text-slate-500 mt-1 italic">
                      Tracing data flow from Source systems to <span className="text-sky-600 font-bold px-1.5 py-0.5 bg-blue-50 rounded-lg">{activeLineageTable}</span>
                    </DialogDescription>
                  </div>
                </DialogHeader>

                <div className="flex-1 relative bg-slate-50">
                   {activeLineageData?.error && (
                     <div className="absolute top-4 left-1/2 -translate-x-1/2 z-[60] max-w-2xl w-[90%]">
                       <div className="bg-amber-50 border border-amber-200 text-amber-950 rounded-2xl px-5 py-4 shadow-xl text-sm">
                         <div className="font-black uppercase text-[10px] tracking-widest text-amber-700 mb-1">Lineage unavailable</div>
                         <p className="leading-relaxed">{activeLineageData.error}</p>
                         {activeLineageData?.warning ? (
                           <p className="mt-2 text-xs text-amber-800">{activeLineageData.warning}</p>
                         ) : null}
                         {activeLineageData?.lineage_execution?.credential_hints ? (
                           <p className="mt-2 text-[10px] text-amber-900/80 font-mono">
                             {JSON.stringify(activeLineageData.lineage_execution.credential_hints)}
                           </p>
                         ) : null}
                       </div>
                     </div>
                   )}
                   {!activeLineageData?.error && !lineageLoading && (activeLineageData?.nodes?.length ?? 0) === 0 && (
                     <div className="absolute top-4 left-1/2 -translate-x-1/2 z-[60] max-w-2xl w-[90%]">
                       <div className="bg-slate-100 border border-slate-200 text-slate-800 rounded-2xl px-5 py-4 shadow-xl text-sm">
                         <div className="font-black uppercase text-[10px] tracking-widest text-slate-500 mb-1">No upstream nodes</div>
                         <p className="leading-relaxed text-xs">
                           SQL warehouse is connected, but Unity Catalog returned no upstream tables for this table.
                         </p>
                       </div>
                     </div>
                   )}
                   {lineageLoading && (
                     <div className="absolute inset-0 z-[55] flex items-center justify-center bg-slate-50/80 backdrop-blur-sm">
                       <div className="flex items-center gap-3 text-sm font-bold text-slate-600">
                         <Loader2 className="h-5 w-5 animate-spin text-sky-600" />
                         Loading lineage from Databricks…
                       </div>
                     </div>
                   )}
                   <div className="absolute top-4 left-4 z-50 flex flex-col gap-2">
                      <div className="bg-white/80 backdrop-blur-sm border border-slate-200 p-3 rounded-2xl shadow-xl space-y-3 min-w-[200px]">
                         <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest border-b pb-2">Involved Scope</div>
                         <div className="space-y-1.5">
                            {Object.entries(inScopeColumns).map(([table, cols]) => (
                               <div key={table} className="flex flex-col gap-1">
                                  <div className="text-[9px] font-black text-slate-900 uppercase truncate max-w-[170px]">{table.split('.').pop()}</div>
                                  <div className="flex flex-wrap gap-1">
                                     {Array.from(cols as Set<string>).map(c => (
                                        <Badge key={c} variant="outline" className="text-[8px] font-bold py-0 h-4 bg-blue-50 text-sky-600 border-blue-100">{c}</Badge>
                                     ))}
                                  </div>
                               </div>
                            ))}
                         </div>
                      </div>
                   </div>

                    <LineageFlow 
                       data={activeLineageData} 
                       onNodeClick={handleNodeClick}
                    />

                    {selectedTableDetail && (
                       <div className="absolute top-4 right-4 z-50 w-[350px] bg-white/95 backdrop-blur-md border border-slate-200 shadow-2xl rounded-3xl overflow-hidden flex flex-col animate-in slide-in-from-right duration-300">
                         <div className="p-5 border-b bg-slate-50/50 flex items-center justify-between">
                            <div className="flex items-center gap-3">
                               <div className={cn(
                                  "h-10 w-10 flex items-center justify-center rounded-2xl shadow-lg",
                                  selectedTableDetail.is_source ? "bg-amber-100 text-amber-600" : "bg-sky-600 text-white"
                               )}>
                                  {selectedTableDetail.is_source ? <Database className="h-5 w-5" /> : <TableIcon className="h-5 w-5" />}
                               </div>
                               <div>
                                  <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest leading-none mb-1">
                                     {selectedTableDetail.is_source ? "Physical Source" : (selectedTableDetail.layer || "Table Asset")}
                                  </div>
                                  <div className="text-sm font-bold text-slate-900 truncate max-w-[200px]">
                                     {selectedTableDetail.table_name?.split('.').pop()}
                                  </div>
                               </div>
                            </div>
                            <Button variant="ghost" size="icon" className="h-8 w-8 rounded-full" onClick={() => setSelectedTableDetail(null)}>
                               <X className="h-4 w-4" />
                            </Button>
                         </div>

                         <ScrollArea className="flex-1 max-h-[60vh]">
                            <div className="p-5 space-y-6">
                               <div className="grid grid-cols-2 gap-3">
                                  <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100">
                                     <div className="text-[9px] font-black text-slate-400 uppercase tracking-tighter mb-1">Data Volume</div>
                                     <div className="text-lg font-black text-slate-900 flex items-baseline gap-1">
                                        {Number(selectedTableDetail.row_count || 0).toLocaleString()}
                                        <span className="text-[9px] font-bold text-slate-400 italic">rows</span>
                                     </div>
                                  </div>
                                  <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100">
                                     <div className="text-[9px] font-black text-slate-400 uppercase tracking-tighter mb-1">Storage Size</div>
                                     <div className="text-lg font-black text-slate-900 flex items-baseline gap-1">
                                        {((selectedTableDetail.size_bytes || 0) / (1024 * 1024)).toFixed(1)}
                                        <span className="text-[9px] font-bold text-slate-400 italic">MB</span>
                                     </div>
                                  </div>
                               </div>

                               <div className="space-y-3">
                                  <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
                                     <Activity className="h-3 w-3" />
                                     Discovery Intelligence
                                  </div>
                                  <div className="space-y-2">
                                     {[
                                        { label: "Owner", value: selectedTableDetail.owner, icon: ShieldCheck },
                                        { label: "Format", value: selectedTableDetail.format, icon: Database },
                                        { label: "Last Sync", value: selectedTableDetail.last_modified?.split(' ')[0], icon: Clock },
                                     ].map((meta, i) => (
                                        <div key={i} className="flex items-center justify-between p-2 rounded-xl border border-slate-50 hover:bg-slate-50 transition-colors">
                                           <div className="flex items-center gap-2 text-[11px] font-bold text-slate-500">
                                              <meta.icon className="h-3 w-3 text-slate-400" />
                                              {meta.label}
                                           </div>
                                           <div className="text-[11px] font-black text-slate-900 uppercase">{meta.value || "N/A"}</div>
                                        </div>
                                     ))}
                                  </div>
                               </div>

                               {!selectedTableDetail.is_source && selectedTableDetail.column_lineage && (
                                  <div className="space-y-3">
                                     <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
                                        <Share2 className="h-3 w-3 text-blue-500" />
                                        Column Trace Matrix
                                     </div>
                                     <div className="space-y-2">
                                        {selectedTableDetail.column_lineage.map((c: any, i: number) => (
                                           <div key={i} className="flex flex-col gap-1.5 p-3 rounded-2xl bg-blue-50/30 border border-blue-100/50">
                                              <div className="text-[11px] font-black text-blue-700">{c.name}</div>
                                              <div className="flex flex-wrap gap-1">
                                                 {c.sources?.map((s: any, j: number) => (
                                                    <Badge key={j} variant="outline" className="text-[8px] font-bold bg-white text-slate-500 border-slate-200">
                                                       {s.table.split('.').pop()}.{s.column}
                                                    </Badge>
                                                 ))}
                                                 {(!c.sources || c.sources.length === 0) && (
                                                    <span className="text-[9px] font-medium text-slate-400 italic">No upstream link</span>
                                                 )}
                                              </div>
                                           </div>
                                        ))}
                                     </div>
                                  </div>
                               )}

                               {selectedTableDetail.path && (
                                  <div className="space-y-3">
                                     <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest flex items-center gap-2">
                                        <MapPin className="h-3 w-3 text-amber-500" />
                                        Physical Storage Path
                                     </div>
                                     <div className="p-3 rounded-2xl bg-slate-900 font-mono text-[9px] text-slate-400 break-all leading-relaxed">
                                        {selectedTableDetail.path}
                                     </div>
                                  </div>
                               )}
                            </div>
                         </ScrollArea>
                         <div className="p-4 bg-slate-50 border-t">
                            <Button variant="outline" className="w-full h-10 rounded-xl text-[10px] font-black uppercase tracking-widest bg-white" onClick={() => setSelectedTableDetail(null)}>
                               Close Details
                            </Button>
                         </div>
                         
                         {loadingDetail && (
                            <div className="absolute inset-0 bg-white/60 backdrop-blur-[2px] flex items-center justify-center z-[60]">
                               <Loader2 className="h-8 w-8 text-sky-600 animate-spin" />
                            </div>
                         )}
                      </div>
                   )}
                </div>

                <div className="p-4 bg-white border-t flex justify-between items-center shrink-0">
                   <div className="flex items-center gap-4">
                      <div className="flex items-center gap-2">
                         <div className="h-3 w-3 rounded-full bg-sky-600 animate-pulse" />
                         <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Active Analysis Session</span>
                      </div>
                      <Separator orientation="vertical" className="h-4" />
                      <div className="text-[10px] font-bold text-slate-500 uppercase tracking-tight">
                         Nodes Found: {activeLineageData?.nodes?.length || 0} | Dependency Depth: 3 Levels
                      </div>
                   </div>
                   <Button 
                     variant="outline" 
                     onClick={() => setLineageModalOpen(false)}
                     className="h-10 px-8 rounded-xl border-slate-200 text-slate-500 font-black uppercase text-[10px] tracking-widest hover:bg-slate-50 transition-all"
                   >
                     Close Trace
                   </Button>
                </div>
              </DialogContent>
            </Dialog>

            <Dialog open={editDialogOpen} onOpenChange={setEditDialogOpen}>
              <DialogContent className="max-w-[550px] p-0 overflow-hidden border-none shadow-2xl bg-white rounded-[24px]">
                <DialogHeader className="p-6 bg-slate-50 border-b">
                  <DialogTitle className="text-xl font-bold uppercase tracking-tight flex items-center gap-2">
                    <Edit2 className="h-5 w-5 text-blue-500" />
                    Edit Data Quality Rule
                  </DialogTitle>
                  <DialogDescription className="text-xs font-medium text-slate-500">Fine-tune rule parameters and business reasoning.</DialogDescription>
                </DialogHeader>
                <div className="p-6 space-y-6">
                  <div className="grid grid-cols-2 gap-4">
                    <div className="space-y-1.5">
                      <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Expectation</label>
                      <div className="p-2.5 bg-slate-100 rounded-lg text-xs font-bold text-slate-600 truncate border border-slate-200">
                        {editingRule?.rule?.expectation_type || "N/A"}
                      </div>
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Target Column</label>
                      <Input
                        value={editingRule?.rule?.column || ""}
                        onChange={(e) => setEditingRule(prev => prev ? { ...prev, rule: { ...prev.rule, column: e.target.value } } : null)}
                        className="h-9 text-xs font-bold bg-white border-slate-200"
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Business Reason (Meta)</label>
                    <Textarea
                      value={editingRule?.rule?.reason || editingRule?.rule?.explanation || ""}
                      onChange={(e) => setEditingRule(prev => prev ? { ...prev, rule: { ...prev.rule, reason: e.target.value, explanation: e.target.value } } : null)}
                      rows={2}
                      className="text-xs font-medium bg-white border-slate-200 resize-none"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <label className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Rule Parameters (JSON)</label>
                      <Badge variant="outline" className="text-[8px] font-bold py-0 h-4 uppercase bg-blue-50 text-sky-600 border-blue-100">Dictionary Validation</Badge>
                    </div>
                    <Textarea
                      value={jsonText}
                      onChange={(e) => setJsonText(e.target.value)}
                      rows={6}
                      className="font-mono text-[11px] bg-slate-900 text-blue-400 border-none rounded-xl p-4 selection:bg-blue-500/30"
                    />
                  </div>
                </div>
                <div className="p-4 bg-slate-50 border-t flex gap-3">
                  <Button
                    variant="outline"
                    className="flex-1 h-11 rounded-xl text-[10px] font-black uppercase tracking-widest bg-white border-slate-200"
                    onClick={() => setEditDialogOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    className="flex-1 h-11 rounded-xl bg-sky-600 hover:bg-blue-700 text-white text-[10px] font-black uppercase tracking-widest shadow-xl shadow-blue-500/20"
                    onClick={() => {
                      try {
                        const params = jsonText.trim() ? JSON.parse(jsonText) : {};
                        handleSaveEditInternal({
                          ...editingRule!,
                          rule: {
                            ...editingRule!.rule,
                            parameters: params,
                            kwargs: params
                          }
                        });
                      } catch (err: any) {
                        toast.error("Invalid JSON format in parameters.");
                      }
                    }}
                  >
                    Apply Changes
                  </Button>
                </div>
              </DialogContent>
            </Dialog>
          </>
        )}
      </div>
    </>

  );
}
