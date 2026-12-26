import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { toast } from "@/hooks/use-toast";
import { apiDelete, apiGet, apiPostJson } from "@/lib/api";
import { Bell, Code2, Copy, Loader2, Play, ShieldAlert, Trash2, CheckCircle2, XCircle } from "lucide-react";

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
  action_name: string;
  action_type: string;
  table_name: string;
  fired: boolean;
  status: string;
  reason: string;
  timestamp: string;
};

type QuarantineResult = {
  total_rows: number;
  valid_rows: number;
  quarantined_rows: number;
  warning_rows: number;
  quarantine_rate_pct: number;
  applied_row_rules: string[];
  skipped_aggregate_rules: string[];
  quarantined_samples: Array<Record<string, unknown>>;
  materialized_table?: string | null;
  message?: string;
};

export function QuarantineActionsTab({
  datasource,
  tableName,
  connectionId,
}: {
  datasource: string;
  tableName: string;
  connectionId: string | null;
}) {
  const [dlqTarget, setDlqTarget] = React.useState("");
  const [qResult, setQResult] = React.useState<QuarantineResult | null>(null);
  const [pysparkCode, setPysparkCode] = React.useState<string | null>(null);

  // Action creation form state
  const [actName, setActName] = React.useState("Critical DQ Alert");
  const [actType, setActType] = React.useState<ActionItem["action_type"]>("teams");
  const [actCondition, setActCondition] = React.useState("failed_rules > 0 or dq_score < 95");
  const [actUrl, setActUrl] = React.useState("");
  const [actRoutingKey, setActRoutingKey] = React.useState("");
  const [actCooldown, setActCooldown] = React.useState(15);
  const [actOnChange, setActOnChange] = React.useState(false);

  const actionsQuery = useQuery({
    queryKey: ["dq_actions", tableName],
    queryFn: () => apiGet<{ items: ActionItem[] }>(`/actions?table_name=${encodeURIComponent(tableName)}`),
  });

  const eventsQuery = useQuery({
    queryKey: ["dq_action_events"],
    queryFn: () => apiGet<{ items: ActionEvent[] }>("/actions/events?limit=20"),
  });

  const quarantineMut = useMutation({
    mutationFn: () =>
      apiPostJson<QuarantineResult>(
        `/tables/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}/quarantine/run`,
        {
          connection_id: connectionId ?? undefined,
          sample_limit: 50,
          materialize_table: dlqTarget.trim() || undefined,
        },
      ),
    onSuccess: (res) => {
      setQResult(res);
      toast({
        title: "Quarantine Split Completed",
        description: `Valid: ${res.valid_rows.toLocaleString()} | Quarantined: ${res.quarantined_rows.toLocaleString()}`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "Quarantine split failed", description: String(e), variant: "destructive" }),
  });

  const exportSparkMut = useMutation({
    mutationFn: () =>
      apiGet<{ pyspark_code: string }>(
        `/tables/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}/export/pyspark?${new URLSearchParams({
          ...(connectionId ? { connection_id: connectionId } : {}),
          ...(dlqTarget.trim() ? { quarantine_table: dlqTarget.trim() } : {}),
        }).toString()}`,
      ),
    onSuccess: (res) => {
      setPysparkCode(res.pyspark_code);
      toast({ title: "EMR PySpark script generated" });
    },
    onError: (e: unknown) =>
      toast({ title: "Export failed", description: String(e), variant: "destructive" }),
  });

  const saveActionMut = useMutation({
    mutationFn: () =>
      apiPostJson<ActionItem>("/actions", {
        name: actName.trim() || "DQ Alert",
        action_type: actType,
        datasource,
        table_name: tableName,
        condition: actCondition.trim() || "failed_rules > 0",
        cooldown_minutes: Number(actCooldown) || 0,
        on_status_change_only: actOnChange,
        target_url: actUrl.trim() || undefined,
        routing_key: actRoutingKey.trim() || undefined,
      }),
    onSuccess: () => {
      void actionsQuery.refetch();
      toast({ title: "Action saved", description: "Evaluates automatically after rule runs & pipeline gates." });
    },
    onError: (e: unknown) => toast({ title: "Save failed", description: String(e), variant: "destructive" }),
  });

  const gateMut = useMutation({
    mutationFn: () =>
      apiPostJson<{ gate_passed: boolean; metrics: Record<string, unknown> }>(
        `/actions/gate/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}?${new URLSearchParams({
          ...(connectionId ? { connection_id: connectionId } : {}),
          fail_on_error: "false",
        }).toString()}`,
        {},
      ),
    onSuccess: (res) => {
      void eventsQuery.refetch();
      toast({
        title: res.gate_passed ? "Pipeline Gate: PASSED" : "Pipeline Gate: FAILED",
        description: `Score ${String(res.metrics?.dq_score ?? 0)}%, Failed rules: ${String(res.metrics?.failed_rules ?? 0)}`,
        variant: res.gate_passed ? "default" : "destructive",
      });
    },
    onError: (e: unknown) => toast({ title: "Gate execution error", description: String(e), variant: "destructive" }),
  });

  return (
    <div className="space-y-4">
      {/* 1. Inline Quarantine / DLQ Split */}
      <Card className="shadow-none">
        <CardHeader className="pb-2">
          <CardTitle className="text-sm flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-amber-600" />
            Inline Row Quarantine & EMR Serverless PySpark Export
          </CardTitle>
          <p className="text-xs text-muted-foreground">
            Split valid vs. failing rows across active row-level checks, inspect quarantined DLQ samples, or export a
            ready-to-run AWS EMR Serverless PySpark pipeline.
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <div className="flex-1 min-w-[240px]">
              <Label className="text-xs">Optional Target DLQ Delta Table (for materializing quarantined rows)</Label>
              <Input
                value={dlqTarget}
                onChange={(e) => setDlqTarget(e.target.value)}
                placeholder={`${tableName}_quarantine`}
                className="mt-1 h-9"
              />
            </div>
            <Button onClick={() => quarantineMut.mutate()} disabled={quarantineMut.isPending} className="h-9 rounded-full bg-slate-900 text-white hover:bg-slate-800 px-4">
              {quarantineMut.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Play className="mr-2 h-4 w-4 text-sky-300" />}
              Run Quarantine Split
            </Button>
            <Button variant="outline" onClick={() => exportSparkMut.mutate()} disabled={exportSparkMut.isPending} className="h-9 rounded-full px-4">
              <Code2 className="mr-2 h-4 w-4" />
              Export EMR PySpark
            </Button>
            <Button variant="secondary" onClick={() => gateMut.mutate()} disabled={gateMut.isPending} className="h-9 rounded-full px-4">
              {gateMut.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <CheckCircle2 className="mr-2 h-4 w-4" />}
              Run Step Functions Gate
            </Button>
          </div>

          {qResult && (
            <div className="space-y-3 pt-2 border-t">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="rounded-md border p-2.5 bg-muted/20">
                  <div className="text-[11px] text-muted-foreground">Total Rows Scanned</div>
                  <div className="text-lg font-bold">{qResult.total_rows.toLocaleString()}</div>
                </div>
                <div className="rounded-md border p-2.5 bg-emerald-50/50 dark:bg-emerald-950/20">
                  <div className="text-[11px] text-muted-foreground">Valid Rows</div>
                  <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400">{qResult.valid_rows.toLocaleString()}</div>
                </div>
                <div className="rounded-md border p-2.5 bg-rose-50/50 dark:bg-rose-950/20">
                  <div className="text-[11px] text-muted-foreground">Quarantined (DLQ)</div>
                  <div className="text-lg font-bold text-rose-700 dark:text-rose-400">
                    {qResult.quarantined_rows.toLocaleString()} ({qResult.quarantine_rate_pct}%)
                  </div>
                </div>
                <div className="rounded-md border p-2.5 bg-amber-50/50 dark:bg-amber-950/20">
                  <div className="text-[11px] text-muted-foreground">Warning-Only Rows</div>
                  <div className="text-lg font-bold text-amber-700 dark:text-amber-400">{qResult.warning_rows.toLocaleString()}</div>
                </div>
              </div>
              {qResult.materialized_table && (
                <div className="text-xs text-emerald-700 font-medium">
                  Materialized quarantined rows to: <code>{qResult.materialized_table}</code>
                </div>
              )}
              {qResult.quarantined_samples.length > 0 && (
                <div className="rounded-md border overflow-x-auto max-h-64">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/50 border-b">
                      <tr>
                        {Object.keys(qResult.quarantined_samples[0]).map((k) => (
                          <th key={k} className="px-2 py-1.5 text-left font-medium">{k}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {qResult.quarantined_samples.slice(0, 15).map((row, idx) => (
                        <tr key={idx} className="hover:bg-muted/30">
                          {Object.values(row).map((v, cIdx) => (
                            <td key={cIdx} className="px-2 py-1 whitespace-nowrap max-w-[200px] truncate">{String(v ?? "NULL")}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {pysparkCode && (
            <div className="rounded-md border bg-slate-950 text-slate-100 p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-indigo-300">AWS EMR Serverless / Delta PySpark Pipeline</span>
                <Button
                  size="sm"
                  variant="secondary"
                  className="h-7 text-xs"
                  onClick={() => {
                    void navigator.clipboard.writeText(pysparkCode);
                    toast({ title: "Copied PySpark script" });
                  }}
                >
                  <Copy className="mr-1.5 h-3 w-3" /> Copy
                </Button>
              </div>
              <pre className="text-[11px] overflow-x-auto max-h-72 leading-relaxed">{pysparkCode}</pre>
            </div>
          )}
        </CardContent>
      </Card>

      {/* 2. Alert Destinations & FailPipeline Actions */}
      <Card className="shadow-none">
        <CardHeader className="pb-2">
          <CardTitle className="text-sm flex items-center gap-2">
            <Bell className="h-4 w-4 text-indigo-600" />
            Alerting Destinations, Cooldown Suppression & Pipeline Gates
          </CardTitle>
          <p className="text-xs text-muted-foreground">
            Route failures to MS Teams, PagerDuty Events v2, Slack, HTTPS Webhooks / SNS, or halt Step Functions via FailPipeline.
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 border rounded-md p-3 bg-muted/10">
            <div>
              <Label className="text-xs">Action Name</Label>
              <Input value={actName} onChange={(e) => setActName(e.target.value)} className="mt-1 h-8 text-xs" />
            </div>
            <div>
              <Label className="text-xs">Destination / Gate Type</Label>
              <Select value={actType} onValueChange={(v) => setActType(v as ActionItem["action_type"])}>
                <SelectTrigger className="mt-1 h-8 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="teams">Microsoft Teams (Workflows)</SelectItem>
                  <SelectItem value="pagerduty">PagerDuty Events v2</SelectItem>
                  <SelectItem value="slack">Slack Webhook</SelectItem>
                  <SelectItem value="webhook">Generic HTTPS / AWS SNS Webhook</SelectItem>
                  <SelectItem value="fail_pipeline">Fail Pipeline (Circuit Breaker Gate)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Trigger Condition</Label>
              <Input value={actCondition} onChange={(e) => setActCondition(e.target.value)} placeholder="failed_rules > 0 or dq_score < 95" className="mt-1 h-8 text-xs font-mono" />
            </div>
            {actType === "pagerduty" ? (
              <div>
                <Label className="text-xs">PagerDuty Routing Key</Label>
                <Input value={actRoutingKey} onChange={(e) => setActRoutingKey(e.target.value)} placeholder="32-char integration key" className="mt-1 h-8 text-xs" />
              </div>
            ) : actType !== "fail_pipeline" ? (
              <div>
                <Label className="text-xs">Webhook URL</Label>
                <Input value={actUrl} onChange={(e) => setActUrl(e.target.value)} placeholder="https://..." className="mt-1 h-8 text-xs" />
              </div>
            ) : null}
            <div>
              <Label className="text-xs">Cooldown (Minutes, anti-flood)</Label>
              <Input type="number" value={actCooldown} onChange={(e) => setActCooldown(Number(e.target.value))} className="mt-1 h-8 text-xs" />
            </div>
            <div className="flex items-end justify-between gap-2 pb-0.5">
              <div className="flex items-center gap-2">
                <Switch checked={actOnChange} onCheckedChange={setActOnChange} />
                <Label className="text-xs">Status change only</Label>
              </div>
              <Button size="sm" onClick={() => saveActionMut.mutate()} disabled={saveActionMut.isPending} className="h-8">
                Add Action
              </Button>
            </div>
          </div>

          {/* Configured Actions */}
          <div className="space-y-2">
            <div className="text-xs font-semibold text-muted-foreground">Configured Actions for {tableName}</div>
            {(actionsQuery.data?.items ?? []).length === 0 ? (
              <div className="text-xs text-muted-foreground">No alerting or gate actions configured yet.</div>
            ) : (
              <div className="divide-y rounded-md border">
                {(actionsQuery.data?.items ?? []).map((a) => (
                  <div key={a.action_id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="font-medium flex items-center gap-2">
                        <span>{a.name}</span>
                        <Badge variant="outline" className="text-[10px] uppercase">{a.action_type}</Badge>
                        <span className="text-muted-foreground font-mono">{a.condition}</span>
                      </div>
                      <div className="text-[11px] text-muted-foreground">
                        Cooldown: {a.cooldown_minutes}m · Scope: {a.table_name || "All tables"}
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
                            toast({ title: r.status === "ok" ? "Test succeeded" : "Test failed", description: r.message });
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
          </div>

          {/* Action Delivery History */}
          {(eventsQuery.data?.items ?? []).length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-semibold text-muted-foreground">Recent Action & Gate Events</div>
              <div className="divide-y rounded-md border max-h-48 overflow-y-auto">
                {(eventsQuery.data?.items ?? []).map((ev) => (
                  <div key={ev.event_id} className="flex items-center justify-between px-3 py-1.5 text-xs">
                    <div className="flex items-center gap-2 min-w-0">
                      {ev.status === "FIRED" ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                      ) : (
                        <XCircle className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                      )}
                      <span className="font-medium truncate">{ev.action_name}</span>
                      <Badge variant="secondary" className="text-[10px]">{ev.status}</Badge>
                      <span className="text-muted-foreground truncate">{ev.reason}</span>
                    </div>
                    <span className="text-[10px] text-muted-foreground shrink-0">{new Date(ev.timestamp).toLocaleTimeString()}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
