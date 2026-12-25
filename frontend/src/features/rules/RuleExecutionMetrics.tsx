import { cn } from "@/lib/utils";
import {
  getMetricsForDisplay,
  getResultPresentation,
  isSchemaDisplayMode,
  type RuleResultMetric,
} from "@/features/rules/ruleResultDisplay";

type RuleExecutionMetricsProps = {
  expectation?: string | null;
  explanation?: string | null;
  details?: Record<string, unknown> | null;
  isPass?: boolean;
};

function MetricCell({ metric, isPass, highlightFail }: { metric: RuleResultMetric; isPass?: boolean; highlightFail?: boolean }) {
  const isFailMetric = metric.key === "rows_failed" && highlightFail;
  return (
    <div className="space-y-1">
      <div className="text-muted-foreground uppercase text-[10px] font-semibold">{metric.label}</div>
      <div
        className={cn(
          "text-base font-bold",
          isFailMetric && !isPass && "text-red-600",
          metric.key === "rows_passed" && isPass && "text-green-700",
        )}
      >
        {metric.value}
      </div>
    </div>
  );
}

export function RuleExecutionMetrics({ expectation, explanation, details, isPass }: RuleExecutionMetricsProps) {
  const pres = getResultPresentation(details);
  const schemaOnly = isSchemaDisplayMode(expectation, details, explanation);

  if (schemaOnly && !pres?.metrics?.length) {
    return (
      <div className="rounded-md border border-blue-200 bg-blue-50/80 p-3 text-xs text-blue-900">
        <div className="font-semibold uppercase tracking-wide text-[10px] mb-1">Schema check (not a row scan)</div>
        <p>
          This rule validates table or column metadata only — it does not read or count data rows.
        </p>
      </div>
    );
  }

  const showRowGrid = pres ? Boolean(pres.show_row_counts) : !schemaOnly;
  if (!showRowGrid) {
    const metrics = getMetricsForDisplay(details);
    if (metrics.length) {
      return (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-xs">
          {metrics.map((metric) => (
            <MetricCell key={metric.key} metric={metric} isPass={isPass} highlightFail={metric.key === "rows_failed"} />
          ))}
        </div>
      );
    }
    return null;
  }

  const fallbackRows = {
    rows_checked: (details?.rows_checked ?? details?.element_count ?? details?.total_count) as number | null,
    rows_failed: (details?.rows_failed ?? details?.unexpected_count ?? 0) as number | null,
    rows_passed: details?.rows_passed as number | null,
  };

  const metrics = getMetricsForDisplay(details, fallbackRows);
  if (!metrics.length) return null;

  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-xs">
      {metrics.map((metric) => (
        <MetricCell
          key={metric.key}
          metric={metric}
          isPass={isPass}
          highlightFail={metric.key === "rows_failed"}
        />
      ))}
    </div>
  );
}
