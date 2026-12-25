import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Separator } from "@/components/ui/separator";
import { Play, Edit, Trash2, FlaskConical, CheckCircle, AlertTriangle, AlertCircle, XCircle, Clock, Calendar, Ban, Search, Sliders } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AnomalyRule, AnomalyObservation, AnomalyStatus } from "@/lib/api-anomalies";
import { ObservationChart } from "./ObservationChart";
import { ObservationsTable } from "./ObservationsTable";
import { TrainingDataSection } from "./TrainingDataSection";

interface AnomalyRuleDetailsProps {
  rule: AnomalyRule | null;
  latestObservation: AnomalyObservation | null;
  observations: Array<{
    ts: string;
    observed_value: number;
    status: AnomalyStatus;
    is_in_training_set: boolean;
    deviation_pct?: number | null;
    reason_code?: string | null;
    threshold_low?: number | null;
    threshold_high?: number | null;
  }>;
  isLoading: boolean;
  onRunNow: () => void;
  onTest: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onObservationClick: (obs: AnomalyObservation) => void;
  trendDays?: 7 | 21 | 30 | 90;
  onTrendDaysChange?: (days: 7 | 21 | 30 | 90) => void;
}

const statusColors: Record<AnomalyStatus, string> = {
  OK: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
  WARN: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
  ALERT: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  SUPPRESSED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
  ERROR: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20 border-dashed",
  SKIPPED: "bg-slate-500/10 text-slate-700 dark:text-slate-400 border-slate-500/20",
};

const statusIcons: Record<AnomalyStatus, React.ReactNode> = {
  OK: <CheckCircle className="h-4 w-4" />,
  WARN: <AlertTriangle className="h-4 w-4" />,
  ALERT: <AlertCircle className="h-4 w-4" />,
  SUPPRESSED: <Clock className="h-4 w-4" />,
  ERROR: <XCircle className="h-4 w-4" />,
  SKIPPED: <Ban className="h-4 w-4" />,
};

