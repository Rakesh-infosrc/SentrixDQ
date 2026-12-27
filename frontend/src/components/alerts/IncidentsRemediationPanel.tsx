import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { toast } from "@/hooks/use-toast";
import { apiGet, apiPatchJson, apiPostJson } from "@/lib/api";
import { cn } from "@/lib/utils";
import {
  CheckCircle2,
  Clock,
  MessageSquare,
  Plus,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  Wrench,
} from "lucide-react";

export type IncidentTimelineItem = {
  type?: string;
  event_type?: string;
  user: string;
  timestamp: string;
  detail?: string | null;
};

export type IncidentNoteItem = {
  note_id: string;
  author: string;
  message: string;
  timestamp: string;
};

export type IncidentRecord = {
  incident_id: string;
  connection_id: string;
  title: string;
  description?: string | null;
  datasource: string;
  table_name: string;
  rule_id?: string | null;
  severity: "P1" | "P2" | "P3" | "P4";
  priority: string;
  status: string;
  team_id: string;
  team_name: string;
  assigned_user?: string | null;
  assigned_user_name?: string | null;
  sla_status: string;
  fix_explanation?: string | null;
  mtta_minutes?: number | null;
  mttr_minutes?: number | null;
  created_at: string;
  updated_at: string;
  comments?: IncidentNoteItem[];
  work_notes?: IncidentNoteItem[];
  activity_timeline?: IncidentTimelineItem[];
};

type AssignableUser = {
  user_id: string;
  username: string;
  name?: string | null;
  email?: string | null;
};

const NEXT_STATUS_OPTIONS: Record<string, string[]> = {
  NEW: ["ACKNOWLEDGED", "INVESTIGATING", "MITIGATED", "RESOLVED"],
  ACKNOWLEDGED: ["INVESTIGATING", "MITIGATED", "RESOLVED"],
  INVESTIGATING: ["MITIGATED", "RESOLVED"],
  MITIGATED: ["INVESTIGATING", "RESOLVED"],
  WAITING: ["INVESTIGATING", "RESOLVED"],
  REOPENED: ["ACKNOWLEDGED", "INVESTIGATING"],
  RESOLVED: ["CLOSED", "REOPENED"],
  CLOSED: [],
};

function severityBadgeClass(sev: string): string {
  if (sev === "P1") return "bg-red-50 text-red-700 border-red-200";
  if (sev === "P2") return "bg-amber-50 text-amber-700 border-amber-200";
  if (sev === "P3") return "bg-sky-50 text-sky-700 border-sky-200";
  return "bg-slate-50 text-slate-700 border-slate-200";
}

function statusBadgeClass(status: string): string {
  if (status === "RESOLVED" || status === "CLOSED") return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (status === "MITIGATED") return "bg-teal-50 text-teal-700 border-teal-200";
  if (status === "INVESTIGATING" || status === "ACKNOWLEDGED") return "bg-amber-50 text-amber-700 border-amber-200";
  return "bg-rose-50 text-rose-700 border-rose-200";
}

