import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { AlertTriangle } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ScoreLatestResponse } from "@/lib/api-scoring";

type StatusTier = "healthy" | "watch" | "critical";

function statusFromScore(score: number): StatusTier {
  if (score >= 95) return "healthy";
  if (score >= 80) return "watch";
  return "critical";
}

function statusLabel(tier: StatusTier): string {
  if (tier === "healthy") return "Healthy";
  if (tier === "watch") return "Watch";
  return "Critical";
}

interface TableScoreSummaryCardsProps {
  data: ScoreLatestResponse | null;
  failedRulesCount?: number;
  isLoading?: boolean;
  className?: string;
}

export function TableScoreSummaryCards({
  data,
  failedRulesCount = 0,
  isLoading,
  className,
}: TableScoreSummaryCardsProps) {
  const tableScore = data?.table_score ?? 0;
  const highScore = data?.severity_scores?.HIGH ?? null;
  const lastTs = data?.last_execution_ts ?? null;
  const status = statusFromScore(tableScore);
  const showHighWarning = highScore != null && highScore < 90;

  const formatTs = (s: string | null) => {
    if (!s) return "—";
    try {
      const d = new Date(s);
      return d.toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" });
    } catch {
      return s;
    }
  };

  if (isLoading) {
    return (
      <div className={cn("grid grid-cols-2 gap-2 sm:grid-cols-4", className)}>
        {[1, 2, 3, 4].map((i) => (
          <Card key={i} className="shadow-sm">
            <CardHeader className="pb-1">
              <div className="h-4 w-24 animate-pulse rounded bg-muted" />
            </CardHeader>
            <CardContent>
              <div className="h-8 w-16 animate-pulse rounded bg-muted" />
            </CardContent>
          </Card>
        ))}
      </div>
    );
  }

  return (
    <div className={cn("grid grid-cols-2 gap-2 sm:grid-cols-4", className)}>
      <Card className="shadow-sm">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-1">
          <CardTitle className="text-xs font-medium text-muted-foreground">Table Score</CardTitle>
          {showHighWarning && (
            <AlertTriangle className="h-4 w-4 text-amber-500" title="High severity score &lt; 90" />
          )}
        </CardHeader>
        <CardContent className="flex items-end justify-between gap-2">
          <div className="flex items-baseline gap-1">
            <span className="text-2xl font-semibold tabular-nums">{Math.round(tableScore)}</span>
            <span className="text-xs text-muted-foreground">/ 100</span>
          </div>
          <Badge
            variant={status === "healthy" ? "default" : status === "watch" ? "secondary" : "destructive"}
            className="shrink-0"
          >
            {statusLabel(status)}
          </Badge>
        </CardContent>
      </Card>

      <Card className="shadow-sm">
        <CardHeader className="pb-1">
          <CardTitle className="text-xs font-medium text-muted-foreground">High Severity Score</CardTitle>
        </CardHeader>
        <CardContent>
          <span className="text-2xl font-semibold tabular-nums">
            {highScore != null ? Math.round(highScore) : "—"}
          </span>
          {highScore != null && <span className="text-xs text-muted-foreground"> / 100</span>}
        </CardContent>
      </Card>

      <Card className="shadow-sm">
        <CardHeader className="pb-1">
          <CardTitle className="text-xs font-medium text-muted-foreground">Failed Rules (latest)</CardTitle>
        </CardHeader>
        <CardContent>
          <span className="text-2xl font-semibold tabular-nums">{failedRulesCount}</span>
        </CardContent>
      </Card>

      <Card className="shadow-sm">
        <CardHeader className="pb-1">
          <CardTitle className="text-xs font-medium text-muted-foreground">Last Execution</CardTitle>
        </CardHeader>
        <CardContent>
          <span className="text-sm tabular-nums text-muted-foreground">{formatTs(lastTs)}</span>
        </CardContent>
      </Card>
    </div>
  );
}
