import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Database, ShieldAlert, Zap, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import type { GlobalSummaryResponse } from "@/lib/api-scoring";

interface GlobalExecutiveSummaryProps {
    data: GlobalSummaryResponse | null;
    isLoading?: boolean;
    className?: string;
}

export function GlobalExecutiveSummary({
    data,
    isLoading,
    className,
}: GlobalExecutiveSummaryProps) {
    if (isLoading) {
        return (
            <div className={cn("grid grid-cols-2 gap-3 sm:grid-cols-4", className)}>
                {[1, 2, 3, 4].map((i) => (
                    <Card key={i} className="shadow-md animate-pulse">
                        <CardHeader className="pb-1">
                            <div className="h-4 w-24 rounded bg-muted" />
                        </CardHeader>
                        <CardContent>
                            <div className="h-8 w-16 rounded bg-muted" />
                        </CardContent>
                    </Card>
                ))}
            </div>
        );
    }

    const avgScore = data?.avg_dq_score ?? 0;
    const status = avgScore >= 90 ? "healthy" : avgScore >= 80 ? "warning" : "critical";

    return (
        <div className={cn("grid grid-cols-2 gap-3 sm:grid-cols-4", className)}>
            <Card className="shadow-md border-l-4 border-l-primary hover:shadow-lg transition-shadow">
                <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-1">
                    <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Global DQ Health</CardTitle>
                    <ShieldAlert className={cn("h-4 w-4", status === "healthy" ? "text-green-500" : status === "warning" ? "text-amber-500" : "text-destructive")} />
                </CardHeader>
                <CardContent className="flex items-end justify-between">
                    <div className="flex items-baseline gap-1">
                        <span className="text-3xl font-bold tabular-nums">{Math.round(avgScore)}%</span>
                    </div>
                    <Badge variant={status === "healthy" ? "default" : status === "warning" ? "secondary" : "destructive"}>
                        {status === "healthy" ? "Good" : status === "warning" ? "Needs Attention" : "Critical"}
                    </Badge>
                </CardContent>
            </Card>

            <Card className="shadow-md hover:shadow-lg transition-shadow">
                <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-1">
                    <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Monitored Tables</CardTitle>
                    <Database className="h-4 w-4 text-primary opacity-70" />
                </CardHeader>
                <CardContent>
                    <span className="text-3xl font-bold tabular-nums">{data?.total_tables ?? 0}</span>
                    <p className="text-[10px] text-muted-foreground mt-1">Across all connections</p>
                </CardContent>
            </Card>

            <Card className="shadow-md hover:shadow-lg transition-shadow">
                <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-1">
                    <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Failures (24h)</CardTitle>
                    <Zap className="h-4 w-4 text-amber-500" />
                </CardHeader>
                <CardContent>
                    <span className="text-3xl font-bold tabular-nums">{data?.total_fail_count_24h ?? 0}</span>
                    <p className="text-[10px] text-muted-foreground mt-1 text-amber-600 font-medium">Requiring inspection</p>
                </CardContent>
            </Card>

            <Card className="shadow-md hover:shadow-lg transition-shadow">
                <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-1">
                    <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Open Anomalies</CardTitle>
                    <Search className="h-4 w-4 text-destructive opacity-70" />
                </CardHeader>
                <CardContent>
                    <span className="text-3xl font-bold tabular-nums">{data?.total_anomalies_open ?? 0}</span>
                    <p className="text-[10px] text-muted-foreground mt-1">AI detected issues</p>
                </CardContent>
            </Card>
        </div>
    );
}
