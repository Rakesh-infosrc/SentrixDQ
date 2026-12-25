import { Badge } from "@/components/ui/badge";
import { ScrollArea, ScrollBar } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";
import type { RuleScoreItem } from "@/lib/api-scoring";
import { displayRuleName } from "@/lib/rule-display";

function expectedSummary(expected: Record<string, unknown> | null): string {
  if (!expected || typeof expected !== "object") return "configured";
  const parts: string[] = [];
  if (expected.min_value != null) parts.push(`min=${expected.min_value}`);
  if (expected.max_value != null) parts.push(`max=${expected.max_value}`);
  if (expected.mostly != null) parts.push(`mostly=${expected.mostly}`);
  if (expected.value_set != null) parts.push("value_set");
  if (expected.regex != null) parts.push("regex");
  if (parts.length) return parts.join(" ");
  return "configured";
}

function actualSummary(actual: Record<string, unknown> | null): string {
  if (!actual || typeof actual !== "object") return "n/a";
  const ov = actual.observed_value;
  if (ov !== undefined && ov !== null) {
    if (typeof ov === "number") return String(ov);
    if (Array.isArray(ov)) return `[${ov.length} items]`;
    return String(ov).slice(0, 40);
  }
  if (actual.element_count != null) return `n=${actual.element_count}`;
  if (actual.unexpected_count != null) return `unexpected=${actual.unexpected_count}`;
  return "n/a";
}

function formatTs(s: string | null): string {
  if (!s) return "—";
  try {
    return new Date(s).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" });
  } catch {
    return s;
  }
}

interface RuleScoresGridProps {
  rules: RuleScoreItem[];
  onSelectRule: (rule: RuleScoreItem) => void;
  isLoading?: boolean;
  className?: string;
}

export function RuleScoresGrid({
  rules,
  onSelectRule,
  isLoading,
  className,
}: RuleScoresGridProps) {
  if (isLoading) {
    return (
      <div className={cn("space-y-2", className)}>
        <div className="grid grid-cols-[minmax(120px,1fr)_80px_70px_100px_1fr_1fr_100px] gap-2 border-b pb-2 text-xs text-muted-foreground">
          <span>Rule ID</span>
          <span>Score</span>
          <span>Status</span>
          <span>Severity</span>
          <span>Metric</span>
          <span>Expected</span>
          <span>Actual</span>
        </div>
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-10 animate-pulse rounded bg-muted" />
        ))}
      </div>
    );
  }

  return (
    <ScrollArea className={cn("w-full", className)}>
      <div className="min-w-[700px] space-y-0">
        <div className="grid grid-cols-[minmax(120px,1fr)_80px_70px_100px_100px_1fr_1fr_100px] gap-2 border-b pb-2 text-xs text-muted-foreground">
          <span>Rule ID</span>
          <span className="text-right">Score</span>
          <span>Status</span>
          <span>Severity</span>
          <span>Metric</span>
          <span>Expected</span>
          <span>Actual</span>
          <span>Time</span>
        </div>
        {rules.map((r) => (
          <button
            type="button"
            key={r.rule_id}
            onClick={() => onSelectRule(r)}
            className="grid w-full grid-cols-[minmax(120px,1fr)_80px_70px_100px_100px_1fr_1fr_100px] gap-2 border-b py-2 text-left text-sm hover:bg-muted/50"
          >
            <span className="truncate font-medium">{displayRuleName(r)}</span>
            <span className="text-right tabular-nums">{r.rule_score != null ? Math.round(r.rule_score) : "—"}</span>
            <span>
              <Badge
                variant={r.status === "PASS" ? "default" : r.status === "FAIL" ? "destructive" : "secondary"}
                className="text-xs"
              >
                {r.status ?? "—"}
              </Badge>
            </span>
            <span className="text-muted-foreground">{r.severity ?? "—"}</span>
            <span className="truncate text-muted-foreground">{r.metric_group ?? "—"}</span>
            <span className="truncate text-muted-foreground">{expectedSummary(r.expected_value)}</span>
            <span className="truncate text-muted-foreground">{actualSummary(r.actual_value)}</span>
            <span className="truncate text-xs text-muted-foreground">{formatTs(r.last_execution_ts ?? null)}</span>
          </button>
        ))}
        {rules.length === 0 && (
          <div className="py-6 text-center text-sm text-muted-foreground">No rule scores for this table.</div>
        )}
      </div>
      <ScrollBar orientation="horizontal" />
    </ScrollArea>
  );
}
