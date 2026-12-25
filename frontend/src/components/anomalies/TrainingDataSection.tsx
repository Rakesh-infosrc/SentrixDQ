import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { getTrainingPreview, TrainingPoint } from "@/lib/api-anomalies";
import { Line, Area, ComposedChart, XAxis, YAxis, CartesianGrid, ResponsiveContainer, Dot, Tooltip } from "recharts";
import { ChartContainer, ChartTooltip } from "@/components/ui/chart";
import { format } from "date-fns";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertCircle, CheckCircle2, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";

interface TrainingDataSectionProps {
    ruleId: string;
}

export function TrainingDataSection({ ruleId }: TrainingDataSectionProps) {
    const { data, isLoading } = useQuery({
        queryKey: ["anomaly-training-preview", ruleId],
        queryFn: () => getTrainingPreview(ruleId),
    });

    if (isLoading) {
        return <Skeleton className="h-[300px] w-full" />;
    }

    if (!data || data.points.length === 0) {
        return (
            <div className="flex flex-col items-center justify-center py-8 text-center bg-muted/20 rounded-lg border border-dashed">
                <AlertCircle className="h-8 w-8 text-muted-foreground mb-2" />
                <p className="text-sm text-muted-foreground font-medium">No training data available</p>
                <p className="text-xs text-muted-foreground mt-1 px-4">
                    Training requires historical observations within the last {data?.training_window_days || 30} days.
                </p>
            </div>
        );
    }

    const chartData = data.points.map(p => ({
        ...p,
        timestamp: new Date(p.ts).getTime(),
        formattedDate: format(new Date(p.ts), "MMM d"),
    })).sort((a, b) => a.timestamp - b.timestamp);

    const includedCount = data.points.filter(p => p.is_included).length;
    const isEnoughData = includedCount >= data.min_required_points;

    return (
        <div className="space-y-6 pt-2">
            <div className="flex items-center justify-between">
                <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold">Training Set Status</span>
                        {isEnoughData ? (
                            <Badge className="bg-green-500/10 text-green-700 border-green-500/20 hover:bg-green-500/20">Ready</Badge>
                        ) : (
                            <Badge variant="outline" className="text-amber-600 border-amber-500/30">Insufficient Data</Badge>
                        )}
                    </div>
                    <p className="text-xs text-muted-foreground">
                        {includedCount} / {data.min_required_points} points required (from last {data.training_window_days} days)
                    </p>
                </div>
            </div>

            <div className="h-[200px] w-full border rounded-lg bg-card p-4">
                <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={chartData}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-muted" />
                        <XAxis
                            dataKey="timestamp"
                            type="number"
                            scale="time"
                            domain={['dataMin', 'dataMax']}
                            tickFormatter={(v) => format(new Date(v), "MMM d")}
                            className="text-[10px]"
                        />
                        <YAxis className="text-[10px]" />
                        <ChartTooltip
                            content={({ active, payload }) => {
                                if (!active || !payload || payload.length === 0) return null;
                                const p = payload[0].payload as TrainingPoint & { formattedDate: string };
                                return (
                                    <div className="rounded-lg border bg-background p-2 shadow-sm text-xs">
                                        <div className="font-semibold mb-1">{p.formattedDate}</div>
                                        <div className="flex justify-between gap-4">
                                            <span className="text-muted-foreground">Value:</span>
                                            <span className="font-mono">{p.value.toFixed(2)}</span>
                                        </div>
                                        <div className="flex justify-between gap-4 mt-1">
                                            <span className="text-muted-foreground">Status:</span>
                                            <span className={p.is_included ? "text-green-600" : "text-slate-500"}>
                                                {p.is_included ? "Included" : "Excluded"}
                                            </span>
                                        </div>
                                        {p.reason && (
                                            <div className="text-[10px] text-muted-foreground mt-1 max-w-[150px]">
                                                {p.reason}
                                            </div>
                                        )}
                                    </div>
                                );
                            }}
                        />
                        <Line
                            type="monotone"
                            dataKey="value"
                            stroke="hsl(var(--primary))"
                            strokeWidth={2}
                            dot={(props: any) => {
                                const { cx, cy, payload } = props;
                                return (
                                    <circle
                                        cx={cx}
                                        cy={cy}
                                        r={3}
                                        fill={payload.is_included ? "hsl(var(--primary))" : "hsl(var(--muted-foreground))"}
                                        stroke="none"
                                        fillOpacity={payload.is_included ? 1 : 0.4}
                                    />
                                );
                            }}
                        />
                    </ComposedChart>
                </ResponsiveContainer>
            </div>

            <div className="space-y-3">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Detailed Points</h4>
                <ScrollArea className="h-[180px] w-full border rounded-md">
                    <div className="divide-y">
                        {chartData.reverse().map((p, i) => (
                            <div key={i} className="flex items-center justify-between p-3 transition-colors hover:bg-muted/30">
                                <div className="flex items-center gap-3">
                                    {p.is_included ? (
                                        <CheckCircle2 className="h-4 w-4 text-green-500" />
                                    ) : (
                                        <XCircle className="h-4 w-4 text-slate-400" />
                                    )}
                                    <div className="space-y-0.5">
                                        <div className="text-sm font-medium">{format(new Date(p.ts), "MMM d, HH:mm")}</div>
                                        {p.reason && <div className="text-[10px] text-muted-foreground">{p.reason}</div>}
                                    </div>
                                </div>
                                <div className="text-sm font-semibold tabular-nums">
                                    {p.value.toFixed(2)}
                                </div>
                            </div>
                        ))}
                    </div>
                </ScrollArea>
            </div>
        </div>
    );
}
