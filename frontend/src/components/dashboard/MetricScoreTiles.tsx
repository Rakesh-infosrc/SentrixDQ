import { Card, CardContent } from "@/components/ui/card";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { cn } from "@/lib/utils";
import type { RuleScoreItem } from "@/lib/api-scoring";
import { displayRuleName } from "@/lib/rule-display";

const METRIC_GROUPS = [
  { key: "completeness", label: "Completeness" },
  { key: "uniqueness", label: "Uniqueness" },
  { key: "numeric_distribution", label: "Numeric/Distribution" },
  { key: "validity_pattern", label: "Validity/Pattern" },
  { key: "volume", label: "Volume" },
  { key: "custom_sql", label: "Custom SQL" },
] as const;

interface MetricScoreTilesProps {
  metricScores: Record<string, number>;
  rules?: RuleScoreItem[];
  isLoading?: boolean;
  className?: string;
}

export function MetricScoreTiles({
  metricScores,
  rules = [],
  isLoading,
  className,
}: MetricScoreTilesProps) {
  if (isLoading) {
    return (
      <div className={cn("grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6", className)}>
        {METRIC_GROUPS.map(({ key }) => (
          <Card key={key} className="shadow-sm">
            <CardContent className="flex flex-col items-center justify-center py-4">
              <div className="h-6 w-12 animate-pulse rounded bg-muted" />
              <div className="mt-1 h-4 w-20 animate-pulse rounded bg-muted" />
            </CardContent>
          </Card>
        ))}
      </div>
    );
  }

  const contributingRules = (groupKey: string) =>
    rules.filter((r) => (r.metric_group ?? "custom_sql") === groupKey);

  return (
    <Accordion type="multiple" className={cn("w-full", className)}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {METRIC_GROUPS.map(({ key, label }) => {
          const score = metricScores[key];
          const hasScore = score !== undefined && score !== null;
          const value = hasScore ? Math.round(score) : null;
          const contrib = contributingRules(key);

          return (
            <AccordionItem key={key} value={key} className="border-none">
              <Card
                className={cn(
                  "cursor-pointer shadow-sm transition-colors hover:bg-muted/50",
                  !hasScore && "opacity-60",
                )}
              >
                <AccordionTrigger className="py-3 px-3 hover:no-underline [&[data-state=open]>div]:flex [&[data-state=open]>div]:justify-between">
                  <CardContent className="flex flex-col items-center justify-center p-0">
                    <span className="text-2xl font-semibold tabular-nums">
                      {value != null ? value : "—"}
                    </span>
                    <span className="text-xs text-muted-foreground">{label}</span>
                  </CardContent>
                </AccordionTrigger>
                <AccordionContent>
                  <div className="border-t px-3 pb-3 pt-2">
                    <p className="text-xs font-medium text-muted-foreground">Contributing rules</p>
                    {contrib.length === 0 ? (
                      <p className="mt-1 text-xs text-muted-foreground">None</p>
                    ) : (
                      <ul className="mt-1 space-y-0.5 text-xs">
                        {contrib.slice(0, 5).map((r) => (
                          <li key={r.rule_id} className="truncate">
                            {displayRuleName(r)} ({r.rule_score != null ? Math.round(r.rule_score) : "—"})
                          </li>
                        ))}
                        {contrib.length > 5 && (
                          <li className="text-muted-foreground">+{contrib.length - 5} more</li>
                        )}
                      </ul>
                    )}
                  </div>
                </AccordionContent>
              </Card>
            </AccordionItem>
          );
        })}
      </div>
    </Accordion>
  );
}
