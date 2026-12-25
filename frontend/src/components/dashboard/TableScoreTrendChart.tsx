import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as ReTooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ScoreHistoryPoint } from "@/lib/api-scoring";
import { cn } from "@/lib/utils";
import { format } from "date-fns";

interface TableScoreTrendChartProps {
  series: ScoreHistoryPoint[];
  showHighScore?: boolean;
  onToggleHighScore?: (value: boolean) => void;
  isLoading?: boolean;
  className?: string;
}

function dayLabel(dateStr: string) {
  try {
    const d = new Date(dateStr);
    return format(d, "MMM d-HH:mm");
  } catch {
    return dateStr.slice(5);
  }
}

export function TableScoreTrendChart({
  series,
  showHighScore = false,
  onToggleHighScore,
  isLoading,
  className,
}: TableScoreTrendChartProps) {
  const chartData = series.map((s) => ({
    ...s,
    day: dayLabel(s.date),
  })).reverse();

  if (isLoading) {
    return (
      <Card className={cn("min-h-0", className)}>
        <CardHeader className="pb-2">
          <CardTitle className="text-xs font-medium text-muted-foreground">Score Trend (7 days)</CardTitle>
        </CardHeader>
        <CardContent className="h-[180px]">
          <div className="h-full w-full animate-pulse rounded bg-muted" />
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className={cn("min-h-0", className)}>
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="text-xs font-medium text-muted-foreground">Score Trend (7 days)</CardTitle>
        {onToggleHighScore && (
          <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
            <input
              type="checkbox"
              checked={showHighScore}
              onChange={(e) => onToggleHighScore(e.target.checked)}
              className="rounded border-input"
            />
            Overlay High
          </label>
        )}
      </CardHeader>
      <CardContent className="h-[180px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ left: 4, right: 4, top: 4, bottom: 0 }}>
            <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="4 4" />
            <XAxis dataKey="day" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} />
            <YAxis
              domain={[0, 100]}
              tickLine={false}
              axisLine={false}
              width={28}
              tick={{ fontSize: 11 }}
            />
            <ReTooltip
              contentStyle={{
                borderRadius: 8,
                border: "1px solid hsl(var(--border))",
                background: "hsl(var(--popover))",
                color: "hsl(var(--popover-foreground))",
              }}
              formatter={(value: number) => [Math.round(value), ""]}
              labelFormatter={(label) => label}
            />
            <Line
              type="monotone"
              dataKey="table_score"
              name="Table"
              stroke="hsl(var(--chart-1))"
              strokeWidth={2}
              dot={false}
            />
            {showHighScore && (
              <Line
                type="monotone"
                dataKey="high_score"
                name="High"
                stroke="hsl(var(--chart-3))"
                strokeWidth={1.5}
                strokeDasharray="4 4"
                dot={false}
              />
            )}
          </LineChart>
        </ResponsiveContainer>
      </CardContent>
    </Card>
  );
}
