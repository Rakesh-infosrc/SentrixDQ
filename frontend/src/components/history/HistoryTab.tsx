import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { HistoryTimeline, HistoryEntry } from "./HistoryTimeline";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { ScrollArea } from "@/components/ui/scroll-area";
import { format } from "date-fns";
import { cn } from "@/lib/utils";
import { displayRuleName } from "@/lib/rule-display";
import {
    isSkippedRunStatus,
    normalizeRunHistoryStatus,
    runStatusBadgeClassName,
} from "./runStatusStyles";
import {
    History, Clock, User, Zap, Activity, AlertCircle, CheckCircle2,
    BarChart3, Hash, Database, Terminal, Lightbulb
} from "lucide-react";
import { RuleExecutionMetrics } from "@/features/rules/RuleExecutionMetrics";

/** Poll interval when parent enables scheduled-table run-history refresh (ms). */
const SCHEDULED_RUN_HISTORY_POLL_MS = 30_000;

interface HistoryTabProps {
    datasource: string;
    tableName: string;
    rules: any[]; 
    connectionId?: string | null;
    initialFilter?: string | null;
    /** Poll run history while Run History tab is open and table schedule is enabled. */
    scheduledPollActive?: boolean;
    /** Use inline details inside embedded rule rows — avoids nested Sheet portal crashes. */
    detailMode?: "sheet" | "inline";
}

