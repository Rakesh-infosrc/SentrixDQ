import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { AlertTriangle, Briefcase, RefreshCw, TrendingUp, Users } from "lucide-react";
import { useNavigate } from "react-router-dom";

type ExecutivePayload = {
  apps_at_risk: any[];
  critical_teams: any[];
  top_domains: Array<{ domain: string; count: number }>;
  kpis: {
    avg_mttr_minutes: number;
    avg_mtta_minutes: number;
    sla_compliance_pct: number;
    active_incidents: number;
    active_p1: number;
    sla_breached: number;
  };
};

export default function ExecutiveDashboard() {
  const navigate = useNavigate();
  const { activeConnectionId } = useConnectionContext();
  const activeIds = React.useMemo(() => {
    return [
      ...(activeConnectionId?.snowflake ?? []),
      ...(activeConnectionId?.databricks ?? []),
      ...(activeConnectionId?.bigquery ?? []),
    ].filter(Boolean);
  }, [activeConnectionId]);

  const { data, isFetching, refetch } = useQuery({
    queryKey: ["executive_overview", activeIds],
    queryFn: () => {
      const params = new URLSearchParams();
      activeIds.forEach((id) => params.append("connection_ids", id));
      return apiGet<ExecutivePayload>(`/dashboard/executive?${params.toString()}`);
    },
    staleTime: 240_000,
  });

  const kpis = data?.kpis;

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-6 p-6">
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Briefcase className="h-5 w-5 text-indigo-600" />
            <h1 className="text-2xl font-black tracking-tight text-slate-900">Executive Overview</h1>
            <Badge variant="outline" className="text-[10px] font-black uppercase tracking-widest">
              Business Mode
            </Badge>
          </div>
          <p className="text-sm text-slate-500">Portfolio-level stability, SLA compliance, and operational load.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" className="gap-2 bg-white" onClick={() => refetch()}>
            <RefreshCw className={cn("h-4 w-4", isFetching && "animate-spin")} />
            Refresh
          </Button>
          <Button className="gap-2 bg-slate-900" onClick={() => navigate("/war-room")}>
            <AlertTriangle className="h-4 w-4" />
            War Room
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">Avg MTTR</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-black">{Math.round(kpis?.avg_mttr_minutes ?? 0)}m</CardContent>
        </Card>
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">Avg MTTA</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-black">{Math.round(kpis?.avg_mtta_minutes ?? 0)}m</CardContent>
        </Card>
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">SLA Compliance</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-black">{Math.round(kpis?.sla_compliance_pct ?? 100)}%</CardContent>
        </Card>
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">Active P1</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-black text-red-600">{kpis?.active_p1 ?? 0}</CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card className="bg-white">
          <CardHeader>
            <CardTitle className="text-sm font-black tracking-tight flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-indigo-600" /> Applications at Risk
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(data?.apps_at_risk || []).slice(0, 10).map((a) => (
              <div key={a.app_id} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2">
                <div className="min-w-0">
                  <div className="truncate text-sm font-bold text-slate-900">{a.name}</div>
                  <div className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">
                    Health {Math.round(a.health_score ?? 0)} • Risk {Math.round(a.risk_score ?? 0)}
                  </div>
                </div>
                <Button variant="outline" size="sm" className="bg-white" onClick={() => navigate(`/applications/${a.app_id}`)}>
                  View
                </Button>
              </div>
            ))}
            {!data?.apps_at_risk?.length && <div className="text-sm text-slate-500">No applications in scope.</div>}
          </CardContent>
        </Card>

      </div>

      <Card className="bg-white">
        <CardHeader>
          <CardTitle className="text-sm font-black tracking-tight">Top Incident Domains</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-2 md:grid-cols-3">
          {(data?.top_domains || []).map((d) => (
            <div key={d.domain} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2">
              <div className="truncate text-sm font-bold text-slate-900">{d.domain}</div>
              <Badge variant="secondary" className="font-black">
                {d.count}
              </Badge>
            </div>
          ))}
          {!data?.top_domains?.length && <div className="text-sm text-slate-500">No incident domains in scope.</div>}
        </CardContent>
      </Card>
    </div>
  );
}