export function AnomalyRuleDetails({
  rule,
  latestObservation,
  observations,
  isLoading,
  onRunNow,
  onTest,
  onEdit,
  onDelete,
  onObservationClick,
  trendDays = 7,
  onTrendDaysChange,
}: AnomalyRuleDetailsProps) {
  if (!rule) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        Select an anomaly rule to view details
      </div>
    );
  }

  const status = latestObservation?.status || "OK";
  const deviationPct = latestObservation?.deviation_pct;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <ScrollArea className="flex-1">
        <div className="p-4 space-y-4">
          {/* Summary Cards */}
          <div className="grid grid-cols-2 gap-3">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-medium text-muted-foreground">Latest Status</CardTitle>
              </CardHeader>
              <CardContent>
                <Badge variant="outline" className={cn("text-sm", statusColors[status])}>
                  <span className="mr-1.5">{statusIcons[status]}</span>
                  {status}
                </Badge>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-medium text-muted-foreground">Latest Value</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="text-lg font-semibold tabular-nums">
                  {latestObservation ? (latestObservation.observed_value ?? 0).toFixed(2) : "N/A"}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-medium text-muted-foreground">
                  {rule.threshold_mode === "AUTO" ? "Expected Value" : "Target Mean"}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="text-lg font-semibold tabular-nums">
                  {latestObservation?.expected_value !== undefined && latestObservation?.expected_value !== null
                    ? (latestObservation.expected_value ?? 0).toFixed(2)
                    : (rule.threshold_mode === "AUTO"
                      ? "N/A"
                      : (((rule.manual_min ?? 0) + (rule.manual_max ?? 0)) / 2).toFixed(2))
                  }
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-medium text-muted-foreground">
                  {rule.threshold_mode === "AUTO" ? "Learned Range" : "Manual Range"}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="text-sm font-medium tabular-nums">
                  {latestObservation?.threshold_low !== undefined && latestObservation?.threshold_low !== null
                    ? `${(latestObservation.threshold_low ?? 0).toFixed(2)} - ${(latestObservation.threshold_high ?? 0).toFixed(2)}`
                    : (rule.threshold_mode === "AUTO"
                      ? (rule.last_threshold_low !== null && rule.last_threshold_high !== null
                        ? `${(rule.last_threshold_low ?? 0).toFixed(2)} - ${(rule.last_threshold_high ?? 0).toFixed(2)}`
                        : "Training...")
                      : `${rule.manual_min ?? 0} - ${rule.manual_max ?? 0}`)
                  }
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-medium text-muted-foreground">
                  {deviationPct !== null && deviationPct !== undefined ? "Deviation %" : "Last Run"}
                </CardTitle>
              </CardHeader>
              <CardContent>
                {deviationPct !== null && deviationPct !== undefined ? (
                  <div className={cn("text-sm font-medium tabular-nums", deviationPct > 0 && "text-red-600 dark:text-red-400")}>
                    {deviationPct > 0 ? "+" : ""}
                    {deviationPct.toFixed(1)}%
                  </div>
                ) : latestObservation ? (
                  <div className="text-xs text-muted-foreground">
                    {new Date(latestObservation.execution_ts).toLocaleString(undefined, {
                      month: "short",
                      day: "numeric",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </div>
                ) : (
                  <div className="text-xs text-muted-foreground">N/A</div>
                )}
              </CardContent>
            </Card>
          </div>

          {status === "ERROR" && latestObservation && (
            <Card className="border-red-500/50 bg-red-50 dark:bg-red-950/20">
              <CardHeader className="pb-2">
                <div className="flex items-center gap-2">
                  <XCircle className="h-4 w-4 text-red-600 dark:text-red-400" />
                  <CardTitle className="text-sm font-semibold text-red-700 dark:text-red-400">Execution Failed</CardTitle>
                </div>
              </CardHeader>
              <CardContent className="space-y-2">
                <p className="text-xs text-red-800 dark:text-red-300">
                  The last execution failed with reason: <span className="font-bold underline underline-offset-2">{latestObservation.reason_code}</span>.
                </p>
                {(latestObservation.details_json as any)?.error && (
                  <div className="max-h-[100px] overflow-hidden relative">
                    <pre className="text-[10px] font-mono text-red-700 dark:text-red-300 bg-white/40 dark:bg-black/20 p-2 rounded border border-red-200/50 truncate">
                      {(latestObservation.details_json as any).error}
                    </pre>
                    <div className="absolute bottom-0 left-0 right-0 h-4 bg-gradient-to-t from-red-50 dark:from-red-950/20 to-transparent" />
                  </div>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 text-[10px] text-red-700 hover:text-red-800 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/40 p-0"
                  onClick={() => onObservationClick(latestObservation)}
                >
                  View full error details →
                </Button>
              </CardContent>
            </Card>
          )}

          {/* Collapsible Sections */}
          <Accordion type="multiple" defaultValue={status !== "OK" ? ["recommendation", "trend"] : ["trend"]} className="space-y-2">
            {/* Trend Chart */}
            <AccordionItem value="trend" className="border rounded-lg">
              <div className="flex items-center justify-between px-4 py-1">
                <AccordionTrigger className="py-3 text-sm font-medium flex-1 hover:no-underline">
                  <div className="flex items-center gap-2">
                    <Calendar className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>Trend</span>
                  </div>
                </AccordionTrigger>
                {/* Time Range Filter Buttons */}
                <div className="flex items-center gap-0.5 ml-3">
                  {([7, 21, 30] as const).map((d) => (
                    <button
                      key={d}
                      onClick={(e) => { e.stopPropagation(); onTrendDaysChange?.(d === 21 ? 21 : d); }}
                      className={cn(
                        "px-2.5 py-1 text-[11px] font-medium rounded-md transition-colors",
                        trendDays === d
                          ? "bg-primary text-primary-foreground shadow-sm"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground"
                      )}
                    >
                      {d === 7 ? "7d" : d === 21 ? "3w" : "30d"}
                    </button>
                  ))}
                </div>
              </div>
              <AccordionContent className="px-4 pb-4">
                {isLoading ? (
                  <Skeleton className="h-[200px] w-full" />
                ) : observations.length > 0 ? (
                  <ObservationChart
                    data={observations}
                    onPointClick={(point) => {
                      // Create a synthetic observation from the point data
                      // In a real scenario, you might want to fetch full details from API
                      const syntheticObs: AnomalyObservation = {
                        observation_id: `chart-${point.ts}`,
                        anomaly_rule_id: rule.anomaly_rule_id,
                        datasource: rule.datasource,
                        metric_name: rule.metric_name,
                        observed_value: point.observed_value,
                        expected_min: rule.threshold_mode === "MANUAL" ? (rule.manual_min ?? 0) : (rule.last_threshold_low ?? 0),
                        expected_max: rule.threshold_mode === "MANUAL" ? (rule.manual_max ?? 0) : (rule.last_threshold_high ?? 0),
                        status: point.status,
                        reason_code: point.reason_code || latestObservation?.reason_code || "UNKNOWN",
                        recommendation_text: latestObservation?.recommendation_text || null,
                        z_score: latestObservation?.z_score || null,
                        deviation_pct: point.deviation_pct || null,
                        execution_ts: point.ts,
                        execution_duration_ms: 0,
                        details_json: {},
                        threshold_low: point.threshold_low,
                        threshold_high: point.threshold_high,
                        is_in_training_set: true,
                        user_feedback: null,
                      };
                      onObservationClick(syntheticObs);
                    }}
                    expectedMin={rule.threshold_mode === "MANUAL" ? rule.manual_min ?? undefined : rule.last_threshold_low ?? undefined}
                    expectedMax={rule.threshold_mode === "MANUAL" ? rule.manual_max ?? undefined : rule.last_threshold_high ?? undefined}
                    isAuto={rule.threshold_mode === "AUTO"}
                  />
                ) : (
                  <div className="h-[200px] flex items-center justify-center text-sm text-muted-foreground">
                    No observations yet
                  </div>
                )}
              </AccordionContent>
            </AccordionItem>

            {/* Recommendation */}
            {latestObservation?.recommendation_text && (
              <AccordionItem value="recommendation" className="border rounded-lg">
                <AccordionTrigger className="px-4 py-3 text-sm font-medium">Recommendation</AccordionTrigger>
                <AccordionContent className="px-4 pb-4 space-y-2">
                  <div className="text-sm">{latestObservation.recommendation_text}</div>
                  <div className="text-xs text-muted-foreground">
                    <span className="font-medium">Reason:</span> {latestObservation.reason_code}
                  </div>
                </AccordionContent>
              </AccordionItem>
            )}

            {/* SQL & Config */}
            <AccordionItem value="config" className="border rounded-lg">
              <AccordionTrigger className="px-4 py-3 text-sm font-medium">SQL & Configuration</AccordionTrigger>
              <AccordionContent className="px-4 pb-4 space-y-4">
                <div>
                  <Label className="text-xs text-muted-foreground mb-1 block">SQL Query</Label>
                  <ScrollArea className="h-32 w-full rounded-md border bg-muted/30 p-3">
                    <pre className="text-xs font-mono whitespace-pre-wrap break-words">{rule.sql}</pre>
                  </ScrollArea>
                  <p className="text-xs text-muted-foreground mt-1">Must return exactly one row with one numeric value</p>
                </div>
                <Separator />
                <div className="grid grid-cols-2 gap-4 text-sm">
                  <div>
                    <span className="text-muted-foreground">Mode:</span> <span className="font-medium">{rule.threshold_mode}</span>
                  </div>
                  {rule.threshold_mode === "AUTO" && (
                    <div>
                      <span className="text-muted-foreground">Sensitivity:</span> <span className="font-medium">{rule.sensitivity}</span>
                    </div>
                  )}
                  <div>
                    <span className="text-muted-foreground">Soft Margin:</span> <span className="font-medium">{(rule.soft_margin_pct * 100).toFixed(1)}%</span>
                  </div>
                  {rule.threshold_mode === "AUTO" && (
                    <div>
                      <span className="text-muted-foreground">Training Window:</span> <span className="font-medium">{rule.training_window_days} days</span>
                    </div>
                  )}
                  <div>
                    <span className="text-muted-foreground">Status:</span>{" "}
                    <Badge variant={rule.enabled ? "default" : "secondary"} className="ml-1">
                      {rule.enabled ? "Enabled" : "Disabled"}
                    </Badge>
                  </div>
                </div>
              </AccordionContent>
            </AccordionItem>

            {/* Training Data Inspector */}
            {rule.threshold_mode === "AUTO" && (
              <AccordionItem value="training-data" className="border rounded-lg">
                <AccordionTrigger className="px-4 py-3 text-sm font-medium">Training Data (AUTO)</AccordionTrigger>
                <AccordionContent className="px-4 pb-4">
                  <TrainingDataSection ruleId={rule.anomaly_rule_id} />
                </AccordionContent>
              </AccordionItem>
            )}

            {/* Observations Table */}
            {observations.length > 0 && (
              <AccordionItem value="observations" className="border rounded-lg">
                <AccordionTrigger className="px-4 py-3 text-sm font-medium">Recent Observations</AccordionTrigger>
                <AccordionContent className="px-4 pb-4">
                  <ObservationsTable
                    observations={observations.map((obs, idx) => {
                      const matchingObs = latestObservation && latestObservation.execution_ts === obs.ts ? latestObservation : null;
                      return {
                        observation_id: matchingObs?.observation_id || `temp-${obs.ts}-${idx}`,
                        anomaly_rule_id: rule.anomaly_rule_id,
                        datasource: rule.datasource,
                        metric_name: rule.metric_name,
                        observed_value: obs.observed_value,
                        expected_min: rule.threshold_mode === "MANUAL" ? (rule.manual_min ?? 0) : (rule.last_threshold_low ?? 0),
                        expected_max: rule.threshold_mode === "MANUAL" ? (rule.manual_max ?? 0) : (rule.last_threshold_high ?? 0),
                        status: obs.status,
                        reason_code: obs.reason_code || matchingObs?.reason_code || "",
                        recommendation_text: matchingObs?.recommendation_text || null,
                        z_score: matchingObs?.z_score || null,
                        deviation_pct: obs.deviation_pct || null,
                        execution_ts: obs.ts,
                        execution_duration_ms: matchingObs?.execution_duration_ms || 0,
                        details_json: matchingObs?.details_json || {},
                        threshold_low: matchingObs?.threshold_low,
                        threshold_high: matchingObs?.threshold_high,
                        is_in_training_set: matchingObs?.is_in_training_set ?? true,
                        user_feedback: matchingObs?.user_feedback,
                      };
                    })}
                    onRowClick={onObservationClick}
                  />
                </AccordionContent>
              </AccordionItem>
            )}
          </Accordion>

          {/* Actions */}
          <div className="flex flex-wrap gap-2 pt-2 border-t">
            <Button size="sm" variant="default" onClick={onRunNow} className="flex-1 min-w-[120px]">
              <Play className="h-4 w-4 mr-1" />
              Run Now
            </Button>
            <Button size="sm" variant="outline" className="flex-1 min-w-[120px]">
              <Search className="h-4 w-4 mr-1 text-primary" />
              Investigate
            </Button>
            <Button size="sm" variant="outline" className="flex-1 min-w-[120px]">
              <Sliders className="h-4 w-4 mr-1 text-primary" />
              Tune Model
            </Button>
            <div className="flex gap-2 w-full mt-1">
              <Button size="sm" variant="ghost" onClick={onTest} className="flex-1 text-xs h-8">
                <FlaskConical className="h-3.5 w-3.5 mr-1" />
                Test
              </Button>
              <Button size="sm" variant="ghost" onClick={onEdit} className="flex-1 text-xs h-8">
                <Edit className="h-3.5 w-3.5 mr-1" />
                Edit
              </Button>
              <Button size="sm" variant="ghost" onClick={onDelete} className="flex-1 text-xs h-8 text-red-500 hover:text-red-600 hover:bg-red-50">
                <Trash2 className="h-3.5 w-3.5 mr-1" />
                Delete
              </Button>
            </div>
          </div>
        </div>
      </ScrollArea>
    </div>
  );
}