export function HistoryTab({
    datasource,
    tableName,
    rules,
    connectionId,
    initialFilter,
    scheduledPollActive,
    detailMode = "sheet",
}: HistoryTabProps) {
    const [selectedRunId, setSelectedRunId] = React.useState<string | null>(null);
    const [selectedRuleId, setSelectedRuleId] = React.useState<string | null>(null);
    const [statusFilter, setStatusFilter] = React.useState<string | null>(initialFilter || null);
    const [sheetOpen, setSheetOpen] = React.useState(false);

    React.useEffect(() => {
        if (initialFilter) {
            setStatusFilter(initialFilter);
        }
    }, [initialFilter]);

    const historyQuery = useQuery({
        queryKey: ["history", tableName, datasource, connectionId],
        queryFn: () => {
            let url = `/history/table/${encodeURIComponent(tableName)}?datasource=${datasource}`;
            if (connectionId) url += `&connection_id=${connectionId}`;
            return apiGet<any[]>(url);
        },
        enabled: !!tableName,
        staleTime: 15_000,
        // Only poll for scheduled tables while this tab is visible (parent sets scheduledPollActive).
        refetchInterval: scheduledPollActive ? SCHEDULED_RUN_HISTORY_POLL_MS : false,
        refetchIntervalInBackground: false,
        refetchOnWindowFocus: false,
    });

    const runDetailsQuery = useQuery({
        queryKey: ["run-details", selectedRunId, selectedRuleId, connectionId],
        queryFn: () => {
            let url = `/history/run/${selectedRunId}?rule_id=${selectedRuleId}&datasource=${datasource}`;
            if (connectionId) url += `&connection_id=${connectionId}`;
            return apiGet<any>(url);
        },
        enabled: !!selectedRunId && !!selectedRuleId,
        retry: 1,
    });

    const handleEntryClick = (entry: HistoryEntry) => {
        setSelectedRunId(entry.run_id);
        setSelectedRuleId(entry.rule_id);
        if (detailMode === "sheet") {
            setSheetOpen(true);
        }
    };

    const handleSheetOpenChange = (open: boolean) => {
        setSheetOpen(open);
        if (!open) {
            setSelectedRunId(null);
            setSelectedRuleId(null);
        }
    };

    React.useEffect(() => {
        setSheetOpen(false);
        setSelectedRunId(null);
        setSelectedRuleId(null);
    }, [tableName, datasource, connectionId]);

    const runs = historyQuery.data || [];

    // Filter runs to only include those for rules that still exist AND match status filter
    const activeRuleIds = new Set(rules.map(r => r.id));
    const ruleLabelById = React.useMemo(() => {
        const m: Record<string, string> = {};
        for (const r of rules) {
            if (r.id) m[r.id] = r.name || displayRuleName({ rule_id: r.id, expectation: r.expectation, column: r.column });
        }
        return m;
    }, [rules]);

    const runDetailsBody = runDetailsQuery.isLoading ? (
        <div className="flex flex-col gap-4">
            <div className="h-8 w-full bg-muted animate-pulse rounded" />
            <div className="h-32 w-full bg-muted animate-pulse rounded" />
        </div>
    ) : runDetailsQuery.data ? (
        <RunDetailsBody data={runDetailsQuery.data} ruleLabelById={ruleLabelById} />
    ) : selectedRunId ? (
        <div className="text-sm text-muted-foreground">Run details not available.</div>
    ) : null;
    const normalizedStatus = (s: string) => s === "success" ? "PASS" : s === "failed" ? "FAIL" : s.toUpperCase();
    
    const filteredRuns = runs.filter(r => {
        const matchesRule = activeRuleIds.has(r.rule_id);
        if (!statusFilter) return matchesRule;
        // Backend statuses might be success/failed/skipped or PASS/FAIL/SKIPPED
        const s = String(r.status).toLowerCase();
        const f = statusFilter.toLowerCase();
        const matchesStatus =
            s === f ||
            normalizeRunHistoryStatus(s) === normalizeRunHistoryStatus(f);
        return matchesRule && matchesStatus;
    });

    // Calculate summary metrics based on ALL active rules runs (not just filtered ones) for context
    const allActiveRuns = runs.filter(r => activeRuleIds.has(r.rule_id));
    const totalRuns = allActiveRuns.length;
    const successRate = totalRuns > 0
        ? Math.round((allActiveRuns.filter(r => r.status === "success").length / totalRuns) * 100)
        : 0;
    const avgDuration = totalRuns > 0
        ? (allActiveRuns.reduce((acc, r) => acc + (r.duration_seconds || 0), 0) / totalRuns).toFixed(2)
        : "0";

    return (
        <div className="flex flex-col h-full overflow-hidden p-4 space-y-4">
            {/* Filter and Summary */}
            <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2">
                    {statusFilter && (
                        <Badge 
                            variant="secondary" 
                            className={cn(
                                "flex items-center gap-1.5 px-3 py-1 bg-primary/10 text-primary border-primary/20",
                                statusFilter === "failed" && "bg-red-50 text-red-700 border-red-200",
                                statusFilter === "success" && "bg-green-50 text-green-700 border-green-200",
                                statusFilter === "skipped" && "bg-slate-100 text-slate-700 border-slate-200"
                            )}
                        >
                            <span className="text-[10px] uppercase font-bold tracking-wider">Filtered: {statusFilter}</span>
                            <button onClick={() => setStatusFilter(null)} className="hover:text-foreground">
                                <AlertCircle className="h-3 w-3 rotate-45" />
                            </button>
                        </Badge>
                    )}
                </div>
                <div className="text-[10px] text-muted-foreground uppercase font-bold tracking-widest">
                    Showing {filteredRuns.length} of {totalRuns} execution entries
                </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <SummaryCard title="Total Runs" value={totalRuns} icon={<History className="h-4 w-4" />} />
                <SummaryCard
                    title="Success Rate"
                    value={`${successRate}%`}
                    icon={<CheckCircle2 className="h-4 w-4" />}
                    color={successRate > 90 ? "text-green-500" : successRate > 70 ? "text-yellow-500" : "text-red-500"}
                />
                <SummaryCard title="Avg Runtime" value={`${avgDuration}s`} icon={<Clock className="h-4 w-4" />} />
                <SummaryCard title="Rules Tracked" value={rules.length} icon={<Activity className="h-4 w-4" />} />
            </div>

            <Separator />

            {/* Timeline view */}
            <ScrollArea className="flex-1">
                {historyQuery.isLoading ? (
                    <div className="flex items-center justify-center h-40">
                        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary" />
                    </div>
                ) : historyQuery.isError ? (
                    <div className="flex flex-col items-center justify-center h-40 text-center px-4 text-muted-foreground">
                        <AlertCircle className="h-8 w-8 mb-2 text-destructive" />
                        <p className="text-sm font-medium">Could not load run history</p>
                        <p className="text-xs mt-1">Ensure the backend is running on port 8002 and try again.</p>
                    </div>
                ) : (
                    <HistoryTimeline
                        entries={filteredRuns}
                        onEntryClick={handleEntryClick}
                        ruleIds={rules.map(r => r.id)}
                        ruleLabelById={ruleLabelById}
                    />
                )}
            </ScrollArea>

            {detailMode === "inline" && selectedRunId && (
                <div className="rounded-lg border bg-card p-4 space-y-4 max-h-[220px] overflow-y-auto">
                    <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Run details</span>
                        <button
                            type="button"
                            className="text-xs text-muted-foreground hover:text-foreground"
                            onClick={() => {
                                setSelectedRunId(null);
                                setSelectedRuleId(null);
                            }}
                        >
                            Close
                        </button>
                    </div>
                    {runDetailsBody}
                </div>
            )}

            {detailMode === "sheet" && (
            <Sheet open={sheetOpen} onOpenChange={handleSheetOpenChange}>
                {sheetOpen ? (
                <SheetContent className="sm:max-w-md md:max-w-lg overflow-y-auto">
                    <SheetHeader className="mb-6">
                        <div className="flex items-center gap-2 mb-2">
                            <Badge className={runStatusBadgeClassName(runDetailsQuery.data?.status)}>
                                {runDetailsQuery.data?.status || "Loading..."}
                            </Badge>
                            <span className="text-xs text-muted-foreground font-mono">
                                Run ID: {runDetailsQuery.data?.run_id || selectedRunId}
                            </span>
                        </div>
                        <SheetTitle className="text-xl font-bold flex items-center gap-2">
                            <Zap className="h-5 w-5 text-yellow-500" />
                            {(selectedRuleId && ruleLabelById[selectedRuleId]) || (runDetailsQuery.data?.rule_id && ruleLabelById[runDetailsQuery.data.rule_id]) || "Run Details"}
                        </SheetTitle>
                        <SheetDescription>
                            Execution metadata and metrics for this specific rule run.
                        </SheetDescription>
                    </SheetHeader>

                    {runDetailsBody}
                </SheetContent>
                ) : null}
            </Sheet>
            )}
        </div>
    );
}

