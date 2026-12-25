import { cn } from "@/lib/utils";
import { Activity, Gauge, Zap, AlertTriangle, Database } from "lucide-react";

export type ExecutionPerformanceSummary = {
  engine_used: string;
  execution_route: string;
  rule_count: number;
  total_execution_ms: number;
  spark_session_ms?: number;
  dataframe_load_ms?: number;
  spark_rule_execution_ms?: number;
  sql_rule_execution_ms?: number;
  spark_fallback_count?: number;
  estimated_sql_only_ms?: number | null;
  estimated_speedup?: number | null;
  table_routing_reason?: string | null;
};

function formatMs(ms: number | undefined | null): string {
  if (ms == null || Number.isNaN(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

type ExecutionPerformancePanelProps = {
  summary: ExecutionPerformanceSummary | null | undefined;
  compact?: boolean;
  className?: string;
};

export function ExecutionPerformancePanel({ summary, compact, className }: ExecutionPerformancePanelProps) {
  if (!summary) return null;

  const isSpark = summary.execution_route === "spark";
  const isMixed = summary.execution_route === "mixed";
  const fallbackCount = summary.spark_fallback_count ?? 0;

  if (compact) {
    return (
      <div className={cn("flex flex-wrap items-center gap-2 text-xs", className)}>
        <span className={cn(
          "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold",
          isSpark ? "bg-violet-100 text-violet-800" : isMixed ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-700",
        )}>
          <Zap className="h-3 w-3" />
          {summary.engine_used}
        </span>
        <span className="text-muted-foreground">{summary.rule_count} rules</span>
        <span className="font-mono">{formatMs(summary.total_execution_ms)}</span>
        {summary.estimated_speedup != null && summary.estimated_speedup > 1 && (
          <span className="text-green-700 font-semibold">{summary.estimated_speedup.toFixed(1)}× vs SQL est.</span>
        )}
        {fallbackCount > 0 && (
          <span className="text-amber-700">{fallbackCount} fallback(s)</span>
        )}
      </div>
    );
  }

  return (
    <div className={cn("rounded-lg border bg-muted/30 p-4 space-y-3", className)}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Activity className="h-4 w-4 text-primary" />
          Execution Performance
        </div>
        <span className={cn(
          "text-xs font-bold uppercase tracking-wide px-2 py-0.5 rounded",
          isSpark ? "bg-violet-100 text-violet-800" : isMixed ? "bg-amber-100 text-amber-800" : "bg-slate-200 text-slate-700",
        )}>
          {summary.engine_used}
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <Metric label="Total time" value={formatMs(summary.total_execution_ms)} icon={<Gauge className="h-3.5 w-3.5" />} />
        <Metric label="Rules" value={String(summary.rule_count)} icon={<Database className="h-3.5 w-3.5" />} />
        <Metric label="Route" value={summary.execution_route} />
        {summary.estimated_speedup != null && summary.estimated_speedup > 0 ? (
          <Metric label="Speedup vs SQL est." value={`${summary.estimated_speedup.toFixed(1)}×`} highlight />
        ) : (
          <Metric label="SQL estimate" value={formatMs(summary.estimated_sql_only_ms)} />
        )}
      </div>

      {(isSpark || isMixed) && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs pt-1 border-t border-border/60">
          <Metric label="Spark session" value={formatMs(summary.spark_session_ms)} />
          <Metric label="DataFrame load" value={formatMs(summary.dataframe_load_ms)} />
          <Metric label="Spark rules" value={formatMs(summary.spark_rule_execution_ms)} />
          <Metric label="SQL rules" value={formatMs(summary.sql_rule_execution_ms)} />
        </div>
      )}

      {fallbackCount > 0 && (
        <div className="flex items-center gap-2 text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1.5">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          {fallbackCount} rule(s) fell back from Spark to SQL
        </div>
      )}

      {summary.table_routing_reason && (
        <p className="text-[10px] text-muted-foreground font-mono">
          routing: {summary.table_routing_reason}
        </p>
      )}
    </div>
  );
}

function Metric({
  label,
  value,
  icon,
  highlight,
}: {
  label: string;
  value: string;
  icon?: React.ReactNode;
  highlight?: boolean;
}) {
  return (
    <div className="space-y-0.5">
      <div className="flex items-center gap-1 text-muted-foreground uppercase text-[10px] font-semibold">
        {icon}
        {label}
      </div>
      <div className={cn("text-sm font-bold tabular-nums", highlight && "text-green-700")}>{value}</div>
    </div>
  );
}
