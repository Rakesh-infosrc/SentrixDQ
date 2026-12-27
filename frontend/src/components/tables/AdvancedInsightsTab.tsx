import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  GitBranch,
  Layers,
  Loader2,
  PlusCircle,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { toast } from "@/hooks/use-toast";
import { addSuggestedRulesToTable } from "@/features/suggest-rules/api-suggest-rules";
import {
  captureTableSchemaBaseline,
  checkOrSaveTableFreshness,
  getTableAdvancedInsights,
} from "@/lib/api-insights";

interface AdvancedInsightsTabProps {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  columns: string[];
  onRulesAdded?: () => void;
}

const riskBadgeClass = (level: string): string => {
  switch (level) {
    case "CRITICAL":
    case "STALE":
      return "bg-red-50 text-red-700 border-red-200";
    case "HIGH":
    case "WARNING":
    case "DEGRADING":
      return "bg-amber-50 text-amber-800 border-amber-200";
    case "MEDIUM":
      return "bg-sky-50 text-sky-700 border-sky-200";
    case "FRESH":
    case "LOW":
    case "IMPROVING":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
};

export function AdvancedInsightsTab({
  datasource,
  tableName,
  connectionId,
  columns,
  onRulesAdded,
}: AdvancedInsightsTabProps) {
  const qc = useQueryClient();
  const [maxAgeHoursInput, setMaxAgeHoursInput] = React.useState("24");
  const [tsColumnInput, setTsColumnInput] = React.useState("");

  const insightsQuery = useQuery({
    queryKey: ["table_advanced_insights", datasource, tableName, connectionId],
    queryFn: () =>
      getTableAdvancedInsights({
        datasource,
        tableName,
        connectionId,
      }),
    enabled: Boolean(tableName && datasource),
  });

  React.useEffect(() => {
    const f = insightsQuery.data?.freshness;
    if (f) {
      setMaxAgeHoursInput(String(f.max_age_hours ?? 24));
      if (f.timestamp_column) setTsColumnInput(f.timestamp_column);
    }
  }, [insightsQuery.data?.freshness]);

  const freshnessMut = useMutation({
    mutationFn: () =>
      checkOrSaveTableFreshness({
        datasource,
        tableName,
        connectionId,
        maxAgeHours: Math.max(0.1, Number(maxAgeHoursInput) || 24),
        timestampColumn: tsColumnInput.trim() || undefined,
        saveSla: true,
      }),
    onSuccess: (res) => {
      toast({
        title: `Freshness SLA updated (${res.status})`,
        description: res.message,
      });
      void qc.invalidateQueries({
        queryKey: ["table_advanced_insights", datasource, tableName, connectionId],
      });
    },
    onError: (err: unknown) =>
      toast({
        title: "Freshness check failed",
        description: err instanceof Error ? err.message : String(err),
        variant: "destructive",
      }),
  });

  const baselineMut = useMutation({
    mutationFn: () =>
      captureTableSchemaBaseline({
        datasource,
        tableName,
        connectionId,
      }),
    onSuccess: (res) => {
      toast({
        title: "Schema baseline locked",
        description: `Captured ${res.live_column_count} live column(s) as the drift baseline.`,
      });
      void qc.invalidateQueries({
        queryKey: ["table_advanced_insights", datasource, tableName, connectionId],
      });
    },
    onError: (err: unknown) =>
      toast({
        title: "Failed to lock schema baseline",
        description: err instanceof Error ? err.message : String(err),
        variant: "destructive",
      }),
  });

  const applyRulesMut = useMutation({
    mutationFn: () => {
      const rules = insightsQuery.data?.recommended_rules ?? [];
      if (rules.length === 0) throw new Error("No new recommended rules available.");
      return addSuggestedRulesToTable({
        datasource,
        tableName,
        connectionId,
        rules,
      });
    },
    onSuccess: (res) => {
      toast({
        title: "Recommended rules added",
        description: `Added ${res.count ?? 0} quality gate(s) to ${tableName}.`,
      });
      void qc.invalidateQueries({
        queryKey: ["table_advanced_insights", datasource, tableName, connectionId],
      });
      void qc.invalidateQueries({
        queryKey: ["table_rules", datasource, tableName, connectionId],
      });
      onRulesAdded?.();
    },
    onError: (err: unknown) =>
      toast({
        title: "Could not apply recommended rules",
        description: err instanceof Error ? err.message : String(err),
        variant: "destructive",
      }),
  });

  const data = insightsQuery.data;

  if (insightsQuery.isLoading) {
    return (
      <Card>
        <CardContent className="py-10 flex items-center justify-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Evaluating freshness, schema drift, trends &amp; lineage...
        </CardContent>
      </Card>
    );
  }

  if (insightsQuery.error || !data) {
    return (
      <Card>
        <CardContent className="py-6 space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <AlertTriangle className="h-4 w-4" /> Failed to load advanced insights.
          </div>
          <Button size="sm" variant="outline" onClick={() => void insightsQuery.refetch()}>
            <RefreshCw className="h-3.5 w-3.5 mr-1.5" /> Retry
          </Button>
        </CardContent>
      </Card>
    );
  }

  const { freshness, schema_drift: drift, trends, lineage, recommendations, recommended_rules } = data;

  return (
    <div className="space-y-4">
      {/* Top Risk Banner */}
      <Card>
        <CardHeader className="pb-3 flex flex-row items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-slate-700" />
              <CardTitle className="text-base">Emerging Quality Risk Assessment</CardTitle>
              <Badge variant="outline" className={riskBadgeClass(data.risk_level)}>
                {data.risk_level} RISK
              </Badge>
            </div>
            <CardDescription>
              Detects data staleness, schema breaking changes, statistical run anomalies, and downstream blast radius beyond pass/fail checks.
            </CardDescription>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => void insightsQuery.refetch()}
            disabled={insightsQuery.isFetching}
          >
            <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${insightsQuery.isFetching ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </CardHeader>
        <CardContent className="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-0">
          <div className="rounded-lg border bg-slate-50/70 p-3">
            <div className="text-[11px] font-semibold uppercase text-muted-foreground flex items-center gap-1">
              <Clock className="h-3.5 w-3.5" /> Freshness
            </div>
            <div className="mt-1 flex items-center gap-2">
              <Badge variant="outline" className={riskBadgeClass(freshness.status)}>
                {freshness.status}
              </Badge>
              <span className="text-xs font-medium text-slate-700">
                {freshness.age_hours != null ? `${freshness.age_hours}h ago` : "No timestamp"}
              </span>
            </div>
          </div>
          <div className="rounded-lg border bg-slate-50/70 p-3">
            <div className="text-[11px] font-semibold uppercase text-muted-foreground flex items-center gap-1">
              <Layers className="h-3.5 w-3.5" /> Schema Drift
            </div>
            <div className="mt-1 flex items-center gap-2">
              <Badge variant="outline" className={riskBadgeClass(drift.severity)}>
                {drift.has_drift ? drift.severity : "IN SYNC"}
              </Badge>
              <span className="text-xs font-medium text-slate-700">
                {drift.live_column_count} cols
              </span>
            </div>
          </div>
          <div className="rounded-lg border bg-slate-50/70 p-3">
            <div className="text-[11px] font-semibold uppercase text-muted-foreground flex items-center gap-1">
              <Activity className="h-3.5 w-3.5" /> Trend Velocity
            </div>
            <div className="mt-1 flex items-center gap-2">
              <Badge variant="outline" className={riskBadgeClass(trends.direction)}>
                {trends.direction}
              </Badge>
              <span className="text-xs font-medium text-slate-700">
                {trends.open_anomalies_count} anomaly(s)
              </span>
            </div>
          </div>
          <div className="rounded-lg border bg-slate-50/70 p-3">
            <div className="text-[11px] font-semibold uppercase text-muted-foreground flex items-center gap-1">
              <GitBranch className="h-3.5 w-3.5" /> Lineage Impact
            </div>
            <div className="mt-1 flex items-center gap-2">
              <Badge variant="outline" className={riskBadgeClass(lineage.impact_level)}>
                {lineage.impact_level}
              </Badge>
              <span className="text-xs font-medium text-slate-700">
                {lineage.downstream_count} downstream
              </span>
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {/* Freshness Monitor */}
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <Clock className="h-4 w-4 text-sky-600" /> Data Freshness SLA Monitor
              </span>
              <Badge variant="outline" className={riskBadgeClass(freshness.status)}>
                {freshness.status}
              </Badge>
            </CardTitle>
            <CardDescription>{freshness.message}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-2 rounded-md border bg-muted/20 p-2.5">
              <div>
                <span className="text-muted-foreground">Signal Source:</span>{" "}
                <span className="font-mono font-medium">{freshness.signal_source}</span>
              </div>
              <div>
                <span className="text-muted-foreground">Last Updated:</span>{" "}
                <span className="font-medium">
                  {freshness.last_updated_at ? new Date(freshness.last_updated_at).toLocaleString() : "—"}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-end">
              <div>
                <Label className="text-[11px]">Max Age SLA (hours)</Label>
                <Input
                  type="number"
                  step="0.5"
                  min="0.1"
                  className="h-8 text-xs mt-1"
                  value={maxAgeHoursInput}
                  onChange={(e) => setMaxAgeHoursInput(e.target.value)}
                />
              </div>
              <div>
                <Label className="text-[11px]">Timestamp Column (optional)</Label>
                <Input
                  className="h-8 text-xs mt-1"
                  placeholder={columns[0] || "auto-detect"}
                  value={tsColumnInput}
                  onChange={(e) => setTsColumnInput(e.target.value)}
                />
              </div>
              <Button
                size="sm"
                className="h-8"
                onClick={() => freshnessMut.mutate()}
                disabled={freshnessMut.isPending}
              >
                {freshnessMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : null}
                Save SLA &amp; Check
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Schema Drift Detector */}
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <Layers className="h-4 w-4 text-indigo-600" /> Schema Drift Detection
              </span>
              <Badge variant="outline" className={riskBadgeClass(drift.severity)}>
                {drift.has_drift ? `${drift.severity} DRIFT` : "NO DRIFT"}
              </Badge>
            </CardTitle>
            <CardDescription>
              Baseline source: <span className="font-mono">{drift.baseline_source}</span>
              {drift.baseline_captured_at ? ` · Locked ${new Date(drift.baseline_captured_at).toLocaleString()}` : ""}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-md border p-2">
                <div className="text-muted-foreground">Added</div>
                <div className="text-base font-bold text-emerald-700">+{drift.added_columns.length}</div>
              </div>
              <div className="rounded-md border p-2">
                <div className="text-muted-foreground">Removed</div>
                <div className="text-base font-bold text-red-700">-{drift.removed_columns.length}</div>
              </div>
              <div className="rounded-md border p-2">
                <div className="text-muted-foreground">Type Changes</div>
                <div className="text-base font-bold text-amber-700">{drift.type_changes.length}</div>
              </div>
            </div>

            {drift.impacted_rules.length > 0 && (
              <div className="rounded-md border border-red-200 bg-red-50/70 p-2.5 text-red-800 space-y-1">
                <div className="font-semibold">Impacted Rules ({drift.impacted_rules.length})</div>
                {drift.impacted_rules.map((r) => (
                  <div key={r.rule_id} className="text-[11px]">
                    • <span className="font-medium">{r.rule_name}</span> missing: {r.missing_columns.join(", ")}
                  </div>
                ))}
              </div>
            )}

            <div className="flex justify-end">
              <Button
                size="sm"
                variant="outline"
                onClick={() => baselineMut.mutate()}
                disabled={baselineMut.isPending}
              >
                {baselineMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" /> : <CheckCircle2 className="h-3.5 w-3.5 mr-1.5" />}
                Lock Current Schema as Baseline
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Trend & Metric Anomalies */}
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                {trends.direction === "DEGRADING" ? (
                  <TrendingDown className="h-4 w-4 text-red-600" />
                ) : (
                  <TrendingUp className="h-4 w-4 text-emerald-600" />
                )}
                Quality Trend &amp; Statistical Anomalies
              </span>
              <Badge variant="outline" className={riskBadgeClass(trends.direction)}>
                {trends.direction}
              </Badge>
            </CardTitle>
            <CardDescription>
              {trends.run_count} run(s) analyzed · 7d moving avg{" "}
              {trends.moving_avg_7d != null ? `${trends.moving_avg_7d}%` : "—"} · volatility σ={trends.volatility_stdev}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {trends.anomalies.length === 0 ? (
              <div className="rounded-md border border-dashed p-3 text-muted-foreground">
                No run-metric statistical anomalies detected across recent executions.
              </div>
            ) : (
              <div className="space-y-1.5 max-h-40 overflow-y-auto">
                {trends.anomalies.map((a, idx) => (
                  <div key={`${a.metric}-${idx}`} className="flex items-center justify-between rounded border px-2.5 py-1.5">
                    <div>
                      <span className="font-mono font-semibold">{a.metric}</span> = {a.value}
                      {a.z_score != null ? ` (z=${a.z_score.toFixed(2)})` : ""}
                    </div>
                    <Badge variant="outline" className={riskBadgeClass(a.severity)}>
                      {a.severity}
                    </Badge>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Lineage & Dependency Insights */}
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <GitBranch className="h-4 w-4 text-purple-600" /> Dependency &amp; Lineage Insights
              </span>
              <Badge variant="outline" className={riskBadgeClass(lineage.impact_level)}>
                Blast Radius: {lineage.blast_radius}
              </Badge>
            </CardTitle>
            <CardDescription>
              {lineage.upstream_count} upstream source(s) · {lineage.downstream_count} downstream consumer(s)
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div className="rounded-md border p-2.5">
                <div className="font-semibold text-muted-foreground mb-1">Upstream Sources</div>
                {lineage.upstream_tables.length === 0 ? (
                  <div className="text-muted-foreground">None discovered</div>
                ) : (
                  <ul className="space-y-0.5 font-mono text-[11px]">
                    {lineage.upstream_tables.slice(0, 6).map((t) => (
                      <li key={t} className="truncate">{t}</li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="rounded-md border p-2.5">
                <div className="font-semibold text-muted-foreground mb-1">Downstream Consumers</div>
                {lineage.downstream_tables.length === 0 ? (
                  <div className="text-muted-foreground">None discovered</div>
                ) : (
                  <ul className="space-y-0.5 font-mono text-[11px]">
                    {lineage.downstream_tables.slice(0, 6).map((t) => (
                      <li key={t} className="truncate">{t}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
            {lineage.note && (
              <div className="text-[11px] text-muted-foreground">Note: {lineage.note}</div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recommendations & Auto-Generated Quality Gates */}
      <Card>
        <CardHeader className="pb-2 flex flex-row items-center justify-between gap-4">
          <div>
            <CardTitle className="text-sm flex items-center gap-1.5">
              <Sparkles className="h-4 w-4 text-amber-500" /> Advanced Quality Recommendations
            </CardTitle>
            <CardDescription>
              Prioritized actions and non-duplicate candidate rules synthesized from freshness, drift, trends, and schema profile.
            </CardDescription>
          </div>
          {recommended_rules.length > 0 && (
            <Button
              size="sm"
              onClick={() => applyRulesMut.mutate()}
              disabled={applyRulesMut.isPending}
            >
              {applyRulesMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />
              ) : (
                <PlusCircle className="h-3.5 w-3.5 mr-1.5" />
              )}
              Add {recommended_rules.length} Recommended Rule(s)
            </Button>
          )}
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          {recommendations.length === 0 ? (
            <div className="rounded-md border border-dashed p-3 text-muted-foreground">
              No emerging risks flagged at this time.
            </div>
          ) : (
            <div className="space-y-2">
              {recommendations.map((rec) => (
                <div key={rec.id} className="rounded-lg border p-3 flex items-start justify-between gap-3">
                  <div className="space-y-0.5">
                    <div className="font-semibold text-slate-900">{rec.title}</div>
                    <div className="text-muted-foreground">{rec.detail}</div>
                    <div className="text-slate-700 font-medium">Action: {rec.action}</div>
                  </div>
                  <Badge variant="outline" className={riskBadgeClass(rec.priority)}>
                    {rec.priority}
                  </Badge>
                </div>
              ))}
            </div>
          )}

          {recommended_rules.length > 0 && (
            <div className="pt-2 space-y-1.5">
              <div className="text-[11px] font-semibold uppercase text-muted-foreground">
                Ready-to-Apply Recommended Rules ({recommended_rules.length})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {recommended_rules.map((r, idx) => (
                  <div key={`${r.rule_id || idx}`} className="rounded border bg-slate-50/60 px-2.5 py-2">
                    <div className="font-medium text-slate-900">{r.rule_name || r.expectation_type}</div>
                    <div className="text-[11px] font-mono text-muted-foreground">{r.expectation_type}</div>
                    {r.reason && <div className="text-[11px] text-slate-600 mt-0.5">{r.reason}</div>}
                  </div>
                ))}
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
