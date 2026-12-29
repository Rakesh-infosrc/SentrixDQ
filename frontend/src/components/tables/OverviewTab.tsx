import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import {
    Table as TableIcon, Layout, Shield,
    Activity, Info, Loader2, Sparkles, Search,
    TrendingUp, TrendingDown, Minus, Download
} from "lucide-react";
import { TableTrendResp } from "@/pages/TablesRules";
import { profileLiveTable } from "@/features/suggest-rules/api-suggest-rules";
import {
    getTableScoreLatest,
    getTableScoreHistory,
    getRulesScoresLatest,
} from "@/lib/api-scoring";
import { downloadCsv, downloadJson } from "@/lib/export-utils";
import { toast } from "@/hooks/use-toast";
import {
    BarChart, Bar, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend
} from "recharts";
import { AnalyticsCylinderIcon, AnalyticsGraphCardIcon } from "@/components/icons/CustomIcons";

interface ColumnDetail {
    name: string;
    type?: string;
    is_partition?: boolean;
    is_cluster?: boolean;
}

interface OverviewTabProps {
    datasource: string;
    tableName: string;
    connectionId?: string | null;
    columnsCount: number;
    columnDetails?: ColumnDetail[];
    rulesCount: number;
    trendData?: TableTrendResp;
    onBarClick?: (status: string) => void;
}

