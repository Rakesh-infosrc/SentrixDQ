import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { AlertTriangle, RefreshCw, Siren } from "lucide-react";
import { useNavigate } from "react-router-dom";

type WarRoomPayload = {
  major_incident: boolean;
  p1_incidents: any[];
  sla_breached_count: number;
  affected_apps: string[];
};

export default function WarRoom() {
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
    queryKey: ["war_room", activeIds],
    queryFn: () => {
      const params = new URLSearchParams();
      activeIds.forEach((id) => params.append("connection_ids", id));
      return apiGet<WarRoomPayload>(`/dashboard/war-room?${params.toString()}`);
    },
    staleTime: 30_000,
    refetchInterval: 30_000,
  });

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-6 p-6">
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-5 w-5 text-red-600" />
            <h1 className="text-2xl font-black tracking-tight text-slate-900">Major Incident War Room</h1>
            <Badge className={cn("text-[10px] font-black uppercase tracking-widest", data?.major_incident ? "bg-red-600 text-white" : "bg-emerald-600 text-white")}>
              {data?.major_incident ? "ACTIVE" : "STANDBY"}
            </Badge>
          </div>
          <p className="text-sm text-slate-500">P1 queue, affected applications, and live operational posture.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" className="gap-2 bg-white" onClick={() => refetch()}>
            <RefreshCw className={cn("h-4 w-4", isFetching && "animate-spin")} />
            Refresh
          </Button>
          <Button variant="outline" className="bg-white" onClick={() => navigate("/dashboard/executive")}>
            Executive
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">Active P1 Incidents</CardTitle>
          </CardHeader>
          <CardContent className="text-3xl font-black text-red-600">{data?.p1_incidents?.length ?? 0}</CardContent>
        </Card>
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">SLA Breached (24h)</CardTitle>
          </CardHeader>
          <CardContent className="text-3xl font-black">{data?.sla_breached_count ?? 0}</CardContent>
        </Card>
        <Card className="bg-white">
          <CardHeader className="pb-2">
            <CardTitle className="text-[10px] font-black uppercase tracking-widest text-slate-500">Affected Apps</CardTitle>
          </CardHeader>
          <CardContent className="text-3xl font-black">{data?.affected_apps?.length ?? 0}</CardContent>
        </Card>
      </div>

      <Card className="bg-white">
        <CardHeader>
          <CardTitle className="text-sm font-black tracking-tight flex items-center gap-2">
            <Siren className="h-4 w-4 text-red-600" /> P1 Queue
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {(data?.p1_incidents || []).map((inc) => (
            <div key={inc.incident_id} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2">
              <div className="min-w-0">
                <div className="truncate text-sm font-bold text-slate-900">{inc.title}</div>
                <div className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">
                  {inc.incident_id} • {inc.app_name || inc.app_id || "Unmapped"} • {inc.team_name || inc.team_id || "Unassigned"}
                </div>
              </div>
              <Button variant="outline" size="sm" className="bg-white" onClick={() => navigate(`/incidents/${inc.incident_id}`)}>
                Open
              </Button>
            </div>
          ))}
          {!data?.p1_incidents?.length && <div className="text-sm text-slate-500">No active P1 incidents in scope.</div>}
        </CardContent>
      </Card>
    </div>
  );
}