function RunDetailsBody({
    data,
    ruleLabelById,
}: {
    data: Record<string, any>;
    ruleLabelById: Record<string, string>;
}) {
    return (
        <div className="space-y-6">
            <div className="grid grid-cols-2 gap-y-4 gap-x-6">
                <DetailField
                    label="Rule name"
                    value={ruleLabelById[data.rule_id] || data.rule_id}
                    icon={<Activity className="h-4 w-4" />}
                />
                <DetailField label="Run as" value={data.run_as} icon={<User className="h-4 w-4" />} />
                <DetailField label="Launched" value={data.launch_type} icon={<Terminal className="h-4 w-4" />} />
                <DetailField
                    label="Started"
                    value={data.start_time ? format(new Date(data.start_time), "MMM d, yyyy, hh:mm a") : "—"}
                    icon={<Clock className="h-4 w-4" />}
                />
                <DetailField
                    label="Ended"
                    value={data.end_time ? format(new Date(data.end_time), "MMM d, yyyy, hh:mm a") : "—"}
                    icon={<Clock className="h-4 w-4" />}
                />
                <DetailField
                    label="Duration"
                    value={data.duration_seconds !== undefined ? `${Number(data.duration_seconds).toFixed(2)}s` : "—"}
                    icon={<Clock className="h-4 w-4" />}
                />
                <DetailField label="Status" value={data.status} icon={<Activity className="h-4 w-4" />} />
            </div>

            {data.explanation && (
                <div className="space-y-2">
                    <h4 className="text-sm font-semibold flex items-center gap-2">
                        <Lightbulb className="h-4 w-4 text-amber-500" />
                        Explanation
                    </h4>
                    <div className="bg-amber-50/30 border border-amber-100/50 rounded-lg p-3 text-sm text-foreground leading-relaxed">
                        {data.explanation}
                    </div>
                </div>
            )}

            <Separator />

            <div className="space-y-3">
                <h4 className="text-sm font-semibold flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-blue-500" />
                    Execution Metrics
                </h4>
                <div className="bg-muted/30 rounded-lg p-4 space-y-4">
                    <RuleExecutionMetrics
                        expectation={data.expectation_type}
                        explanation={data.explanation}
                        details={{
                            ...(data.details || data.details_json || {}),
                            rows_checked: data.rows_checked ?? data.total_count,
                            rows_failed: data.rows_failed ?? data.unexpected_count,
                            rows_passed: data.rows_passed,
                        }}
                        isPass={String(data.status || "").toLowerCase() === "success" || String(data.status || "").toUpperCase() === "PASS"}
                    />
                    <MetricBox label="Expectation" value={data.expectation_type} className="col-span-2" />
                    <MetricBox label="Threshold" value={data.threshold_value ?? "None"} className="col-span-2" />
                </div>
            </div>

            {data.error_message && (
                <div className="space-y-2">
                    <h4
                        className={cn(
                            "text-sm font-semibold flex items-center gap-2",
                            isSkippedRunStatus(data.status) ? "text-slate-600" : "text-red-500",
                        )}
                    >
                        <AlertCircle className="h-4 w-4" />
                        {isSkippedRunStatus(data.status) ? "Skip reason" : "Error Message"}
                    </h4>
                    <div
                        className={cn(
                            "rounded-lg p-3 text-xs whitespace-pre-wrap",
                            isSkippedRunStatus(data.status)
                                ? "bg-slate-50/80 border border-slate-200 text-slate-700"
                                : "bg-red-50/50 border border-red-100 font-mono text-red-700",
                        )}
                    >
                        {data.error_message}
                    </div>
                </div>
            )}
        </div>
    );
}

