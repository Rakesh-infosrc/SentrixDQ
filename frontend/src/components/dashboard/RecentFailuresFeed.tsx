import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { displayRuleName } from "@/lib/rule-display";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Badge } from "@/components/ui/badge";
import { CircleX, Clock, ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";

export interface FailureItem {
    execution_id: string;
    ts: string;
    datasource: string;
    table_name: string;
    rule_id: string;
    status: string;
    unexpected_count?: number;
    total_count?: number;
    details?: Record<string, unknown>;
}

interface RecentFailuresFeedProps {
    items: FailureItem[];
    isLoading?: boolean;
    onSelectTable?: (id: string) => void;
    className?: string;
}

export function RecentFailuresFeed({
    items,
    isLoading,
    onSelectTable,
    className,
}: RecentFailuresFeedProps) {
    const formatTs = (ts: string) => {
        try {
            const d = new Date(ts);
            return d.toLocaleString(undefined, {
                month: "short",
                day: "numeric",
                hour: "2-digit",
                minute: "2-digit",
            });
        } catch {
            return ts;
        }
    };

    if (isLoading) {
        return (
            <Card className={cn("flex flex-col h-full", className)}>
                <CardHeader className="py-3">
                    <CardTitle className="text-sm font-semibold">Recent Failures</CardTitle>
                </CardHeader>
                <CardContent className="flex-1 overflow-hidden p-0">
                    <div className="space-y-4 p-4">
                        {[1, 2, 3, 4, 5].map((i) => (
                            <div key={i} className="flex items-start gap-3 animate-pulse">
                                <div className="h-8 w-8 rounded-full bg-muted mt-1" />
                                <div className="flex-1 space-y-2">
                                    <div className="h-4 w-3/4 rounded bg-muted" />
                                    <div className="h-3 w-1/2 rounded bg-muted" />
                                </div>
                            </div>
                        ))}
                    </div>
                </CardContent>
            </Card>
        );
    }

    return (
        <Card className={cn("flex flex-col h-full shadow-md", className)}>
            <CardHeader className="py-3 border-b bg-muted/30">
                <div className="flex items-center justify-between">
                    <CardTitle className="text-sm font-semibold flex items-center gap-2">
                        <CircleX className="h-4 w-4 text-destructive" />
                        Recent Rule Failures
                    </CardTitle>
                    <Badge variant="outline" className="text-[10px] font-normal uppercase tracking-wider">
                        Live Feed
                    </Badge>
                </div>
            </CardHeader>
            <CardContent className="flex-1 overflow-hidden p-0">
                <ScrollArea className="h-full">
                    <div className="divide-y">
                        {items.map((item, idx) => (
                            <div
                                key={`${item.execution_id}-${item.rule_id}-${idx}`}
                                className="group flex flex-col p-3 hover:bg-muted/50 transition-colors"
                            >
                                <div className="flex items-start justify-between gap-2 mb-1">
                                    <div className="min-w-0">
                                        <p className="text-xs font-bold text-destructive truncate flex items-center gap-1">
                                            {displayRuleName({ rule_id: item.rule_id, rule_name: (item as { rule_name?: string }).rule_name })}
                                        </p>
                                        <p className="text-[11px] font-medium text-foreground truncate mt-0.5">
                                            {item.table_name}
                                        </p>
                                    </div>
                                    {onSelectTable && (
                                        <button
                                            onClick={() => onSelectTable(`${item.datasource}:${item.table_name}`)}
                                            className="opacity-0 group-hover:opacity-100 p-1 hover:bg-muted rounded transition-all"
                                            title="View Table Health"
                                        >
                                            <ExternalLink className="h-3 w-3 text-muted-foreground" />
                                        </button>
                                    )}
                                </div>

                                <div className="flex items-center justify-between mt-2">
                                    <div className="flex items-center gap-2 text-[10px] text-muted-foreground">
                                        <div className="flex items-center gap-1">
                                            <Clock className="h-3 w-3" />
                                            {formatTs(item.ts)}
                                        </div>
                                        <span>•</span>
                                        <span className="uppercase text-[9px] font-semibold">{item.datasource}</span>
                                    </div>

                                    {item.unexpected_count != null && (
                                        <div className="text-[10px] font-semibold text-destructive tabular-nums">
                                            {item.unexpected_count.toLocaleString()} failures
                                        </div>
                                    )}
                                </div>
                            </div>
                        ))}

                        {items.length === 0 && (
                            <div className="p-8 text-center">
                                <p className="text-xs text-muted-foreground">No recent failures found.</p>
                                <p className="text-[10px] text-muted-foreground mt-1">Everything looks healthy!</p>
                            </div>
                        )}
                    </div>
                </ScrollArea>
            </CardContent>
        </Card>
    );
}
