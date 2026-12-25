import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Line, LineChart, ResponsiveContainer, XAxis, YAxis } from "recharts";
import type { RuleScoreItem } from "@/lib/api-scoring";
import { cn } from "@/lib/utils";
import { format } from "date-fns";

function dayLabel(dateStr: string) {
  try {
    const d = new Date(dateStr);
    return format(d, "MMM d-HH:mm");
  } catch {
    return dateStr.slice(5);
  }
}

interface RuleHistoryModalProps {
  rule: RuleScoreItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  historySeries?: Array<{ date: string; rule_score: number; status?: string }>;
}

export function RuleHistoryModal({
  rule,
  open,
  onOpenChange,
  historySeries = [],
}: RuleHistoryModalProps) {
  const hasHistory = historySeries.length > 0;
  const chartData = historySeries.map((s) => ({
    ...s,
    day: dayLabel(s.date),
  }));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="truncate pr-8">Rule history</DialogTitle>
          <DialogDescription>{rule?.rule_id ?? "—"}</DialogDescription>
        </DialogHeader>

        {!hasHistory ? (
          <div className="rounded-md border border-dashed bg-muted/30 py-8 text-center text-sm text-muted-foreground">
            History not available. Rule-level history over time can be integrated when the backend endpoint is available.
          </div>
        ) : (
          <>
            <div className="h-[200px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ left: 4, right: 4 }}>
                  <XAxis dataKey="day" tick={{ fontSize: 10 }} />
                  <YAxis domain={[0, 100]} width={28} tick={{ fontSize: 10 }} />
                  <Line type="monotone" dataKey="rule_score" stroke="hsl(var(--chart-1))" strokeWidth={2} dot />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <div className="rounded-md border">
              <div className="grid grid-cols-[1fr_80px_80px] gap-2 border-b bg-muted/30 px-3 py-2 text-xs font-medium text-muted-foreground">
                <span>Date</span>
                <span className="text-right">Score</span>
                <span>Status</span>
              </div>
              {historySeries.slice(0, 7).map((row, i) => (
                <div
                  key={i}
                  className="grid grid-cols-[1fr_80px_80px] gap-2 px-3 py-2 text-sm"
                >
                  <span className="text-muted-foreground">{dayLabel(row.date)}</span>
                  <span className="text-right tabular-nums">{Math.round(row.rule_score)}</span>
                  <span>{row.status ?? "—"}</span>
                </div>
              ))}
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
