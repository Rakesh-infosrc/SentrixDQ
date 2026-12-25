import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { formatDistanceToNow } from "date-fns";
import { Columns, Activity, LayoutDashboard } from "lucide-react";
import { cn } from "@/lib/utils";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { enqueueAssetDrilldownPrefetch } from "@/lib/drilldownPrefetchQueue";
import type { FailureItem } from "@/lib/api-scoring";

function useThrottledPrefetch(cb: () => void, ms: number) {
  const last = React.useRef(0);
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  return React.useCallback(() => {
    const now = Date.now();
    if (now - last.current >= ms) {
      last.current = now;
      cb();
      return;
    }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      last.current = Date.now();
      cb();
      timer.current = null;
    }, ms);
  }, [cb, ms]);
}

function getSeverityBadge(sev: string | null | undefined) {
  const s = String(sev || "MEDIUM").toUpperCase();
  const color =
    s === "HIGH" || s === "CRITICAL" || s === "ALERT"
      ? "bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-400 dark:border-red-800"
      : s === "MEDIUM" || s === "WARN"
        ? "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-400 dark:border-blue-800"
        : "bg-muted text-muted-foreground border-border";
  return (
    <Badge variant="outline" className={cn("text-[10px] font-bold uppercase tracking-wider", color)}>
      {s}
    </Badge>
  );
}

type Props = {
  failure: FailureItem;
  onSelect: (f: FailureItem) => void;
};

export const ObservationFailureTableRow = React.memo(function ObservationFailureTableRow({ failure: f, onSelect }: Props) {
  const queryClient = useQueryClient();
  const rowRef = React.useRef<HTMLTableRowElement>(null);

  const runPrefetch = React.useCallback(() => {
    if (!f.table_name || !f.datasource) return;
    enqueueAssetDrilldownPrefetch(
      queryClient,
      String(f.datasource).toLowerCase(),
      f.table_name,
      f.connection_id ?? undefined,
      "hover",
    );
  }, [queryClient, f.datasource, f.table_name, f.connection_id]);

  const throttledPrefetch = useThrottledPrefetch(runPrefetch, 200);

  React.useEffect(() => {
    const el = rowRef.current;
    if (!el || !f.table_name || !f.datasource) return;
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            enqueueAssetDrilldownPrefetch(
              queryClient,
              String(f.datasource).toLowerCase(),
              f.table_name,
              f.connection_id ?? undefined,
              "viewport",
            );
            break;
          }
        }
      },
      { root: null, rootMargin: "120px 0px", threshold: 0.02 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [queryClient, f.datasource, f.table_name, f.connection_id, f.execution_id, f.rule_id]);

  return (
    <tr
      ref={rowRef}
      className="hover:bg-blue-50/30 dark:hover:bg-blue-900/10 cursor-pointer transition-colors group"
      onMouseEnter={throttledPrefetch}
      onClick={() => onSelect(f)}
    >
      <td className="px-4 py-3">
        <div className="flex items-center gap-2">
          <div
            className={cn(
              "w-1 h-8 rounded-full",
              String(f.details?.severity || "").toUpperCase() === "HIGH" ? "bg-red-500" : "bg-blue-500",
            )}
          />
          <div className="min-w-0">
            <div
              className="font-bold text-foreground truncate text-[12px] group-hover:text-sky-600 transition-colors"
              title={f.table_name}
            >
              {(f.table_name || "").split(".").pop()}
            </div>
            <div className="text-[9px] font-bold text-muted-foreground flex items-center gap-1 uppercase opacity-70">
              <span className="bg-muted px-1 rounded-sm text-[8px]">{f.datasource}</span>
            </div>
          </div>
        </div>
      </td>
      <td className="px-4 py-3">
        <div className="font-semibold text-foreground text-[12px]">
          {f.rule_id.startsWith("R-") ? f.rule_id : f.rule_id.replace(/^expect_/, "").replace(/_to_/, " ")}
        </div>
        <div className="text-[9px] font-mono text-slate-400 uppercase tracking-tighter opacity-80 mb-1">
          {f.expectation || f.rule_id}
          {f.details?.sql && (
            <span className="ml-2 text-blue-500 lowercase opacity-100 font-bold bg-blue-50 dark:bg-blue-900/30 px-1 rounded-sm border border-blue-100 dark:border-blue-800">
              SQL Custom
            </span>
          )}
        </div>
        <div className="text-[10px] text-muted-foreground italic truncate max-w-[180px]" title={f.explanation}>
          {f.explanation || "No explanation provided"}
        </div>
      </td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-1.5 min-w-0">
          <Columns className="w-3.5 h-3.5 text-amber-600/80 shrink-0" />
          <span
            className="text-[11px] font-black text-slate-700 dark:text-slate-300 uppercase tracking-tight truncate max-w-[200px]"
            title={String(
              f.details?.column ||
                (Array.isArray(f.details?.columns) ? (f.details.columns as string[]).join(", ") : f.details?.columns || "-"),
            )}
          >
            {(f.details?.column as string) ||
              (Array.isArray(f.details?.columns) ? (f.details.columns as string[]).join(", ") : (f.details?.columns as string) || "-")}
          </span>
        </div>
      </td>
      <td className="px-4 py-3 text-center">{getSeverityBadge(f.details?.severity as string)}</td>
      <td className="px-4 py-3 text-center">
        <div className="flex flex-col items-center gap-1">
          {(f as any).kpi_impact_count > 0 && (
            <div className="flex items-center gap-1 text-[9px] font-black text-sky-600 bg-blue-50 dark:bg-blue-900/20 px-1.5 py-0.5 rounded-full border border-blue-100 dark:border-blue-800">
              <Activity className="w-2.5 h-2.5" /> {(f as any).kpi_impact_count} KPI
            </div>
          )}
          {(f as any).dashboard_impact_count > 0 && (
            <div className="flex items-center gap-1 text-[9px] font-black text-indigo-600 bg-indigo-50 dark:bg-indigo-900/20 px-1.5 py-0.5 rounded-full border border-indigo-100 dark:border-indigo-800">
              <LayoutDashboard className="w-2.5 h-2.5" /> {(f as any).dashboard_impact_count} DB
            </div>
          )}
          {!((f as any).kpi_impact_count > 0 || (f as any).dashboard_impact_count > 0) && (
            <span className="text-muted-foreground text-[10px]">-</span>
          )}
        </div>
      </td>
      <td className="px-4 py-3 text-right">
        <div className="font-bold text-foreground tabular-nums text-[11px] leading-tight">
          {formatDistanceToNow(new Date(f.ts), { addSuffix: true })}
        </div>
        <div className="text-[9px] text-muted-foreground tabular-nums mt-0.5 opacity-70">
          {new Date(f.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </div>
      </td>
    </tr>
  );
});

export function ObservationFailureTableRowSkeleton() {
  return (
    <tr>
      <td className="px-4 py-3">
        <Skeleton className="h-8 w-full" />
      </td>
      <td className="px-4 py-3">
        <Skeleton className="h-8 w-full" />
      </td>
      <td className="px-4 py-3">
        <Skeleton className="h-8 w-24" />
      </td>
      <td className="px-4 py-3">
        <Skeleton className="h-6 w-16 mx-auto" />
      </td>
      <td className="px-4 py-3">
        <Skeleton className="h-6 w-12 mx-auto" />
      </td>
      <td className="px-4 py-3 text-right">
        <Skeleton className="h-8 w-20 ml-auto" />
      </td>
    </tr>
  );
}
