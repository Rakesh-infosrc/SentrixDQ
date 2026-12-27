import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toast } from "@/hooks/use-toast";
import { apiDelete, apiGet, apiPostJson } from "@/lib/api";
import { cn } from "@/lib/utils";
import { BellMicroIcon, RefreshMicroIcon, AnalyticsChartCardIcon } from "@/components/icons/CustomIcons";
import { IncidentsRemediationPanel } from "@/components/alerts/IncidentsRemediationPanel";
import { Bell, CheckCircle2, History, Plus, RefreshCw, ShieldAlert, Trash2, XCircle, Zap } from "lucide-react";

type ActionItem = {
  action_id: string;
  name: string;
  action_type: "teams" | "pagerduty" | "slack" | "webhook" | "fail_pipeline";
  enabled: boolean;
  datasource?: string | null;
  table_name?: string | null;
  condition: string;
  cooldown_minutes: number;
  on_status_change_only: boolean;
  target_url?: string | null;
  routing_key?: string | null;
};

type ActionEvent = {
  event_id: string;
  action_id: string;
  action_name: string;
  action_type: string;
  table_name: string;
  datasource: string;
  fired: boolean;
  status: "FIRED" | "SUPPRESSED" | "CONDITION_FALSE" | "FAILED";
  reason: string;
  metrics?: Record<string, unknown>;
  timestamp: string;
};