export function IncidentsRemediationPanel() {
  const [statusFilter, setStatusFilter] = React.useState("ALL");
  const [selectedId, setSelectedId] = React.useState<string | null>(null);

  // Create incident form state
  const [showCreate, setShowCreate] = React.useState(false);
  const [newTitle, setNewTitle] = React.useState("");
  const [newTable, setNewTable] = React.useState("");
  const [newRuleId, setNewRuleId] = React.useState("");
  const [newConnectionId, setNewConnectionId] = React.useState("workspace-native");
  const [newSeverity, setNewSeverity] = React.useState<"P1" | "P2" | "P3" | "P4">("P2");
  const [newDescription, setNewDescription] = React.useState("");

  // Remediation / investigation state
  const [remediationText, setRemediationText] = React.useState("");
  const [remediationStatus, setRemediationStatus] = React.useState<string>("MITIGATED");
  const [workNoteText, setWorkNoteText] = React.useState("");

  const incidentsQuery = useQuery({
    queryKey: ["incidents_v2_list", statusFilter],
    queryFn: () =>
      apiGet<{ items: IncidentRecord[]; count: number }>(
        statusFilter === "ALL" ? "/incidents/v2" : `/incidents/v2?status=${encodeURIComponent(statusFilter)}`,
      ),
  });

  const usersQuery = useQuery({
    queryKey: ["incidents_v2_assignable_users"],
    queryFn: () => apiGet<AssignableUser[]>("/incidents/v2/assignable-users?connection_id=workspace-native"),
  });

  const incidents = incidentsQuery.data?.items ?? [];
  const selected = React.useMemo(
    () => incidents.find((i) => i.incident_id === selectedId) ?? incidents[0] ?? null,
    [incidents, selectedId],
  );

  React.useEffect(() => {
    if (selected) {
      setRemediationText(selected.fix_explanation || "");
    }
  }, [selected?.incident_id]);

  const createMut = useMutation({
    mutationFn: () =>
      apiPostJson<IncidentRecord>("/incidents/v2", {
        title: newTitle.trim(),
        table_name: newTable.trim(),
        datasource: "databricks",
        connection_id: newConnectionId.trim() || "workspace-native",
        rule_id: newRuleId.trim() || undefined,
        severity: newSeverity,
        description: newDescription.trim() || undefined,
        source: "MANUAL",
        allow_duplicate: true,
      }),
    onSuccess: (inc) => {
      setSelectedId(inc.incident_id);
      setShowCreate(false);
      setNewTitle("");
      setNewRuleId("");
      setNewDescription("");
      void incidentsQuery.refetch();
      toast({ title: "Incident created", description: `${inc.incident_id} opened for ${inc.table_name}` });
    },
    onError: (e: unknown) =>
      toast({ title: "Failed to create incident", description: String(e), variant: "destructive" }),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Record<string, unknown> }) =>
      apiPatchJson<IncidentRecord>(`/incidents/v2/${id}`, payload),
    onSuccess: () => {
      void incidentsQuery.refetch();
      toast({ title: "Incident updated" });
    },
    onError: (e: unknown) =>
      toast({ title: "Update failed", description: String(e), variant: "destructive" }),
  });

  const remediateMut = useMutation({
    mutationFn: ({ id, action, status }: { id: string; action: string; status?: string }) =>
      apiPostJson<IncidentRecord>(`/incidents/v2/${id}/remediate`, {
        remediation_action: action,
        status: status && status !== "KEEP" ? status : undefined,
      }),
    onSuccess: () => {
      void incidentsQuery.refetch();
      toast({ title: "Remediation recorded", description: "Timeline and audit log updated." });
    },
    onError: (e: unknown) =>
      toast({ title: "Remediation failed", description: String(e), variant: "destructive" }),
  });

  const noteMut = useMutation({
    mutationFn: ({ id, note }: { id: string; note: string }) =>
      apiPostJson<IncidentRecord>(`/incidents/v2/${id}/work-note`, { note }),
    onSuccess: () => {
      setWorkNoteText("");
      void incidentsQuery.refetch();
      toast({ title: "Investigation note recorded" });
    },
    onError: (e: unknown) =>
      toast({ title: "Note failed", description: String(e), variant: "destructive" }),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Select value={statusFilter} onValueChange={setStatusFilter}>
            <SelectTrigger className="h-8 w-44 text-xs">
              <SelectValue placeholder="Filter status" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="ALL">All Statuses</SelectItem>
              <SelectItem value="NEW">New</SelectItem>
              <SelectItem value="ACKNOWLEDGED">Acknowledged</SelectItem>
              <SelectItem value="INVESTIGATING">Investigating</SelectItem>
              <SelectItem value="MITIGATED">Mitigated</SelectItem>
              <SelectItem value="RESOLVED">Resolved</SelectItem>
              <SelectItem value="CLOSED">Closed</SelectItem>
            </SelectContent>
          </Select>
          <Button variant="outline" size="sm" className="h-8 text-xs gap-1.5" onClick={() => void incidentsQuery.refetch()}>
            <RefreshCw className={cn("h-3.5 w-3.5", incidentsQuery.isFetching && "animate-spin")} />
            Refresh
          </Button>
        </div>
        <Button size="sm" className="h-8 rounded-full px-4 text-xs gap-1.5" onClick={() => setShowCreate((v) => !v)}>
          <Plus className="h-3.5 w-3.5" />
          {showCreate ? "Close Form" : "New Incident"}
        </Button>
      </div>

      {showCreate && (
        <Card className="border-sky-200/80">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">Open Data Quality Incident</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <Label className="text-xs">Title *</Label>
              <Input value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="Null spike in billing amount" className="mt-1 h-8 text-xs" />
            </div>
            <div>
              <Label className="text-xs">Table Name *</Label>
              <Input value={newTable} onChange={(e) => setNewTable(e.target.value)} placeholder="catalog.schema.table" className="mt-1 h-8 text-xs font-mono" />
            </div>
            <div>
              <Label className="text-xs">Severity</Label>
              <Select value={newSeverity} onValueChange={(v) => setNewSeverity(v as "P1" | "P2" | "P3" | "P4")}>
                <SelectTrigger className="mt-1 h-8 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="P1">P1 (Critical · 30m SLA)</SelectItem>
                  <SelectItem value="P2">P2 (High · 2h SLA)</SelectItem>
                  <SelectItem value="P3">P3 (Medium · 6h SLA)</SelectItem>
                  <SelectItem value="P4">P4 (Low · 24h SLA)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Connection ID</Label>
              <Input value={newConnectionId} onChange={(e) => setNewConnectionId(e.target.value)} className="mt-1 h-8 text-xs font-mono" />
            </div>
            <div>
              <Label className="text-xs">Rule ID (Optional)</Label>
              <Input value={newRuleId} onChange={(e) => setNewRuleId(e.target.value)} placeholder="R-1" className="mt-1 h-8 text-xs font-mono" />
            </div>
            <div>
              <Label className="text-xs">Description</Label>
              <Input value={newDescription} onChange={(e) => setNewDescription(e.target.value)} placeholder="Observed regression details" className="mt-1 h-8 text-xs" />
            </div>
            <div className="md:col-span-3 flex justify-end">
              <Button
                size="sm"
                className="h-8 rounded-full px-4 text-xs"
                disabled={!newTitle.trim() || !newTable.trim() || createMut.isPending}
                onClick={() => createMut.mutate()}
              >
                Create Incident
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Incident Queue */}
        <Card className="lg:col-span-5">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-red-500" />
              Incidents ({incidents.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {incidents.length === 0 ? (
              <div className="p-8 text-center text-xs text-muted-foreground">
                No incidents found. Failed DQ rules automatically open incidents here, or you can open one manually.
              </div>
            ) : (
              <div className="divide-y max-h-[520px] overflow-y-auto">
                {incidents.map((inc) => (
                  <button
                    key={inc.incident_id}
                    type="button"
                    onClick={() => setSelectedId(inc.incident_id)}
                    className={cn(
                      "w-full text-left p-3 hover:bg-slate-50 transition-colors space-y-1",
                      selected?.incident_id === inc.incident_id && "bg-sky-50/70 border-l-2 border-sky-600",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-bold text-slate-700">{inc.incident_id}</span>
                      <div className="flex items-center gap-1.5">
                        <Badge variant="outline" className={cn("text-[10px]", severityBadgeClass(inc.severity))}>{inc.severity}</Badge>
                        <Badge variant="outline" className={cn("text-[10px]", statusBadgeClass(inc.status))}>{inc.status}</Badge>
                      </div>
                    </div>
                    <div className="text-xs font-semibold text-slate-900 truncate">{inc.title}</div>
                    <div className="text-[11px] text-muted-foreground truncate flex items-center justify-between">
                      <span>{inc.table_name}</span>
                      <span>{inc.assigned_user_name || inc.assigned_user || "Unassigned"}</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Investigation, Assignment, Remediation & Timeline */}
        <Card className="lg:col-span-7">
          {!selected ? (
            <CardContent className="p-10 text-center text-xs text-muted-foreground">
              Select an incident to inspect ownership, lifecycle transitions, remediation actions, and audit timeline.
            </CardContent>
          ) : (
            <CardContent className="p-5 space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b pb-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs font-bold text-sky-700">{selected.incident_id}</span>
                    <Badge variant="outline" className={cn("text-[10px]", severityBadgeClass(selected.severity))}>{selected.severity}</Badge>
                    <Badge variant="outline" className={cn("text-[10px]", statusBadgeClass(selected.status))}>{selected.status}</Badge>
                    <Badge variant="secondary" className="text-[10px]">SLA: {selected.sla_status}</Badge>
                  </div>
                  <h3 className="text-sm font-bold text-slate-900">{selected.title}</h3>
                  <p className="text-xs text-muted-foreground">{selected.table_name}{selected.rule_id ? ` · Rule ${selected.rule_id}` : ""}</p>
                </div>
                <div className="text-right text-[11px] text-muted-foreground space-y-0.5">
                  <div>MTTA: {selected.mtta_minutes != null ? `${selected.mtta_minutes}m` : "—"} · MTTR: {selected.mttr_minutes != null ? `${selected.mttr_minutes}m` : "—"}</div>
                  <div>Updated {new Date(selected.updated_at).toLocaleString()}</div>
                </div>
              </div>

              {/* Assignment & Lifecycle Transitions */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <Label className="text-xs flex items-center gap-1.5">
                    <UserCheck className="h-3.5 w-3.5 text-sky-600" />
                    Assigned Owner
                  </Label>
                  <Select
                    value={selected.assigned_user || "__unassigned__"}
                    onValueChange={(val) => {
                      if (val === "__unassigned__") return;
                      updateMut.mutate({ id: selected.incident_id, payload: { assigned_user: val, assigned_user_name: val } });
                    }}
                  >
                    <SelectTrigger className="mt-1 h-8 text-xs">
                      <SelectValue placeholder="Assign owner..." />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__unassigned__">Unassigned</SelectItem>
                      {(usersQuery.data ?? []).map((u) => (
                        <SelectItem key={u.user_id} value={u.username}>
                          {u.name ? `${u.name} (${u.username})` : u.username}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div>
                  <Label className="text-xs flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 text-amber-600" />
                    Lifecycle Transition
                  </Label>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {(NEXT_STATUS_OPTIONS[selected.status] ?? []).length === 0 ? (
                      <span className="text-xs text-muted-foreground py-1">Terminal state ({selected.status})</span>
                    ) : (
                      (NEXT_STATUS_OPTIONS[selected.status] ?? []).map((nextSt) => (
                        <Button
                          key={nextSt}
                          size="sm"
                          variant="outline"
                          className="h-7 px-2.5 text-[11px]"
                          disabled={updateMut.isPending}
                          onClick={() => updateMut.mutate({ id: selected.incident_id, payload: { status: nextSt } })}
                        >
                          Move to {nextSt}
                        </Button>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* Remediation Action */}
              <div className="rounded-xl border bg-slate-50/70 p-3.5 space-y-2.5">
                <div className="text-xs font-semibold flex items-center gap-1.5 text-slate-800">
                  <Wrench className="h-3.5 w-3.5 text-teal-600" />
                  Record Remediation &amp; Resolution
                </div>
                <Textarea
                  value={remediationText}
                  onChange={(e) => setRemediationText(e.target.value)}
                  placeholder="Describe root cause, pipeline backfill, quarantine/DLQ action, or rule adjustment..."
                  className="text-xs min-h-[68px] bg-white"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Select value={remediationStatus} onValueChange={setRemediationStatus}>
                    <SelectTrigger className="h-8 w-56 text-xs bg-white">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="KEEP">Keep current status ({selected.status})</SelectItem>
                      {(NEXT_STATUS_OPTIONS[selected.status] ?? []).includes("MITIGATED") && (
                        <SelectItem value="MITIGATED">Transition to MITIGATED</SelectItem>
                      )}
                      {(NEXT_STATUS_OPTIONS[selected.status] ?? []).includes("RESOLVED") && (
                        <SelectItem value="RESOLVED">Transition to RESOLVED</SelectItem>
                      )}
                    </SelectContent>
                  </Select>
                  <Button
                    size="sm"
                    className="h-8 rounded-full px-4 text-xs gap-1.5"
                    disabled={!remediationText.trim() || remediateMut.isPending}
                    onClick={() =>
                      remediateMut.mutate({
                        id: selected.incident_id,
                        action: remediationText.trim(),
                        status: remediationStatus,
                      })
                    }
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Save Remediation
                  </Button>
                </div>
              </div>

              {/* Investigation Work Note */}
              <div className="space-y-2">
                <Label className="text-xs flex items-center gap-1.5">
                  <MessageSquare className="h-3.5 w-3.5 text-indigo-600" />
                  Investigation Work Note
                </Label>
                <div className="flex gap-2">
                  <Input
                    value={workNoteText}
                    onChange={(e) => setWorkNoteText(e.target.value)}
                    placeholder="Add root-cause findings or triage note..."
                    className="h-8 text-xs"
                  />
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-8 text-xs shrink-0"
                    disabled={!workNoteText.trim() || noteMut.isPending}
                    onClick={() => noteMut.mutate({ id: selected.incident_id, note: workNoteText.trim() })}
                  >
                    Add Note
                  </Button>
                </div>
              </div>

              {/* Activity Timeline */}
              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700">Traceable Activity Timeline</div>
                <div className="divide-y rounded-lg border max-h-44 overflow-y-auto text-xs">
                  {[...(selected.activity_timeline ?? [])].reverse().map((evt, idx) => (
                    <div key={`${evt.timestamp}-${idx}`} className="p-2 flex items-start justify-between gap-2">
                      <div>
                        <span className="font-semibold text-slate-800">{evt.type || evt.event_type}</span>
                        <span className="text-muted-foreground"> · {evt.user}</span>
                        {evt.detail && <div className="text-[11px] text-slate-600 mt-0.5">{evt.detail}</div>}
                      </div>
                      <span className="text-[10px] text-muted-foreground shrink-0">{new Date(evt.timestamp).toLocaleString()}</span>
                    </div>
                  ))}
                </div>
              </div>
            </CardContent>
          )}
        </Card>
      </div>
    </div>
  );
}
