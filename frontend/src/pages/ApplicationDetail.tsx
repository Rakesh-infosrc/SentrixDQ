import * as React from "react";
import { Link, useParams, useNavigate } from "react-router-dom";
import { purgeOrphanedUiLayers } from "@/lib/purge-ui-layers";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ArrowLeft, Layers, ShieldAlert, Activity, TrendingUp, Database, ExternalLink } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";

interface AppMemberLite {
    user_id: string;
    username: string;
    name?: string;
    email?: string;
    role?: string;
}

export default function ApplicationDetail() {
    const { appId } = useParams();
    const navigate = useNavigate();

    const { data: app, isLoading } = useQuery({
        queryKey: ["app_detail", appId],
        queryFn: () => apiGet<any>(`/applications/${appId}`),
    });

    const { data: appMembers } = useQuery({
        queryKey: ["app_members", appId],
        queryFn: () => apiGet<{ owners: AppMemberLite[]; members: AppMemberLite[] }>(`/applications/${appId}/members`),
        enabled: !!appId,
    });

    const { data: incidents = [] } = useQuery({
        queryKey: ["app_incidents", appId],
        queryFn: () => apiGet<any[]>(`/incidents/v2?app_id=${appId}`),
        enabled: !!appId,
    });
    const activeIncidents = incidents.filter((item) => !["RESOLVED", "CLOSED"].includes(item.status));

    const openIncidentsByTableKey = React.useMemo(() => {
        const map = new Map<string, number>();
        for (const inc of activeIncidents) {
            const ds = String(inc.datasource || "").trim().toLowerCase();
            const tn = String(inc.table_name || "").trim().toLowerCase();
            if (!ds || !tn) continue;
            const k = `${ds}\0${tn}`;
            map.set(k, (map.get(k) || 0) + 1);
        }
        return map;
    }, [activeIncidents]);

    const ownersList = appMembers?.owners ?? [];
    const ownerIdSet = React.useMemo(() => new Set(ownersList.map((o) => o.user_id)), [ownersList]);
    const membersOnly = React.useMemo(
        () => (appMembers?.members ?? []).filter((m) => !ownerIdSet.has(m.user_id)),
        [appMembers?.members, ownerIdSet],
    );

    if (isLoading) {
        return (
            <div className="p-6 md:p-8 space-y-6 w-full max-w-[1600px] mx-auto">
                <Skeleton className="h-8 w-48" />
                <Skeleton className="h-28 w-full" />
                <Skeleton className="h-24 w-full" />
                <Skeleton className="h-40 w-full" />
            </div>
        );
    }

    if (!app) {
        return (
            <div className="flex flex-col items-center justify-center h-full gap-4">
                <Layers className="h-12 w-12 text-muted-foreground" />
                <h2 className="text-xl font-bold">Application Not Found</h2>
                <Button onClick={() => navigate("/applications")}>Back to Applications</Button>
            </div>
        );
    }

    return (
        <div className="flex flex-col h-full bg-slate-50/50 overflow-y-auto">
            <div className="p-6 md:p-8 space-y-6 w-full max-w-[1600px] mx-auto">
                <div className="flex flex-col gap-4">
                    <Button
                        variant="ghost"
                        size="sm"
                        className="w-fit gap-2 text-muted-foreground"
                        onClick={() => navigate("/applications")}
                    >
                        <ArrowLeft className="h-4 w-4" /> Back to Applications
                    </Button>
                    <div className="flex items-start gap-4">
                        <div className="h-12 w-12 bg-violet-100 rounded-2xl flex items-center justify-center shrink-0">
                            <Layers className="h-6 w-6 text-violet-600" />
                        </div>
                        <div>
                            <h1 className="text-2xl font-black tracking-tight text-slate-900">{app.name}</h1>
                            <p className="text-sm text-muted-foreground mt-1">{app.description || "No description provided."}</p>
                        </div>
                    </div>
                </div>

                {/* Application ownership */}
                <Card className="border border-slate-200/80 shadow-sm bg-white">
                    <CardHeader className="pb-2">
                        <CardTitle className="text-base font-black tracking-tight">Application ownership</CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-4 text-sm">
                        <div>
                            <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Owners</div>
                            <div className="mt-2 flex flex-wrap gap-2">
                                {ownersList.length ? (
                                    ownersList.map((o) => (
                                        <Badge
                                            key={o.user_id}
                                            variant="outline"
                                            className="bg-amber-50 border-amber-200 text-amber-900 font-semibold"
                                        >
                                            {o.name || o.username}
                                        </Badge>
                                    ))
                                ) : (
                                    <span className="text-muted-foreground">No owners configured.</span>
                                )}
                            </div>
                        </div>
                    </CardContent>
                </Card>

                {/* Health · Risk · Incidents */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                    <Card className="border border-slate-200/80 shadow-sm bg-white">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="h-10 w-10 bg-emerald-50 rounded-xl flex items-center justify-center shrink-0">
                                <Activity className="h-5 w-5 text-emerald-600" />
                            </div>
                            <div>
                                <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Health</div>
                                <div className="text-xl font-black text-emerald-600 tabular-nums">
                                    {Number(app.health_score ?? 0).toFixed(1)}%
                                </div>
                            </div>
                        </CardContent>
                    </Card>
                    <Card className="border border-slate-200/80 shadow-sm bg-white">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="h-10 w-10 bg-red-50 rounded-xl flex items-center justify-center shrink-0">
                                <TrendingUp className="h-5 w-5 text-red-600" />
                            </div>
                            <div>
                                <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Peak risk</div>
                                <div className="text-xl font-black text-red-600 tabular-nums">
                                    {Number(app.risk_score ?? 0).toFixed(1)}
                                </div>
                            </div>
                        </CardContent>
                    </Card>
                    <Card className="border border-slate-200/80 shadow-sm bg-white">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="h-10 w-10 bg-amber-50 rounded-xl flex items-center justify-center shrink-0">
                                <ShieldAlert className="h-5 w-5 text-amber-600" />
                            </div>
                            <div>
                                <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Open incidents</div>
                                <div className="text-xl font-black text-amber-600 tabular-nums">{activeIncidents.length}</div>
                            </div>
                        </CardContent>
                    </Card>
                </div>

                {/* Members */}
                <Card className="border border-slate-200/80 shadow-sm bg-white">
                    <CardHeader className="pb-2">
                        <CardTitle className="text-base font-black tracking-tight">Members</CardTitle>
                        <p className="text-xs text-muted-foreground font-medium">
                            People with access to this application (excluding owners listed above).
                        </p>
                    </CardHeader>
                    <CardContent>
                        {membersOnly.length ? (
                            <div className="flex flex-wrap gap-2">
                                {membersOnly.map((m) => (
                                    <Badge
                                        key={m.user_id}
                                        variant="secondary"
                                        className="bg-slate-100 border-slate-200 text-slate-800 font-semibold"
                                    >
                                        {m.name || m.username}
                                    </Badge>
                                ))}
                            </div>
                        ) : (
                            <p className="text-sm text-muted-foreground">No additional members beyond owners.</p>
                        )}
                    </CardContent>
                </Card>

                {/* Table assets → Asset Catalog */}
                <div className="space-y-3">
                    <h2 className="text-sm font-black uppercase tracking-widest text-slate-700 flex items-center gap-2">
                        <Database className="h-4 w-4 text-indigo-600" /> Table assets
                    </h2>
                    <Card className="border border-slate-200/80 shadow-sm bg-white">
                        <CardContent className="p-0">
                            {Array.isArray(app.tables) && app.tables.length > 0 ? (
                                <ul className="divide-y divide-slate-100">
                                    {app.tables.map((row: { datasource?: string; table_name?: string }) => {
                                        const ds = String(row.datasource || "").toLowerCase();
                                        const tn = String(row.table_name || "");
                                        const key = `${ds}\0${tn.trim().toLowerCase()}`;
                                        const openCount = openIncidentsByTableKey.get(key) || 0;
                                        const params = new URLSearchParams({
                                            datasource: ds,
                                            table: tn,
                                            tab: "rules",
                                        });
                                        if (app.connection_id) params.set("connection_id", app.connection_id);
                                        const catalogTo = `/tables?${params.toString()}`;
                                        return (
                                            <li key={`${ds}:${tn}`}>
                                                <Link
                                                    to={catalogTo}
                                                    className="w-full flex items-center justify-between gap-4 px-4 py-3 text-left hover:bg-indigo-50/60 transition-colors"
                                                    onClick={() => purgeOrphanedUiLayers()}
                                                >
                                                    <div className="min-w-0 flex items-center gap-3">
                                                        <div className="h-9 w-9 shrink-0 rounded-lg bg-slate-100 flex items-center justify-center">
                                                            <Database className="h-4 w-4 text-indigo-600" />
                                                        </div>
                                                        <div className="min-w-0">
                                                            <div className="text-sm font-bold text-slate-900 truncate" title={tn}>
                                                                {tn}
                                                            </div>
                                                            <div className="text-[11px] text-slate-500 font-medium uppercase tracking-tight">
                                                                {ds}
                                                            </div>
                                                        </div>
                                                    </div>
                                                    {openCount > 0 ? (
                                                        <div className="shrink-0 flex items-center gap-2">
                                                            <Badge
                                                                variant="outline"
                                                                className="text-[10px] font-bold border-amber-200 bg-amber-50 text-amber-800"
                                                            >
                                                                {openCount} open
                                                            </Badge>
                                                            <ExternalLink className="h-4 w-4 text-slate-400" />
                                                        </div>
                                                    ) : (
                                                        <span className="text-[11px] text-slate-400 shrink-0 flex items-center gap-1">
                                                            Catalog <ExternalLink className="h-3.5 w-3.5" />
                                                        </span>
                                                    )}
                                                </Link>
                                            </li>
                                        );
                                    })}
                                </ul>
                            ) : (
                                <p className="text-sm text-muted-foreground p-6 text-center">
                                    No table assets are linked to this application yet.
                                </p>
                            )}
                        </CardContent>
                    </Card>
                </div>
            </div>
        </div>
    );
}
