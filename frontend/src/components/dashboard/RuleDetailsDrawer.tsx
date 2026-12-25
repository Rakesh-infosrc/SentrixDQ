import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import type { RuleScoreItem } from "@/lib/api-scoring";
import { displayRuleName } from "@/lib/rule-display";
import { cn } from "@/lib/utils";

interface RuleDetailsDrawerProps {
  rule: RuleScoreItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onViewHistory: (rule: RuleScoreItem) => void;
}

function formatTs(s: string | null): string {
  if (!s) return "—";
  try {
    return new Date(s).toLocaleString();
  } catch {
    return s;
  }
}

export function RuleDetailsDrawer({
  rule,
  open,
  onOpenChange,
  onViewHistory,
}: RuleDetailsDrawerProps) {
  if (!rule) return null;

  const passRatio =
    rule.actual_value && typeof (rule.actual_value as { pass_ratio?: number }).pass_ratio === "number"
      ? (rule.actual_value as { pass_ratio: number }).pass_ratio
      : null;

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-xl overflow-y-auto">
        <SheetHeader>
          <SheetTitle className="truncate pr-8">{displayRuleName(rule)}</SheetTitle>
          <SheetDescription className="flex flex-wrap items-center gap-2">
            <Badge variant={rule.status === "PASS" ? "default" : rule.status === "FAIL" ? "destructive" : "secondary"}>
              {rule.status ?? "—"}
            </Badge>
            <span className="text-muted-foreground">{rule.severity ?? "—"}</span>
            <span className="text-muted-foreground">{rule.metric_group ?? "—"}</span>
            {rule.rule_score != null && (
              <span className="tabular-nums">Score: {Math.round(rule.rule_score)}</span>
            )}
          </SheetDescription>
        </SheetHeader>
        
        {rule.explanation && (
          <div className="mt-4 rounded-lg bg-primary/5 p-4 border border-primary/10">
            <p className="text-xs font-semibold uppercase tracking-wider text-primary/70 mb-1">Status Explanation</p>
            <p className="text-sm font-medium leading-relaxed">{rule.explanation}</p>
          </div>
        )}

        <div className="mt-6 space-y-4">
          {passRatio != null && (
            <div>
              <p className="text-xs font-medium text-muted-foreground">Pass ratio</p>
              <p className="mt-1 text-sm tabular-nums">{passRatio}</p>
            </div>
          )}
          <div>
            <p className="text-xs font-medium text-muted-foreground">Last execution</p>
            <p className="mt-1 text-sm text-muted-foreground">{formatTs(rule.last_execution_ts ?? null)}</p>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground">Expected value</p>
            <ScrollArea className="mt-1 h-32 rounded-md border bg-muted/30 p-2 font-mono text-xs">
              <pre className="whitespace-pre-wrap break-all">
                {rule.expected_value != null
                  ? JSON.stringify(rule.expected_value, null, 2)
                  : "—"}
              </pre>
            </ScrollArea>
          </div>
          <div>
            <p className="text-xs font-medium text-muted-foreground">Actual value</p>
            <ScrollArea className="mt-1 h-32 rounded-md border bg-muted/30 p-2 font-mono text-xs">
              <pre className="whitespace-pre-wrap break-all">
                {rule.actual_value != null
                  ? JSON.stringify(rule.actual_value, null, 2)
                  : "—"}
              </pre>
            </ScrollArea>
          </div>

          <Button
            variant="outline"
            size="sm"
            className="w-full"
            onClick={() => onViewHistory(rule)}
          >
            View Rule History
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
