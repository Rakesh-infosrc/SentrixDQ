import * as React from "react";
import { format } from "date-fns";
import { cn } from "@/lib/utils";
import {
    Tooltip,
    TooltipContent,
    TooltipProvider,
    TooltipTrigger,
} from "@/components/ui/tooltip";
import { normalizeRunHistoryStatus, runStatusTooltipClassName } from "./runStatusStyles";

export interface HistoryEntry {
    run_id: string;
    rule_id: string;
    status: "success" | "failed" | "running" | "skipped";
    start_time: string;
    duration_seconds: number | null;
    expectation_type?: string;
    rows_checked?: number;
    rows_failed?: number;
    explanation?: string;
}

interface HistoryTimelineProps {
    entries: HistoryEntry[];
    onEntryClick: (entry: HistoryEntry) => void;
    ruleIds: string[];
    /** rule_id → business display name (never show raw rule_id to users). */
    ruleLabelById?: Record<string, string>;
}

const STATUS_COLORS = {
    success: "bg-green-500 hover:bg-green-600",
    failed: "bg-red-500 hover:bg-red-600",
    running: "bg-yellow-400 hover:bg-yellow-500 animate-pulse",
    skipped: "bg-gray-400 hover:bg-gray-500",
};

export function HistoryTimeline({ entries, onEntryClick, ruleIds, ruleLabelById }: HistoryTimelineProps) {
    const labelFor = (ruleId: string) => ruleLabelById?.[ruleId]?.trim() || ruleId;
    // Group entries by rule_id, ensuring all ruleIds are present
    const grouped = React.useMemo(() => {
        const map = new Map<string, HistoryEntry[]>();
        // Pre-fill with all expected rule IDs
        ruleIds.forEach(id => map.set(id, []));

        entries.forEach((e) => {
            if (!map.has(e.rule_id)) map.set(e.rule_id, []);
            map.get(e.rule_id)!.push(e);
        });
        return Array.from(map.entries());
    }, [entries, ruleIds]);

    if (ruleIds.length === 0 && entries.length === 0) {
        return (
            <div className="flex h-32 items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground">
                No rules defined or execution history found for this table.
            </div>
        );
    }

    return (
        <div className="space-y-6 py-4">
            {grouped.map(([ruleId, ruleEntries]) => (
                <div key={ruleId} className="space-y-2">
                    <div className="flex items-center justify-between px-1">
                        <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                            {labelFor(ruleId)}
                        </span>
                        <span className="text-[10px] text-muted-foreground italic">
                            Showing last {ruleEntries.length} runs
                        </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5 p-2 rounded-md bg-muted/30 border border-border/50">
                        <TooltipProvider delayDuration={100}>
                            {ruleEntries.length > 0 ? (
                                ruleEntries.map((entry) => (
                                    <Tooltip key={entry.run_id}>
                                        <TooltipTrigger asChild>
                                            <button
                                                type="button"
                                                onClick={() => onEntryClick(entry)}
                                                className={cn(
                                                    "w-2.5 h-10 rounded-sm transition-all transform hover:scale-110 cursor-pointer",
                                                    STATUS_COLORS[
                                                        normalizeRunHistoryStatus(entry.status) as keyof typeof STATUS_COLORS
                                                    ] || "bg-gray-200"
                                                )}
                                            />
                                        </TooltipTrigger>
                                        <TooltipContent side="top" className="p-3 text-xs space-y-1 shadow-xl border-border">
                                            <div className="font-bold flex items-center justify-between gap-4">
                                                <span>{labelFor(entry.rule_id)}</span>
                                                <span className={runStatusTooltipClassName(entry.status)}>
                                                    {normalizeRunHistoryStatus(entry.status) === "success"
                                                      ? "SUCCESS"
                                                      : normalizeRunHistoryStatus(entry.status) === "failed"
                                                        ? "FAILED"
                                                        : entry.status}
                                                </span>
                                            </div>
                                            <div className="text-muted-foreground">
                                                {format(new Date(entry.start_time), "MMM d, HH:mm:ss")}
                                            </div>
                                            {entry.duration_seconds !== null && (
                                                <div className="flex justify-between gap-4">
                                                    <span className="text-muted-foreground">Duration:</span>
                                                    <span className="font-mono">{entry.duration_seconds.toFixed(2)}s</span>
                                                </div>
                                            )}
                                            {entry.explanation && (
                                                <div className="pt-1.5 mt-1.5 border-t border-border/50 text-foreground italic leading-relaxed">
                                                    {entry.explanation}
                                                </div>
                                            )}
                                            <div className="pt-1 text-[10px] text-blue-500 font-medium">Click for details</div>
                                        </TooltipContent>
                                    </Tooltip>
                                ))
                            ) : (
                                <div className="text-[10px] text-muted-foreground italic py-2 px-1">No execution history for this rule</div>
                            )}
                        </TooltipProvider>
                    </div>
                </div>
            ))}

            {/* Legend */}
            <div className="flex items-center gap-4 pt-4 border-t border-border/50">
                <LegendItem color="bg-green-500" label="Success" />
                <LegendItem color="bg-red-500" label="Failed" />
                <LegendItem color="bg-yellow-400" label="Running" />
                <LegendItem color="bg-gray-400" label="Skipped" />
            </div>
        </div>
    );
}

function LegendItem({ color, label }: { color: string; label: string }) {
    return (
        <div className="flex items-center gap-1.5">
            <div className={cn("w-2 h-4 rounded-sm", color)} />
            <span className="text-[10px] font-medium text-muted-foreground uppercase">{label}</span>
        </div>
    );
}
