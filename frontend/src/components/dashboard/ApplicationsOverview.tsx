import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Layers, ShieldAlert, Info, ArrowRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { useNavigate } from "react-router-dom";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

interface AppData {
    app_id: str;
    name: str;
    health_score: number;
    risk_score: number;
    avg_risk_score: number;
    incident_count: number;
    total_tables_count: number;
    monitored_tables_count: number;
    team_owner_id?: string;
    team_name?: string;
}

interface ApplicationsOverviewProps {
    apps: AppData[];
    isLoading: boolean;
    /** Max height for scrollable table body (Discovery Feed tab). */
    scrollMaxHeight?: string;
}

export function ApplicationsOverview({
    apps,
    isLoading,
    scrollMaxHeight = "max-h-[220px]",
}: ApplicationsOverviewProps) {
    const navigate = useNavigate();

    return (
        <Card className="shadow-none border border-border/60 rounded-xl overflow-hidden bg-white dark:bg-card flex flex-col min-h-0">
            <CardHeader className="shrink-0 bg-muted/10 px-4 py-3 border-b border-border/60 flex flex-row items-center justify-between">
                <CardTitle className="text-[12px] font-bold uppercase tracking-widest text-foreground flex items-center gap-2">
                    <Layers className="h-4 w-4 text-violet-500" /> Applications Overview
                </CardTitle>
                <div className="text-[10px] text-muted-foreground font-medium uppercase tracking-tight">
                    Total Apps: {apps.length}
                </div>
            </CardHeader>
            <CardContent className="p-0 min-h-0 flex-1">
                <ScrollArea className={cn("w-full", scrollMaxHeight)}>
                    <div className="overflow-x-auto min-w-[640px]">
                    <table className="w-full text-xs">
                        <thead className="bg-muted/30 text-[10px] uppercase tracking-widest font-bold text-muted-foreground border-b border-border/60 sticky top-0 z-10">
                            <tr>
                                <th className="px-4 py-3 text-left">Application</th>
                                <th className="px-4 py-3 text-center">Health</th>
                                <th className="px-4 py-3 text-center">Risk Profile</th>
                                <th className="px-4 py-3 text-center">Coverage</th>
                                <th className="px-4 py-3 text-center">Incidents</th>
                                <th className="px-4 py-3 text-right">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-border/40">
                            {isLoading ? (
                                [1, 2, 3].map(i => (
                                    <tr key={i}>
                                        <td className="px-4 py-3"><Skeleton className="h-8 w-32" /></td>
                                        <td className="px-4 py-3"><Skeleton className="h-8 w-12 mx-auto" /></td>
                                        <td className="px-4 py-3"><Skeleton className="h-8 w-24 mx-auto" /></td>
                                        <td className="px-4 py-3"><Skeleton className="h-8 w-20 mx-auto" /></td>
                                        <td className="px-4 py-3"><Skeleton className="h-8 w-12 mx-auto" /></td>
                                        <td className="px-4 py-3 text-right"><Skeleton className="h-8 w-16 ml-auto" /></td>
                                    </tr>
                                ))
                            ) : apps.length === 0 ? (
                                <tr>
                                    <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground italic">
                                        No applications configured for this connection.
                                    </td>
                                </tr>
                            ) : (
                                apps.map(app => (
                                    <tr key={app.app_id} className="hover:bg-slate-50 transition-colors group">
                                        <td className="px-4 py-3">
                                            <div className="flex flex-col">
                                                <span className="font-bold text-[13px] text-foreground group-hover:text-violet-600 transition-colors cursor-pointer" onClick={() => navigate(`/applications/${app.app_id}`)}>
                                                    {app.name}
                                                </span>
                                                {app.description ? (
                                                    <span className="text-[10px] text-muted-foreground truncate max-w-[200px]">{app.description}</span>
                                                ) : null}
                                            </div>
                                        </td>
                                        <td className="px-4 py-3 text-center">
                                            <div className={cn(
                                                "inline-flex items-center justify-center px-2 py-1 rounded-md font-black text-[12px] tabular-nums min-w-[50px]",
                                                app.health_score >= 90 ? "bg-emerald-50 text-emerald-600 border border-emerald-100" :
                                                app.health_score >= 70 ? "bg-orange-50 text-orange-600 border border-orange-100" :
                                                "bg-red-50 text-red-600 border border-red-100"
                                            )}>
                                                {app.health_score.toFixed(1)}%
                                            </div>
                                        </td>
                                        <td className="px-4 py-3 text-center">
                                            <div className="flex items-center justify-center gap-2">
                                                <div className="flex flex-col items-center">
                                                    <span className="text-[11px] font-black tabular-nums text-slate-700">{app.avg_risk_score.toFixed(1)}</span>
                                                    <span className="text-[8px] text-muted-foreground uppercase font-bold tracking-tighter">Avg</span>
                                                </div>
                                                <Separator orientation="vertical" className="h-6" />
                                                <div className="flex flex-col items-center">
                                                    <span className={cn(
                                                        "text-[11px] font-black tabular-nums",
                                                        app.risk_score >= 70 ? "text-red-500" : "text-slate-700"
                                                    )}>{app.risk_score.toFixed(1)}</span>
                                                    <span className="text-[8px] text-muted-foreground uppercase font-bold tracking-tighter">Peak</span>
                                                </div>
                                                <Popover>
                                                    <PopoverTrigger asChild>
                                                        <Button variant="ghost" size="icon" className="h-5 w-5 text-slate-400">
                                                            <Info className="h-3 w-3" />
                                                        </Button>
                                                    </PopoverTrigger>
                                                    <PopoverContent className="w-48 p-2 text-[11px]">
                                                        <p className="font-bold mb-1">Risk Profile Breakdown</p>
                                                        <p className="text-muted-foreground">Weighted average combines frequency, severity, and impact. Peak risk shows the highest risk asset in this app.</p>
                                                    </PopoverContent>
                                                </Popover>
                                            </div>
                                        </td>
                                        <td className="px-4 py-3 text-center">
                                            <div className="flex flex-col items-center gap-1">
                                                <div className="text-[11px] font-bold text-slate-700">
                                                    {app.monitored_tables_count} / {app.total_tables_count}
                                                </div>
                                                <div className="w-16 h-1 bg-slate-100 rounded-full overflow-hidden">
                                                    <div 
                                                        className="h-full bg-sky-500" 
                                                        style={{ width: `${(app.monitored_tables_count / (app.total_tables_count || 1)) * 100}%` }} 
                                                    />
                                                </div>
                                                <span className="text-[8px] text-muted-foreground uppercase font-bold">Tables Monitored</span>
                                            </div>
                                        </td>
                                        <td className="px-4 py-3 text-center">
                                            <div className={cn(
                                                "inline-flex items-center gap-1 text-[11px] font-black px-2 py-0.5 rounded-full",
                                                app.incident_count > 0 ? "bg-red-50 text-red-600" : "bg-slate-50 text-slate-400"
                                            )}>
                                                <ShieldAlert className="w-3 h-3" /> {app.incident_count}
                                            </div>
                                        </td>
                                        <td className="px-4 py-3 text-right">
                                            <Button variant="ghost" size="sm" className="h-7 text-[10px] font-bold uppercase tracking-wider text-sky-600 hover:bg-sky-50" onClick={() => navigate(`/applications/${app.app_id}`)}>
                                                Drilldown <ArrowRight className="ml-1 h-3 w-3" />
                                            </Button>
                                        </td>
                                    </tr>
                                ))
                            )}
                        </tbody>
                    </table>
                    </div>
                </ScrollArea>
            </CardContent>
        </Card>
    );
}

const Separator = ({ orientation, className }: { orientation: "vertical" | "horizontal", className?: string }) => (
    <div className={cn("bg-border", orientation === "vertical" ? "w-[1px]" : "h-[1px]", className)} />
);