export default function AlertsCenter() {
  const [name, setName] = React.useState("Global Production Alert");
  const [actionType, setActionType] = React.useState<ActionItem["action_type"]>("teams");
  const [tableScope, setTableScope] = React.useState("*");
  const [condition, setCondition] = React.useState("failed_rules > 0 or dq_score < 95");
  const [targetUrl, setTargetUrl] = React.useState("");
  const [routingKey, setRoutingKey] = React.useState("");
  const [cooldownMinutes, setCooldownMinutes] = React.useState(15);
  const [onStatusChangeOnly, setOnStatusChangeOnly] = React.useState(false);
  const [eventFilter, setEventFilter] = React.useState<string>("ALL");

  const actionsQuery = useQuery({
    queryKey: ["dq_actions_global"],
    queryFn: () => apiGet<{ items: ActionItem[] }>("/actions"),
  });

  const eventsQuery = useQuery({
    queryKey: ["dq_action_events_global"],
    queryFn: () => apiGet<{ items: ActionEvent[] }>("/actions/events?limit=100"),
    refetchInterval: 30_000,
  });

  const auditQuery = useQuery({
    queryKey: ["dq_incidents_audit_log"],
    queryFn: () =>
      apiGet<{
        items: Array<{
          audit_id: string;
          username: string;
          action: string;
          object_type: string;
          object_id: string;
          details: string;
          timestamp: string;
        }>;
      }>("/incidents/v2/audit?limit=100"),
  });

  const saveMut = useMutation({
    mutationFn: () =>
      apiPostJson<ActionItem>("/actions", {
        name: name.trim() || "Production Alert",
        action_type: actionType,
        table_name: tableScope.trim() || "*",
        condition: condition.trim() || "failed_rules > 0",
        cooldown_minutes: Number(cooldownMinutes) || 0,
        on_status_change_only: onStatusChangeOnly,
        target_url: targetUrl.trim() || undefined,
        routing_key: routingKey.trim() || undefined,
        enabled: true,
      }),
    onSuccess: () => {
      void actionsQuery.refetch();
      toast({ title: "Alert policy saved", description: "Active on matching table runs & quality gates." });
    },
    onError: (e: unknown) => toast({ title: "Failed to save policy", description: String(e), variant: "destructive" }),
  });

  const actions = actionsQuery.data?.items ?? [];
  const events = eventsQuery.data?.items ?? [];
  const firedCount = events.filter((e) => e.status === "FIRED").length;
  const suppressedCount = events.filter((e) => e.status === "SUPPRESSED").length;
  const failedCount = events.filter((e) => e.status === "FAILED").length;
  const filteredEvents = eventFilter === "ALL" ? events : events.filter((e) => e.status === eventFilter);

  return (
    <main className="container max-w-6xl py-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2.5">
            <AnalyticsChartCardIcon className="h-8 w-8" />
            <span>Alerts &amp; Quality Gates</span>
            <BellMicroIcon className="h-5 w-5 text-red-500" active={firedCount > 0} />
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Configure organization-wide notification channels, suppression policies, and CI/CD / orchestrator pipeline gates.
          </p>
        </div>
        <Button variant="outline" size="sm" className="rounded-full px-4 gap-2" onClick={() => { void actionsQuery.refetch(); void eventsQuery.refetch(); void auditQuery.refetch(); }}>
          <RefreshMicroIcon className="h-3.5 w-3.5" spinning={actionsQuery.isFetching || eventsQuery.isFetching || auditQuery.isFetching} />
          Refresh
        </Button>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3.5">
        <Card className="bento-card">
          <CardContent className="p-5 flex items-center justify-between">
            <div>
              <div className="text-xs font-medium text-slate-500">Configured Policies</div>
              <div className="text-3xl font-extrabold tracking-tight tabular-nums text-slate-900 mt-1">{actions.length}</div>
            </div>
            <span className="px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-sky-50 text-sky-700 border border-sky-200/60">Active</span>
          </CardContent>
        </Card>
        <Card className="bento-card">
          <CardContent className="p-5 flex items-center justify-between">
            <div>
              <div className="text-xs font-medium text-slate-500">Alerts Fired (Recent)</div>
              <div className="text-3xl font-extrabold tracking-tight tabular-nums text-sky-600 mt-1">{firedCount}</div>
            </div>
            <span className="px-2.5 py-0.5 rounded-full text-[10px] font-semibold pill-excellent">Live</span>
          </CardContent>
        </Card>
        <Card className="bento-card">
          <CardContent className="p-5 flex items-center justify-between">
            <div>
              <div className="text-xs font-medium text-slate-500">Cooldown Suppressed</div>
              <div className="text-3xl font-extrabold tracking-tight tabular-nums text-amber-600 mt-1">{suppressedCount}</div>
            </div>
            <span className="px-2.5 py-0.5 rounded-full text-[10px] font-semibold pill-warning">Muted</span>
          </CardContent>
        </Card>
        <Card className="bento-card">
          <CardContent className="p-5 flex items-center justify-between">
            <div>
              <div className="text-xs font-medium text-slate-500">Delivery Errors</div>
              <div className="text-3xl font-extrabold tracking-tight tabular-nums text-rose-600 mt-1">{failedCount}</div>
            </div>
            <span className={cn("px-2.5 py-0.5 rounded-full text-[10px] font-semibold", failedCount === 0 ? "pill-excellent" : "pill-critical")}>
              {failedCount === 0 ? "Healthy" : "Check"}
            </span>
          </CardContent>
        </Card>
      </div>

      <Tabs defaultValue="policies" className="space-y-4">
        <TabsList className="bg-slate-100/90 p-1 rounded-full border border-slate-200/70">
          <TabsTrigger value="policies" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
            Alert Policies &amp; Gates
          </TabsTrigger>
          <TabsTrigger value="incidents" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
            Incidents &amp; Remediation
          </TabsTrigger>
          <TabsTrigger value="audit" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
            Audit History
          </TabsTrigger>
        </TabsList>

        <TabsContent value="policies" className="space-y-6">
          {/* Create Global / Table Policy */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-sm flex items-center gap-2">
            <Plus className="h-4 w-4 text-indigo-600" />
            Create Notification Channel or Quality Gate
          </CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <Label className="text-xs">Policy Name</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} className="mt-1 h-9 text-xs" />
          </div>
          <div>
            <Label className="text-xs">Destination / Gate Type</Label>
            <Select value={actionType} onValueChange={(v) => setActionType(v as ActionItem["action_type"])}>
              <SelectTrigger className="mt-1 h-9 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="teams">Microsoft Teams (Workflows)</SelectItem>
                <SelectItem value="pagerduty">PagerDuty Events v2</SelectItem>
                <SelectItem value="slack">Slack Webhook</SelectItem>
                <SelectItem value="webhook">HTTPS Webhook / SNS Bridge</SelectItem>
                <SelectItem value="fail_pipeline">Fail Pipeline (Orchestrator Gate)</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div>
            <Label className="text-xs">Table Scope (* = All Tables or exact FQN)</Label>
            <Input value={tableScope} onChange={(e) => setTableScope(e.target.value)} placeholder="* or catalog.schema.table" className="mt-1 h-9 text-xs font-mono" />
          </div>
          <div>
            <Label className="text-xs">Trigger Condition</Label>
            <Input value={condition} onChange={(e) => setCondition(e.target.value)} className="mt-1 h-9 text-xs font-mono" />
          </div>
          {actionType === "pagerduty" ? (
            <div>
              <Label className="text-xs">PagerDuty Routing Key</Label>
              <Input value={routingKey} onChange={(e) => setRoutingKey(e.target.value)} placeholder="32-char integration key" className="mt-1 h-9 text-xs" />
            </div>
          ) : actionType !== "fail_pipeline" ? (
            <div>
              <Label className="text-xs">Webhook URL</Label>
              <Input value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} placeholder="https://..." className="mt-1 h-9 text-xs" />
            </div>
          ) : (
            <div className="flex items-end text-xs text-muted-foreground pb-2">
              Pipeline gates return HTTP 409 after firing alerts.
            </div>
          )}
          <div className="flex items-end justify-between gap-3">
            <div className="flex-1">
              <Label className="text-xs">Cooldown (min)</Label>
              <Input type="number" min={0} value={cooldownMinutes} onChange={(e) => setCooldownMinutes(Number(e.target.value))} className="mt-1 h-9 text-xs" />
            </div>
            <div className="flex items-center gap-2 pb-2">
              <Switch checked={onStatusChangeOnly} onCheckedChange={setOnStatusChangeOnly} />
              <Label className="text-xs whitespace-nowrap">On change</Label>
            </div>
            <Button onClick={() => saveMut.mutate()} disabled={saveMut.isPending} className="h-9 rounded-full bg-slate-900 text-white hover:bg-slate-800 px-5">
              Save Policy
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Active Policies + Audit Log */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-indigo-600" />
              Active Policies ({actions.length})
            </CardTitle>
          </CardHeader>
          <CardContent>
            {actions.length === 0 ? (
              <div className="text-xs text-muted-foreground py-6 text-center">No global or table policies configured yet.</div>
            ) : (
              <div className="divide-y rounded-md border">
                {actions.map((a) => (
                  <div key={a.action_id} className="p-3 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2 font-medium">
                        <span className="truncate">{a.name}</span>
                        <Badge variant="outline" className="text-[10px] uppercase">{a.action_type}</Badge>
                      </div>
                      <div className="text-[11px] text-muted-foreground font-mono truncate">
                        Scope: {a.table_name || "*"} · When: {a.condition}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 text-xs"
                        onClick={async () => {
                          try {
                            const r = await apiPostJson<{ status: string; message: string }>(`/actions/${a.action_id}/test`, {});
                            toast({ title: r.status === "ok" ? "Test delivered" : "Delivery failed", description: r.message });
                          } catch (e) {
                            toast({ title: "Test failed", description: String(e), variant: "destructive" });
                          }
                        }}
                      >
                        Test
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-7 w-7 text-destructive"
                        onClick={async () => {
                          await apiDelete(`/actions/${a.action_id}`);
                          void actionsQuery.refetch();
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2 flex flex-row items-center justify-between">
            <CardTitle className="text-sm flex items-center gap-2">
              <Zap className="h-4 w-4 text-amber-500" />
              Delivery &amp; Gate Audit Log
            </CardTitle>
            <Select value={eventFilter} onValueChange={setEventFilter}>
              <SelectTrigger className="h-7 w-36 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All Events</SelectItem>
                <SelectItem value="FIRED">Fired</SelectItem>
                <SelectItem value="SUPPRESSED">Suppressed</SelectItem>
                <SelectItem value="CONDITION_FALSE">Condition False</SelectItem>
                <SelectItem value="FAILED">Failed</SelectItem>
              </SelectContent>
            </Select>
          </CardHeader>
          <CardContent>
            {filteredEvents.length === 0 ? (
              <div className="text-xs text-muted-foreground py-6 text-center">No matching action events recorded.</div>
            ) : (
              <div className="divide-y rounded-md border max-h-[380px] overflow-y-auto">
                {filteredEvents.map((ev) => (
                  <div key={ev.event_id} className="p-2.5 text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {ev.status === "FIRED" ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                        )}
                        <span className="font-medium truncate">{ev.action_name}</span>
                        <Badge variant="secondary" className="text-[10px]">{ev.status}</Badge>
                      </div>
                      <span className="text-[10px] text-muted-foreground shrink-0">{new Date(ev.timestamp).toLocaleString()}</span>
                    </div>
                    <div className="text-[11px] text-muted-foreground truncate">
                      {ev.table_name} — {ev.reason}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
        </TabsContent>

        <TabsContent value="incidents">
          <IncidentsRemediationPanel />
        </TabsContent>

        <TabsContent value="audit">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                <History className="h-4 w-4 text-sky-600" />
                Alerts, Incidents &amp; Remediation Audit History
              </CardTitle>
            </CardHeader>
            <CardContent>
              {(auditQuery.data?.items ?? []).length === 0 ? (
                <div className="text-xs text-muted-foreground py-8 text-center">
                  No audit events recorded yet.
                </div>
              ) : (
                <div className="divide-y rounded-md border max-h-[480px] overflow-y-auto">
                  {(auditQuery.data?.items ?? []).map((row) => (
                    <div key={row.audit_id} className="p-3 text-xs flex items-start justify-between gap-3">
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <Badge variant="outline" className="text-[10px] font-mono">{row.action}</Badge>
                          <span className="font-semibold text-slate-800">{row.object_type}: {row.object_id}</span>
                          <span className="text-muted-foreground">by {row.username}</span>
                        </div>
                        {row.details && <div className="text-[11px] text-muted-foreground truncate">{row.details}</div>}
                      </div>
                      <span className="text-[10px] text-muted-foreground shrink-0">
                        {row.timestamp ? new Date(row.timestamp).toLocaleString() : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </main>
  );
}