export function OverviewTab({
    datasource,
    tableName,
    connectionId,
    columnsCount,
    columnDetails = [],
    rulesCount,
    trendData,
    onBarClick
}: OverviewTabProps) {
    const safeTableName = tableName || "";
    const formattedTable = safeTableName.split('.').pop() || safeTableName;
    const [colSearch, setColSearch] = React.useState("");
    const [profileStats, setProfileStats] = React.useState<{
        row_count?: number;
        columns?: Record<string, {
            dtype?: string;
            null_pct?: number;
            distinct_count?: number;
            numeric_min?: number | null;
            numeric_max?: number | null;
            is_numeric?: boolean;
        }>;
    } | null>(null);

    React.useEffect(() => {
        setProfileStats(null);
        setColSearch("");
    }, [datasource, tableName, connectionId]);

    const profileMut = useMutation({
        mutationFn: () =>
            profileLiveTable({
                tableName,
                datasource,
                connectionId: connectionId ?? undefined,
                sampleLimit: 5000,
            }),
        onSuccess: (resp) => {
            setProfileStats((resp.profiling_summary as typeof profileStats) ?? null);
            toast({ title: "Live column profile loaded" });
        },
        onError: (e: unknown) =>
            toast({ title: "Live profile failed", description: String(e), variant: "destructive" }),
    });

    const mergedColumns = React.useMemo(() => {
        const statsCols = profileStats?.columns ?? {};
        const names = new Set<string>([
            ...columnDetails.map((c) => c.name),
            ...Object.keys(statsCols),
        ]);
        const detailsMap = new Map(columnDetails.map((c) => [c.name, c]));
        return Array.from(names)
            .filter((n) => !colSearch.trim() || n.toLowerCase().includes(colSearch.toLowerCase()))
            .map((name) => {
                const det = detailsMap.get(name);
                const st = statsCols[name];
                return {
                    name,
                    type: det?.type || st?.dtype || "unknown",
                    isPartition: !!det?.is_partition,
                    isCluster: !!det?.is_cluster,
                    nullPct: st?.null_pct,
                    distinctCount: st?.distinct_count,
                    minVal: st?.numeric_min,
                    maxVal: st?.numeric_max,
                };
            });
    }, [columnDetails, profileStats, colSearch]);

    const latestScoreQuery = useQuery({
        queryKey: ["table-score-latest", datasource, tableName, connectionId ?? ""],
        queryFn: () => getTableScoreLatest(datasource, tableName, connectionId),
        enabled: !!tableName && !!datasource,
        staleTime: 30_000,
        retry: false,
    });

    const scoreHistoryQuery = useQuery({
        queryKey: ["table-score-history", datasource, tableName, 30, connectionId ?? ""],
        queryFn: () => getTableScoreHistory(datasource, tableName, 30, connectionId),
        enabled: !!tableName && !!datasource,
        staleTime: 30_000,
        retry: false,
    });

    const rulesScoresQuery = useQuery({
        queryKey: ["table-rules-scores-latest", datasource, tableName, connectionId ?? ""],
        queryFn: () => getRulesScoresLatest(datasource, tableName, connectionId),
        enabled: !!tableName && !!datasource,
        staleTime: 30_000,
        retry: false,
    });

    const scorecardSummary = React.useMemo(() => {
        const series = scoreHistoryQuery.data?.series ?? [];
        const latestSeriesScore = series.length > 0 ? Number(series[0].table_score) : null;
        const previousSeriesScore = series.length > 1 ? Number(series[1].table_score) : null;
        const currentScore =
            latestScoreQuery.data?.table_score != null
                ? Number(latestScoreQuery.data.table_score)
                : latestSeriesScore;
        const delta =
            currentScore != null && previousSeriesScore != null
                ? Math.round((currentScore - previousSeriesScore) * 10) / 10
                : null;
        const avg30d =
            series.length > 0
                ? Math.round((series.reduce((sum, item) => sum + Number(item.table_score || 0), 0) / series.length) * 10) / 10
                : null;
        const scoreSeriesAsc = [...series]
            .slice(0, 30)
            .reverse()
            .map((pt, idx) => ({
                label: pt.date ? String(pt.date).slice(5, 16).replace("T", " ") : `#${idx + 1}`,
                score: Number(pt.table_score ?? 0),
                failed: Number(pt.failed_total_count ?? 0),
            }));
        const ruleScores = rulesScoresQuery.data?.rules ?? [];
        const passedRules = ruleScores.filter((r) => String(r.status).toUpperCase() === "PASS").length;
        const failedRules = ruleScores.filter((r) => {
            const s = String(r.status).toUpperCase();
            return s === "FAIL" || s === "ERROR";
        }).length;
        return {
            currentScore,
            previousSeriesScore,
            delta,
            avg30d,
            runCount30d: series.length,
            scoreSeriesAsc,
            ruleScores,
            passedRules,
            failedRules,
            lastExecutionTs:
                latestScoreQuery.data?.last_execution_ts ??
                (series[0]?.date ? String(series[0].date) : null),
            metricScores: latestScoreQuery.data?.metric_scores ?? {},
            severityScores: latestScoreQuery.data?.severity_scores ?? {},
        };
    }, [latestScoreQuery.data, scoreHistoryQuery.data, rulesScoresQuery.data]);

    const chartData = React.useMemo(() => {
        if (!trendData?.stats_trend) return [];
        return trendData.stats_trend.map(d => ({
            ...d,
            formattedDate: d.date.split('-').slice(1).join('/')
        }));
    }, [trendData]);

    return (
        <div className="p-4 space-y-6 animate-in fade-in duration-500">
            {/* Top row: Status Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <Card className="bento-card bento-aura-cyan border-sky-200/60">
                    <CardHeader className="pb-2">
                        <CardTitle className="text-xs font-semibold text-slate-600 uppercase tracking-wider flex items-center gap-2">
                            <Layout className="h-3.5 w-3.5 text-sky-600" />
                            Table Schema
                        </CardTitle>
                    </CardHeader>
                    <CardContent>
                        <div className="flex items-center justify-between">
                            <div className="space-y-1">
                                <div className="text-3xl font-extrabold tracking-tight text-slate-900">{columnsCount}</div>
                                <div className="text-[11px] text-slate-600 font-semibold">Total Columns</div>
                            </div>
                            <div className="h-11 w-11 rounded-full bg-white/90 shadow-sm flex items-center justify-center">
                                <AnalyticsCylinderIcon className="h-7 w-7" />
                            </div>
                        </div>
                    </CardContent>
                </Card>

                <Card className="bento-card bento-aura-mint border-teal-200/60">
                    <CardHeader className="pb-2">
                        <CardTitle className="text-xs font-semibold text-slate-600 uppercase tracking-wider flex items-center gap-2">
                            <Activity className="h-3.5 w-3.5 text-teal-600" />
                            Monitoring
                        </CardTitle>
                    </CardHeader>
                    <CardContent>
                        <div className="flex items-center justify-between">
                            <div className="space-y-1">
                                <div className="text-3xl font-extrabold tracking-tight text-slate-900">{rulesCount}</div>
                                <div className="text-[11px] text-slate-600 font-semibold">Active Rules</div>
                            </div>
                            <div className="h-11 w-11 rounded-full bg-white/90 shadow-sm flex items-center justify-center">
                                <AnalyticsGraphCardIcon className="h-7 w-7" />
                            </div>
                        </div>
                    </CardContent>
                </Card>
            </div>

            {/* Table Quality Scorecard, Historical Comparison & Export */}
            <Card className="shadow-sm border-slate-200/80">
                <CardHeader className="pb-3 flex flex-row items-center justify-between gap-2 flex-wrap">
                    <div>
                        <CardTitle className="text-sm font-semibold flex items-center gap-2">
                            <Shield className="h-4 w-4 text-emerald-600" />
                            Table Quality Scorecard &amp; Historical Comparison
                        </CardTitle>
                        <p className="text-xs text-muted-foreground mt-0.5">
                            Latest table quality score, run-over-run delta, 30-day score trajectory, and exportable DQ report.
                        </p>
                    </div>
                    <div className="flex items-center gap-2">
                        <Button
                            size="sm"
                            variant="outline"
                            className="h-8 text-xs gap-1.5"
                            disabled={scorecardSummary.currentScore == null && scorecardSummary.ruleScores.length === 0}
                            onClick={() => {
                                const slug = (safeTableName || "table").replace(/[^a-zA-Z0-9._-]/g, "_");
                                if (scorecardSummary.ruleScores.length > 0) {
                                    downloadCsv(
                                        `${slug}-dq-report-${new Date().toISOString().slice(0, 10)}.csv`,
                                        [
                                            "table_name",
                                            "datasource",
                                            "connection_id",
                                            "table_score",
                                            "run_delta",
                                            "avg_30d_score",
                                            "rule_id",
                                            "status",
                                            "severity",
                                            "metric_group",
                                            "rule_score",
                                            "unexpected_count",
                                            "total_count",
                                            "last_execution_ts",
                                        ],
                                        scorecardSummary.ruleScores.map((r) => [
                                            safeTableName,
                                            datasource,
                                            connectionId ?? "",
                                            scorecardSummary.currentScore ?? "",
                                            scorecardSummary.delta ?? "",
                                            scorecardSummary.avg30d ?? "",
                                            r.rule_id,
                                            r.status,
                                            r.severity ?? "",
                                            r.metric_group ?? "",
                                            r.rule_score ?? "",
                                            r.unexpected_count ?? "",
                                            r.total_count ?? "",
                                            r.last_execution_ts ?? scorecardSummary.lastExecutionTs ?? "",
                                        ]),
                                    );
                                } else {
                                    downloadCsv(
                                        `${slug}-score-history-${new Date().toISOString().slice(0, 10)}.csv`,
                                        ["table_name", "datasource", "connection_id", "execution_ts", "table_score", "failed_total_count", "failed_high_count"],
                                        (scoreHistoryQuery.data?.series ?? []).map((s) => [
                                            safeTableName,
                                            datasource,
                                            connectionId ?? "",
                                            s.date,
                                            s.table_score,
                                            s.failed_total_count,
                                            s.failed_high_count,
                                        ]),
                                    );
                                }
                            }}
                        >
                            <Download className="h-3.5 w-3.5" />
                            Export CSV
                        </Button>
                        <Button
                            size="sm"
                            variant="outline"
                            className="h-8 text-xs gap-1.5"
                            disabled={scorecardSummary.currentScore == null && scorecardSummary.scoreSeriesAsc.length === 0}
                            onClick={() => {
                                const slug = (safeTableName || "table").replace(/[^a-zA-Z0-9._-]/g, "_");
                                downloadJson(`${slug}-dq-scorecard-${new Date().toISOString().slice(0, 10)}.json`, {
                                    generated_at: new Date().toISOString(),
                                    datasource,
                                    connection_id: connectionId ?? null,
                                    table_name: safeTableName,
                                    scorecard: {
                                        current_score: scorecardSummary.currentScore,
                                        previous_score: scorecardSummary.previousSeriesScore,
                                        delta: scorecardSummary.delta,
                                        avg_30d_score: scorecardSummary.avg30d,
                                        runs_30d: scorecardSummary.runCount30d,
                                        last_execution_ts: scorecardSummary.lastExecutionTs,
                                        metric_scores: scorecardSummary.metricScores,
                                        severity_scores: scorecardSummary.severityScores,
                                    },
                                    score_history: scoreHistoryQuery.data?.series ?? [],
                                    latest_rule_scores: scorecardSummary.ruleScores,
                                });
                            }}
                        >
                            <Download className="h-3.5 w-3.5" />
                            Export JSON
                        </Button>
                    </div>
                </CardHeader>
                <CardContent className="space-y-4">
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                        <div className="rounded-xl border bg-slate-50/70 p-3">
                            <div className="text-[10px] font-bold uppercase text-muted-foreground">Latest Quality Score</div>
                            <div className="mt-1 text-2xl font-extrabold tabular-nums text-slate-900">
                                {scorecardSummary.currentScore != null ? `${scorecardSummary.currentScore.toFixed(1)}%` : "—"}
                            </div>
                        </div>
                        <div className="rounded-xl border bg-slate-50/70 p-3">
                            <div className="text-[10px] font-bold uppercase text-muted-foreground">vs Previous Run</div>
                            <div className="mt-1 flex items-center gap-1.5 text-lg font-bold tabular-nums">
                                {scorecardSummary.delta == null ? (
                                    <span className="text-muted-foreground text-sm">Baseline run</span>
                                ) : scorecardSummary.delta > 0 ? (
                                    <span className="text-emerald-600 inline-flex items-center gap-1">
                                        <TrendingUp className="h-4 w-4" /> +{scorecardSummary.delta.toFixed(1)}%
                                    </span>
                                ) : scorecardSummary.delta < 0 ? (
                                    <span className="text-red-600 inline-flex items-center gap-1">
                                        <TrendingDown className="h-4 w-4" /> {scorecardSummary.delta.toFixed(1)}%
                                    </span>
                                ) : (
                                    <span className="text-slate-600 inline-flex items-center gap-1">
                                        <Minus className="h-4 w-4" /> 0.0%
                                    </span>
                                )}
                            </div>
                        </div>
                        <div className="rounded-xl border bg-slate-50/70 p-3">
                            <div className="text-[10px] font-bold uppercase text-muted-foreground">30-Day Avg ({scorecardSummary.runCount30d} runs)</div>
                            <div className="mt-1 text-2xl font-extrabold tabular-nums text-slate-900">
                                {scorecardSummary.avg30d != null ? `${scorecardSummary.avg30d.toFixed(1)}%` : "—"}
                            </div>
                        </div>
                        <div className="rounded-xl border bg-slate-50/70 p-3">
                            <div className="text-[10px] font-bold uppercase text-muted-foreground">Latest Rule Outcomes</div>
                            <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">
                                {scorecardSummary.ruleScores.length > 0 ? (
                                    <span>
                                        <span className="text-emerald-600">{scorecardSummary.passedRules} PASS</span>
                                        {" · "}
                                        <span className={scorecardSummary.failedRules > 0 ? "text-red-600" : "text-muted-foreground"}>
                                            {scorecardSummary.failedRules} FAIL
                                        </span>
                                    </span>
                                ) : (
                                    <span className="text-muted-foreground">{rulesCount} configured</span>
                                )}
                            </div>
                        </div>
                    </div>

                    {(Object.keys(scorecardSummary.metricScores).length > 0 || Object.keys(scorecardSummary.severityScores).length > 0) && (
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                            {Object.entries(scorecardSummary.metricScores).map(([metric, val]) => (
                                <Badge key={`m-${metric}`} variant="secondary" className="text-[10px] font-semibold">
                                    {metric}: {Number(val).toFixed(1)}%
                                </Badge>
                            ))}
                            {Object.entries(scorecardSummary.severityScores).map(([sev, val]) => (
                                <Badge key={`s-${sev}`} variant="outline" className="text-[10px] font-semibold">
                                    {sev}: {Number(val).toFixed(1)}%
                                </Badge>
                            ))}
                        </div>
                    )}

                    {scorecardSummary.scoreSeriesAsc.length > 0 && (
                        <div className="h-[180px] w-full pt-1">
                            <ResponsiveContainer width="100%" height="100%">
                                <AreaChart data={scorecardSummary.scoreSeriesAsc} margin={{ top: 8, right: 12, left: -20, bottom: 0 }}>
                                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
                                    <XAxis dataKey="label" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
                                    <YAxis domain={[0, 100]} tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
                                    <Tooltip contentStyle={{ borderRadius: "8px", border: "1px solid hsl(var(--border))", fontSize: "11px" }} />
                                    <Area
                                        type="monotone"
                                        dataKey="score"
                                        name="Quality Score %"
                                        stroke="#0ea5e9"
                                        fill="#bae6fd"
                                        fillOpacity={0.45}
                                        strokeWidth={2}
                                        dot={{ r: 3 }}
                                    />
                                </AreaChart>
                            </ResponsiveContainer>
                        </div>
                    )}
                </CardContent>
            </Card>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Trend Chart */}
                <Card className="shadow-sm">
                    <CardHeader className="pb-0 flex flex-row items-center justify-between">
                        <CardTitle className="text-sm font-semibold flex items-center gap-2">
                            <Activity className="h-4 w-4 text-primary" />
                            Rule Execution Trend (7 Days)
                        </CardTitle>
                        <div className="text-[10px] text-muted-foreground uppercase font-bold bg-muted px-2 py-0.5 rounded">
                            Click bars to filter history
                        </div>
                    </CardHeader>
                    <CardContent className="h-[250px] pt-4">
                        {chartData.length > 0 ? (
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={chartData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
                                    <XAxis
                                        dataKey="formattedDate"
                                        tick={{ fontSize: 10 }}
                                        axisLine={false}
                                        tickLine={false}
                                    />
                                    <YAxis
                                        tick={{ fontSize: 10 }}
                                        axisLine={false}
                                        tickLine={false}
                                    />
                                    <Tooltip
                                        cursor={{ fill: 'hsl(var(--muted)/0.2)' }}
                                        contentStyle={{ borderRadius: '8px', border: '1px solid hsl(var(--border))', fontSize: '11px' }}
                                    />
                                    <Legend iconType="circle" wrapperStyle={{ fontSize: '10px', paddingTop: '10px' }} />
                                    <Bar 
                                        dataKey="pass_count" 
                                        name="Passed" 
                                        stackId="a" 
                                        fill="#10b981" 
                                        radius={[0, 0, 0, 0]} 
                                        onClick={() => onBarClick?.('success')}
                                        cursor="pointer"
                                    />
                                    <Bar 
                                        dataKey="fail_count" 
                                        name="Failed" 
                                        stackId="a" 
                                        fill="#ef4444" 
                                        radius={[0, 0, 0, 0]} 
                                        onClick={() => onBarClick?.('failed')}
                                        cursor="pointer"
                                    />
                                    <Bar 
                                        dataKey="skip_count" 
                                        name="Skipped" 
                                        stackId="a" 
                                        fill="#94a3b8" 
                                        radius={[0, 0, 0, 0]} 
                                        onClick={() => onBarClick?.('skipped')}
                                        cursor="pointer"
                                    />
                                </BarChart>
                            </ResponsiveContainer>
                        ) : (
                            <div className="h-full flex flex-col items-center justify-center text-muted-foreground border-2 border-dashed rounded-lg">
                                <div className="bg-muted p-2 rounded-full mb-2">
                                    <Activity className="h-5 w-5" />
                                </div>
                                <p className="text-xs">Insufficient history for trend analysis</p>
                            </div>
                        )}
                    </CardContent>
                </Card>

                {/* Info Card */}
                <Card className="shadow-sm">
                    <CardHeader className="pb-2">
                        <CardTitle className="text-sm font-semibold flex items-center gap-2">
                            <Info className="h-4 w-4 text-blue-500" />
                            Entity Information
                        </CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-4">
                        <div className="grid grid-cols-2 gap-4">
                            <InfoItem label="Table Name" value={formattedTable} />
                            <InfoItem label="Full Path" value={safeTableName} />
                            <InfoItem label="Warehouse" value={datasource || ""} />
                            <InfoItem label="Environment" value="Production" />
                        </div>
                        <Separator />
                        <div className="space-y-2">
                            <div className="text-[10px] text-muted-foreground uppercase font-bold">Metadata</div>
                            <p className="text-xs text-muted-foreground leading-relaxed">
                                This table is currently being monitored for data quality issues.
                                Any anomalies detected will be alerted via the configured channels.
                            </p>
                        </div>
                    </CardContent>
                </Card>
            </div>

            {/* Live Column Schema & Profile Explorer */}
            <Card className="shadow-sm">
                <CardHeader className="pb-3 flex flex-row items-center justify-between gap-2 flex-wrap">
                    <div>
                        <CardTitle className="text-sm font-semibold flex items-center gap-2">
                            <TableIcon className="h-4 w-4 text-indigo-600" />
                            Column Schema &amp; Live Profile Explorer
                            {typeof profileStats?.row_count === "number" && (
                                <Badge variant="secondary" className="text-[10px]">
                                    {profileStats.row_count.toLocaleString()} rows
                                </Badge>
                            )}
                        </CardTitle>
                        <p className="text-xs text-muted-foreground mt-0.5">
                            Inspect physical column types or run a bounded SQL sample to compute null rates, distinct counts, and numeric bounds.
                        </p>
                    </div>
                    <div className="flex items-center gap-2">
                        <div className="relative">
                            <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-2.5 top-2.5" />
                            <Input
                                value={colSearch}
                                onChange={(e) => setColSearch(e.target.value)}
                                placeholder="Filter columns..."
                                className="h-8 pl-8 w-44 text-xs"
                            />
                        </div>
                        <Button
                            size="sm"
                            variant="outline"
                            className="h-8 text-xs"
                            onClick={() => profileMut.mutate()}
                            disabled={!tableName || profileMut.isPending}
                        >
                            {profileMut.isPending ? (
                                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                            ) : (
                                <Sparkles className="mr-1.5 h-3.5 w-3.5 text-indigo-600" />
                            )}
                            Profile Live Stats
                        </Button>
                    </div>
                </CardHeader>
                <CardContent className="p-0">
                    {mergedColumns.length === 0 ? (
                        <div className="p-6 text-center text-xs text-muted-foreground">
                            No column metadata loaded yet.
                        </div>
                    ) : (
                        <div className="overflow-x-auto max-h-72 border-t bg-white">
                            <table className="w-full text-xs text-left border-collapse">
                                <thead className="bg-slate-100 sticky top-0 z-20 border-b border-slate-200 text-[10px] uppercase text-slate-700">
                                    <tr>
                                        <th className="sticky top-0 z-20 bg-slate-100 px-4 py-2.5 border-b border-slate-200">Column</th>
                                        <th className="sticky top-0 z-20 bg-slate-100 px-4 py-2.5 border-b border-slate-200">Data Type</th>
                                        <th className="sticky top-0 z-20 bg-slate-100 px-4 py-2.5 border-b border-slate-200">Null %</th>
                                        <th className="sticky top-0 z-20 bg-slate-100 px-4 py-2.5 border-b border-slate-200">Distinct (Sample)</th>
                                        <th className="sticky top-0 z-20 bg-slate-100 px-4 py-2.5 border-b border-slate-200">Min – Max</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y">
                                    {mergedColumns.map((c) => (
                                        <tr key={c.name} className="hover:bg-muted/20">
                                            <td className="px-4 py-2 font-medium flex items-center gap-1.5">
                                                <span>{c.name}</span>
                                                {c.isPartition && <Badge variant="outline" className="text-[9px]">PART</Badge>}
                                                {c.isCluster && <Badge variant="outline" className="text-[9px]">Z-ORD</Badge>}
                                            </td>
                                            <td className="px-4 py-2 font-mono text-[11px] text-muted-foreground">{c.type}</td>
                                            <td className="px-4 py-2 tabular-nums">
                                                {c.nullPct != null ? `${(c.nullPct * 100).toFixed(1)}%` : "—"}
                                            </td>
                                            <td className="px-4 py-2 tabular-nums">
                                                {c.distinctCount != null ? c.distinctCount.toLocaleString() : "—"}
                                            </td>
                                            <td className="px-4 py-2 tabular-nums text-muted-foreground">
                                                {c.minVal != null && c.maxVal != null ? `${c.minVal} – ${c.maxVal}` : "—"}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}

function InfoItem({ label, value }: { label: string; value: string }) {
    return (
        <div className="space-y-1">
            <div className="text-[10px] text-muted-foreground uppercase font-bold">{label}</div>
            <div className="text-xs font-medium truncate" title={value}>{value}</div>
        </div>
    );
}