function SummaryCard({ title, value, icon, color }: { title: string; value: string | number; icon: React.ReactNode; color?: string }) {
    return (
        <div className="bg-card border border-border/60 rounded-xl p-3 shadow-sm">
            <div className="flex items-center justify-between mb-1">
                <span className="text-[10px] uppercase font-bold text-muted-foreground tracking-wider">{title}</span>
                <div className="text-muted-foreground opacity-50">{icon}</div>
            </div>
            <div className={cn("text-lg font-bold", color)}>{value}</div>
        </div>
    );
}

function DetailField({ label, value, icon }: { label: string; value: string; icon: React.ReactNode }) {
    return (
        <div className="space-y-1">
            <div className="text-[10px] uppercase font-bold text-muted-foreground flex items-center gap-1.5">
                {icon}
                {label}
            </div>
            <div className="text-sm border-l-2 border-muted pl-2 py-0.5">{value || "—"}</div>
        </div>
    );
}

function MetricBox({ label, value, icon, color, className }: { label: string; value: string | number; icon?: React.ReactNode; color?: string; className?: string }) {
    return (
        <div className={cn("space-y-1", className)}>
            <div className="text-[10px] text-muted-foreground uppercase">{label}</div>
            <div className={cn("text-base font-bold flex items-center gap-2", color)}>
                {icon}
                {value}
            </div>
        </div>
    );
}

