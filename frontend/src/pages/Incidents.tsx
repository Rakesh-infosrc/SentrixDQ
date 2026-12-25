import * as React from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { format, formatDistanceToNow } from "date-fns";
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  CheckCircle2,
  Clock,
  Filter,
  MessageSquare,
  RefreshCcw,
  Search,
  ShieldAlert,
  Sparkles,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { apiGet, apiPatchJson, apiPostJson } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useAICopilot } from "@/contexts/AICopilotContext";
import { useConnectionContext } from "@/contexts/ConnectionContext";

type IncidentStatus = "NEW" | "ACKNOWLEDGED" | "INVESTIGATING" | "MITIGATED" | "WAITING" | "RESOLVED" | "CLOSED" | "REOPENED";
type Severity = "P1" | "P2" | "P3" | "P4";
type SLAStatus = "HEALTHY" | "APPROACHING" | "BREACHED";
type Priority = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
type Urgency = "HIGH" | "MEDIUM" | "LOW";
type Impact = "BUSINESS" | "OPERATIONAL" | "DASHBOARD";

type TimelineEvent = {
  type?: string;
  event_type?: string;
  user: string;
  timestamp: string;
  detail?: string;
};

type IncidentNote = {
  note_id: string;
  author: string;
  message: string;
  timestamp: string;
};

type IncidentWatcher = {
  user_id?: string | null;
  username: string;
  name?: string | null;
  email?: string | null;
};

type Incident = {
  incident_id: string;
  connection_id: string;
  datasource: string;
  table_name: string;
  title: string;
  description?: string;
  app_id?: string | null;
  app_name?: string | null;
  team_id?: string | null;
  team_name?: string | null;
  assigned_user_id?: string | null;
  assigned_user?: string | null;
  assigned_user_name?: string | null;
  severity: Severity;
  priority: Priority;
  urgency?: Urgency;
  impact: Impact;
  status: IncidentStatus;
  sla_status?: SLAStatus;
  current_sla_health?: SLAStatus;
  sla_response_deadline?: string | null;
  sla_resolution_deadline?: string | null;
  escalation_policy?: string | null;
  escalation_queue?: string | null;
  watchers?: IncidentWatcher[];
  comments?: IncidentNote[];
  work_notes?: IncidentNote[];
  activity_timeline?: TimelineEvent[];
  fix_explanation?: string;
  created_at: string;
  updated_at: string;
  resolved_at?: string | null;
};

type UserOption = {
  user_id: string;
  username: string;
  name?: string;
  email?: string;
  team_ids?: string[];
};

const FILTER_KEYS = new Set(["severity", "status", "team", "app", "table", "assignee", "sla"]);
const STATUS_OPTIONS: IncidentStatus[] = ["NEW", "ACKNOWLEDGED", "INVESTIGATING", "MITIGATED", "WAITING", "RESOLVED", "CLOSED", "REOPENED"];

function parseSmartSearch(value: string) {
  const filters: Record<string, string> = {};
  const free: string[] = [];
  value.split(/\s+/).filter(Boolean).forEach((part) => {
    const idx = part.indexOf(":");
    if (idx > 0) {
      const key = part.slice(0, idx).toLowerCase();
      const val = part.slice(idx + 1);
      if (FILTER_KEYS.has(key) && val) {
        filters[key] = val;
        return;
      }
    }
    free.push(part);
  });
  return { filters, search: free.join(" ") };
}

function incidentQueryString(smart: string, timeRange: string) {
  const params = new URLSearchParams();
  const parsed = parseSmartSearch(smart);
  Object.entries(parsed.filters).forEach(([key, value]) => {
    params.set(key === "status" ? "status" : key, value.toUpperCase());
  });
  if (parsed.search) params.set("search", parsed.search);
  params.set("time_range", timeRange);
  return params.toString();
}

function severityClass(severity: Severity) {
  return {
    P1: "bg-red-50 text-red-700 border-red-200",
    P2: "bg-orange-50 text-orange-700 border-orange-200",
    P3: "bg-amber-50 text-amber-700 border-amber-200",
    P4: "bg-slate-50 text-slate-700 border-slate-200",
  }[severity];
}

function statusClass(status: IncidentStatus) {
  switch (status) {
    case "RESOLVED":
    case "CLOSED":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "MITIGATED":
      return "bg-indigo-50 text-indigo-700 border-indigo-200";
    case "WAITING":
      return "bg-blue-50 text-blue-700 border-blue-200";
    case "REOPENED":
      return "bg-rose-50 text-rose-700 border-rose-200";
    default:
      return "bg-amber-50 text-amber-700 border-amber-200";
  }
}

function slaClass(status?: SLAStatus) {
  return {
    HEALTHY: "bg-emerald-50 text-emerald-700 border-emerald-200",
    APPROACHING: "bg-amber-50 text-amber-700 border-amber-200",
    BREACHED: "bg-red-50 text-red-700 border-red-200",
  }[status || "HEALTHY"];
}

function displayUserName(user?: { name?: string | null; username?: string | null } | null) {
  return user?.name || user?.username || "Unassigned";
}

function formatDeadline(value?: string | null) {
  return value ? format(new Date(value), "PPpp") : "n/a";
}

export default function Incidents() {
  const { id } = useParams();
  return id ? <IncidentDetail incidentId={id} /> : <IncidentList />;
}

function IncidentList() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { refreshConnections } = useConnectionContext();
  const [smart, setSmart] = React.useState("");
  const [timeRange, setTimeRange] = React.useState("7d");

  const query = incidentQueryString(smart, timeRange);
  const { data: incidents = [], isFetching } = useQuery({
    queryKey: ["incidents-v2", query],
    queryFn: () => apiGet<Incident[]>(`/incidents/v2?${query}`),
    enabled: true,
  });

  const active = incidents.filter((item) => !["RESOLVED", "CLOSED"].includes(item.status));
  const p1 = active.filter((item) => item.severity === "P1");
  const breached = active.filter((item) => (item.current_sla_health || item.sla_status) === "BREACHED");
  const resolved = incidents.filter((item) => item.resolved_at);
  const avgResolutionMins = resolved.length
    ? Math.round(
        resolved.reduce(
          (sum, item) => sum + (new Date(item.resolved_at!).getTime() - new Date(item.created_at).getTime()) / 60000,
          0,
        ) / resolved.length,
      )
    : 0;

  const chips = Object.entries(parseSmartSearch(smart).filters);
  const injectFilter = (token: string) => setSmart((prev) => `${prev} ${token}`.trim());
  const removeFilter = (key: string) => {
    const parsed = parseSmartSearch(smart);
    delete parsed.filters[key];
    const parts = [parsed.search, ...Object.entries(parsed.filters).map(([k, v]) => `${k}:${v}`)].filter(Boolean);
    setSmart(parts.join(" "));
  };

  return (
    <div className="flex h-full flex-col overflow-y-auto bg-slate-50/60">
      <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-5 p-6">
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div>
            <h1 className="text-2xl font-black tracking-tight text-slate-900">Incident Command Center</h1>
            <p className="text-sm text-slate-500">Team-owned operational incidents, SLA pressure, and collaboration history.</p>
          </div>
          <Button
            variant="outline"
            className="gap-2 bg-white"
            onClick={async () => {
              await refreshConnections();
              queryClient.invalidateQueries({ queryKey: ["incidents-v2"] });
            }}
          >
            <RefreshCcw className={cn("h-4 w-4", isFetching && "animate-spin")} />
            Sync
          </Button>
        </div>

        <div className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-3 shadow-sm md:flex-row md:items-center">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={smart}
              onChange={(e) => setSmart(e.target.value)}
              placeholder="Search incidents..."
              className="pl-9 text-sm"
            />
          </div>
          <Select value={timeRange} onValueChange={setTimeRange}>
            <SelectTrigger className="w-full md:w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="24h">Last 24 hours</SelectItem>
              <SelectItem value="7d">Last 7 days</SelectItem>
              <SelectItem value="30d">Last 30 days</SelectItem>
              <SelectItem value="all">All time</SelectItem>
            </SelectContent>
          </Select>
        </div>

        {chips.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <Filter className="h-4 w-4 text-slate-400" />
            {chips.map(([key, value]) => (
              <Badge key={key} variant="outline" className="gap-2 bg-white px-2 py-1">
                {key}:{value}
                <button className="text-slate-400 hover:text-slate-700" onClick={() => removeFilter(key)}>x</button>
              </Badge>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <KpiCard title="Active Incidents" value={active.length} icon={ShieldAlert} onClick={() => setSmart("")} />
          <KpiCard title="P1 Incidents" value={p1.length} icon={AlertTriangle} tone="red" onClick={() => injectFilter("severity:P1")} />
          <KpiCard title="SLA Breached" value={breached.length} icon={Clock} tone="amber" onClick={() => injectFilter("sla:breached")} />
          <KpiCard title="Avg MTTR" value={avgResolutionMins ? `${avgResolutionMins}m` : "n/a"} icon={CheckCircle2} tone="emerald" />
        </div>

        <Card className="overflow-hidden border-slate-200 shadow-sm">
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1280px] text-left text-sm">
                <thead className="border-b bg-slate-50 text-[11px] font-black uppercase tracking-widest text-slate-500">
                  <tr>
                    {["Incident", "Asset", "Application", "Assigned To", "Severity", "Priority", "Urgency", "Impact", "SLA", "Status", "Created"].map((heading) => (
                      <th key={heading} className="px-4 py-3">{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {incidents.map((incident) => (
                    <tr
                      key={incident.incident_id}
                      className="cursor-pointer transition-colors hover:bg-slate-50"
                      onClick={() => navigate(`/incidents/${incident.incident_id}`)}
                    >
                      <td className="max-w-[220px] px-4 py-3">
                        <div className="font-bold text-indigo-700">{incident.incident_id}</div>
                        <div className="truncate font-semibold text-slate-900">{incident.title}</div>
                      </td>
                      <td className="max-w-[200px] px-4 py-3">
                        <div className="truncate text-xs font-medium text-slate-700">{incident.table_name}</div>
                      </td>
                      <td className="px-4 py-3 text-slate-700">{incident.app_name || "—"}</td>
                      <td className="px-4 py-3 text-slate-700">{incident.assigned_user_name || incident.assigned_user || "Unassigned"}</td>
                      <td className="px-4 py-3"><Badge variant="outline" className={severityClass(incident.severity)}>{incident.severity}</Badge></td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="border-slate-200 bg-slate-50 text-slate-700">{incident.priority}</Badge>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="border-slate-200 bg-slate-50 text-slate-700">{incident.urgency || "MEDIUM"}</Badge>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="border-slate-200 bg-slate-50 text-slate-700">{incident.impact}</Badge>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className={slaClass(incident.current_sla_health || incident.sla_status)}>
                          {incident.current_sla_health || incident.sla_status || "HEALTHY"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3"><Badge variant="outline" className={statusClass(incident.status)}>{incident.status}</Badge></td>
                      <td className="px-4 py-3 text-xs text-slate-500">{formatDistanceToNow(new Date(incident.created_at), { addSuffix: true })}</td>
                    </tr>
                  ))}
                  {incidents.length === 0 && (
                    <tr>
                      <td colSpan={11} className="px-4 py-12 text-center">
                        <div className="flex flex-col items-center justify-center gap-2">
                          <div className="text-sm font-semibold text-slate-900">No incidents found</div>
                          <div className="max-w-xs text-xs text-slate-500">
                            {smart ? "No incidents match your current search filters. Try clearing some filters or searching for something else." : "There are no incidents logged in the system yet."}
                          </div>
                          {smart && (
                            <Button variant="link" size="sm" onClick={() => setSmart("")} className="mt-2 text-indigo-600">
                              Clear all filters
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function KpiCard({ title, value, icon: Icon, tone = "indigo", onClick }: { title: string; value: React.ReactNode; icon: any; tone?: string; onClick?: () => void }) {
  const toneClass = {
    indigo: "bg-indigo-50 text-indigo-700",
    red: "bg-red-50 text-red-700",
    amber: "bg-amber-50 text-amber-700",
    emerald: "bg-emerald-50 text-emerald-700",
  }[tone] || "bg-indigo-50 text-indigo-700";
  return (
    <button onClick={onClick} className="rounded-lg border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-indigo-200 hover:shadow-md">
      <div className="flex items-center justify-between">
        <div className="text-[11px] font-black uppercase tracking-widest text-slate-500">{title}</div>
        <div className={cn("rounded-md p-2", toneClass)}><Icon className="h-4 w-4" /></div>
      </div>
      <div className="mt-3 text-2xl font-black text-slate-900">{value}</div>
    </button>
  );
}

function IncidentDetail({ incidentId }: { incidentId: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { setIsOpen: setCopilotOpen, sendMessage: sendCopilotMessage } = useAICopilot();
  const [assignedUserId, setAssignedUserId] = React.useState("");
  const [status, setStatus] = React.useState<IncidentStatus>("NEW");
  const [severity, setSeverity] = React.useState<Severity>("P3");
  const [priority, setPriority] = React.useState<Priority>("MEDIUM");
  const [urgency, setUrgency] = React.useState<Urgency>("MEDIUM");
  const [impact, setImpact] = React.useState<Impact>("OPERATIONAL");
  const [comment, setComment] = React.useState("");
  const [workNote, setWorkNote] = React.useState("");

  const { data: incident, isLoading } = useQuery({
    queryKey: ["incident-v2", incidentId],
    queryFn: () => apiGet<Incident>(`/incidents/v2/${incidentId}`),
  });

  const resolvedAppId = incident?.app_id || "";

  const { data: assignableUsers = [] } = useQuery({
    queryKey: ["incident-detail-assignable", incident?.connection_id, resolvedAppId],
    queryFn: () => {
      const params = new URLSearchParams({ connection_id: incident!.connection_id });
      if (resolvedAppId) params.set("app_id", resolvedAppId);
      return apiGet<UserOption[]>(`/incidents/v2/assignable-users?${params.toString()}`);
    },
    enabled: Boolean(incident?.connection_id),
  });

  React.useEffect(() => {
    if (!incident) return;
    setAssignedUserId(incident.assigned_user_id || "");
    setStatus(incident.status);
    setSeverity(incident.severity);
    setPriority(incident.priority);
    setUrgency((incident.urgency as Urgency) || "MEDIUM");
    setImpact(incident.impact);
  }, [incident]);

  const selectedUser = React.useMemo(
    () => assignableUsers.find((user) => user.user_id === assignedUserId) || null,
    [assignedUserId, assignableUsers],
  );

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["incident-v2", incidentId] });
    queryClient.invalidateQueries({ queryKey: ["incidents-v2"] });
    queryClient.invalidateQueries({ queryKey: ["team"] });
    queryClient.invalidateQueries({ queryKey: ["app_detail"] });
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      apiPatchJson<Incident>(`/incidents/v2/${incidentId}`, {
        assigned_user_id: selectedUser?.user_id || null,
        assigned_user: selectedUser?.username || null,
        assigned_user_name: selectedUser?.name || selectedUser?.username || null,
        status,
        severity,
        priority,
        urgency,
        impact,
      }),
    onSuccess: invalidate,
  });

  const commentMutation = useMutation({
    mutationFn: () => apiPostJson<Incident>(`/incidents/v2/${incidentId}/comment`, { comment }),
    onSuccess: () => {
      setComment("");
      invalidate();
    },
  });

  const workNoteMutation = useMutation({
    mutationFn: () => apiPostJson<Incident>(`/incidents/v2/${incidentId}/work-note`, { note: workNote }),
    onSuccess: () => {
      setWorkNote("");
      invalidate();
    },
  });

  if (isLoading || !incident) {
    return <div className="p-8 text-sm text-slate-500">Loading incident...</div>;
  }

  const timeline = [...(incident.activity_timeline || [])].sort(
    (a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime(),
  );
  const comments = incident.comments || [];
  const workNotes = incident.work_notes || [];

  const PRIORITY_OPTIONS: Priority[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
  const URGENCY_OPTIONS: Urgency[] = ["HIGH", "MEDIUM", "LOW"];
  const IMPACT_OPTIONS: Impact[] = ["BUSINESS", "OPERATIONAL", "DASHBOARD"];
  const SEVERITY_OPTIONS: Severity[] = ["P1", "P2", "P3", "P4"];

  const handleAnalyzeWithAI = () => {
    setCopilotOpen(true);
    sendCopilotMessage(
      `Analyze the root cause, ownership recommendation, severity, impact, and next actions for incident ${incident.incident_id} on ${incident.datasource}:${incident.table_name}`,
      incident.incident_id,
      "incident",
    );
  };

  return (
    <div className="flex h-full flex-col overflow-y-auto bg-slate-50/60">
      <div className="mx-auto flex w-full max-w-[1500px] flex-col gap-5 p-6">
        <div className="flex items-center justify-between">
          <Button variant="ghost" className="gap-2 text-slate-500" onClick={() => navigate("/incidents")}>
            <ArrowLeft className="h-4 w-4" />
            Back to Incidents
          </Button>
          <div className="flex items-center gap-2">
            <Badge variant="outline" className={severityClass(incident.severity)}>{incident.severity}</Badge>
            <Badge variant="outline" className={statusClass(status)}>{status}</Badge>
            <Badge variant="outline" className={slaClass(incident.current_sla_health || incident.sla_status)}>
              {incident.current_sla_health || incident.sla_status || "HEALTHY"}
            </Badge>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div>
              <div className="text-xs font-black uppercase tracking-widest text-indigo-600">{incident.incident_id}</div>
              <h1 className="mt-1 text-2xl font-black tracking-tight text-slate-900">{incident.title}</h1>
              <p className="mt-2 max-w-3xl text-sm text-slate-500">{incident.description || "No description provided."}</p>
            </div>
            <Button onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending} className="gap-2">
              <CheckCircle2 className="h-4 w-4" />
              Save Changes
            </Button>
          </div>
        </div>

        <Tabs defaultValue="summary" className="space-y-4">
          <TabsList className="bg-white">
            <TabsTrigger value="summary">Summary</TabsTrigger>
            <TabsTrigger value="collaboration">Collaboration</TabsTrigger>
            <TabsTrigger value="timeline">Activity</TabsTrigger>
            <TabsTrigger value="rca" className="gap-1.5">
              <Sparkles className="h-3 w-3" />
              AI Assistant
            </TabsTrigger>
          </TabsList>

          <TabsContent value="summary">
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_360px]">
              <div className="space-y-4">
                <Card>
                  <CardHeader><CardTitle className="text-sm">Asset & Application</CardTitle></CardHeader>
                  <CardContent className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
                    <SummaryItem label="Asset" value={incident.table_name} />
                    <SummaryItem label="Application" value={incident.app_name || "Not in any application"} />
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader><CardTitle className="text-sm">Priority & Severity</CardTitle></CardHeader>
                  <CardContent className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Severity</label>
                      <Select value={severity} onValueChange={(v) => setSeverity(v as Severity)}>
                        <SelectTrigger><SelectValue /></SelectTrigger>
                        <SelectContent>
                          {SEVERITY_OPTIONS.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Priority</label>
                      <Select value={priority} onValueChange={(v) => setPriority(v as Priority)}>
                        <SelectTrigger><SelectValue /></SelectTrigger>
                        <SelectContent>
                          {PRIORITY_OPTIONS.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Urgency</label>
                      <Select value={urgency} onValueChange={(v) => setUrgency(v as Urgency)}>
                        <SelectTrigger><SelectValue /></SelectTrigger>
                        <SelectContent>
                          {URGENCY_OPTIONS.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Impact</label>
                      <Select value={impact} onValueChange={(v) => setImpact(v as Impact)}>
                        <SelectTrigger><SelectValue /></SelectTrigger>
                        <SelectContent>
                          {IMPACT_OPTIONS.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader><CardTitle className="text-sm">SLA Preview</CardTitle></CardHeader>
                  <CardContent className="grid grid-cols-1 gap-4 text-sm md:grid-cols-3">
                    <SummaryItem label="Response SLA" value={formatDeadline(incident.sla_response_deadline)} />
                    <SummaryItem label="Resolution SLA" value={formatDeadline(incident.sla_resolution_deadline)} />
                    <SummaryItem label="SLA Health" value={incident.current_sla_health || incident.sla_status || "HEALTHY"} />
                  </CardContent>
                </Card>
              </div>

              <Card>
                <CardHeader><CardTitle className="text-sm">Assignment</CardTitle></CardHeader>
                <CardContent className="space-y-3">
                  <div className="space-y-2">
                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Assign to</label>
                    <Select value={assignedUserId || "__UNASSIGNED__"} onValueChange={(value) => setAssignedUserId(value === "__UNASSIGNED__" ? "" : value)}>
                      <SelectTrigger><SelectValue placeholder="Select assignee" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__UNASSIGNED__">Unassigned</SelectItem>
                        {assignableUsers.map((user) => (
                          <SelectItem key={user.user_id} value={user.user_id}>{displayUserName(user)}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <p className="text-xs text-slate-500">
                      {resolvedAppId
                        ? "Showing members with access to this application."
                        : "Showing all eligible users for this connection."}
                    </p>
                  </div>
                  <div className="space-y-2">
                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Status</label>
                    <Select value={status} onValueChange={(value) => setStatus(value as IncidentStatus)}>
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        {STATUS_OPTIONS.map((option) => <SelectItem key={option} value={option}>{option}</SelectItem>)}
                      </SelectContent>
                    </Select>
                  </div>
                  <Button className="w-full gap-2" onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending}>
                    <CheckCircle2 className="h-4 w-4" />
                    Save Changes
                  </Button>
                </CardContent>
              </Card>
            </div>
          </TabsContent>

          <TabsContent value="timeline">
            <Card>
              <CardHeader><CardTitle className="text-sm">Activity Timeline</CardTitle></CardHeader>
              <CardContent>
                <ScrollArea className="h-[420px] pr-4">
                  <div className="space-y-5">
                    {timeline.length > 0 ? timeline.map((event, index) => (
                      <div key={`${event.timestamp}-${index}`} className="grid grid-cols-[96px_20px_1fr] gap-3 text-sm">
                        <div className="text-xs font-bold text-slate-500">{format(new Date(event.timestamp), "MMM d, HH:mm")}</div>
                        <div className="relative flex justify-center">
                          <div className="h-3 w-3 rounded-full bg-indigo-600" />
                          {index < timeline.length - 1 && <div className="absolute top-3 h-12 w-px bg-slate-200" />}
                        </div>
                        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                          <div className="text-[10px] font-black uppercase tracking-widest text-slate-500">{event.type || event.event_type}</div>
                          <div className="mt-1 font-semibold text-slate-900">{event.detail || "Activity recorded"}</div>
                          <div className="mt-1 text-xs text-slate-400">{event.user}</div>
                        </div>
                      </div>
                    )) : (
                      <div className="text-sm text-slate-500">No timeline activity yet.</div>
                    )}
                  </div>
                </ScrollArea>
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="collaboration">
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader><CardTitle className="text-sm">Customer Comments</CardTitle></CardHeader>
                <CardContent className="space-y-3">
                  <Textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Business-facing update or stakeholder communication..." />
                  <Button
                    variant="outline"
                    className="w-full gap-2"
                    onClick={() => commentMutation.mutate()}
                    disabled={!comment.trim() || commentMutation.isPending}
                  >
                    <MessageSquare className="h-4 w-4" />
                    Add Comment
                  </Button>
                  <ScrollArea className="h-[260px] pr-4">
                    <div className="space-y-3">
                      {comments.length > 0 ? comments.map((note) => <NoteCard key={note.note_id} note={note} tone="comment" />) : (
                        <div className="text-sm text-slate-500">No customer comments yet.</div>
                      )}
                    </div>
                  </ScrollArea>
                </CardContent>
              </Card>

              <Card>
                <CardHeader><CardTitle className="text-sm">Internal Work Notes</CardTitle></CardHeader>
                <CardContent className="space-y-3">
                  <Textarea value={workNote} onChange={(e) => setWorkNote(e.target.value)} placeholder="Operator notes, mitigation, escalation, or investigation details..." />
                  <Button
                    variant="outline"
                    className="w-full gap-2"
                    onClick={() => workNoteMutation.mutate()}
                    disabled={!workNote.trim() || workNoteMutation.isPending}
                  >
                    <ShieldAlert className="h-4 w-4" />
                    Add Work Note
                  </Button>
                  <ScrollArea className="h-[260px] pr-4">
                    <div className="space-y-3">
                      {workNotes.length > 0 ? workNotes.map((note) => <NoteCard key={note.note_id} note={note} tone="work" />) : (
                        <div className="text-sm text-slate-500">No internal work notes yet.</div>
                      )}
                    </div>
                  </ScrollArea>
                </CardContent>
              </Card>
            </div>
          </TabsContent>

          <TabsContent value="rca">
            <div className="space-y-4">
              <Card className="overflow-hidden border-indigo-100 bg-[radial-gradient(circle_at_top_left,_rgba(99,102,241,0.06),_transparent_55%),linear-gradient(135deg,_rgba(248,250,252,1),_rgba(238,242,255,0.9))]">
                <CardContent className="p-6">
                  <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex items-start gap-3">
                      <div className="rounded-xl bg-indigo-600 p-2.5 text-white shadow-lg shadow-indigo-500/20">
                        <Bot className="h-5 w-5" />
                      </div>
                      <div>
                        <h3 className="text-sm font-black uppercase tracking-widest text-indigo-900">AI Observability Assistant</h3>
                        <p className="mt-1 max-w-2xl text-sm text-slate-600">
                          Root cause analysis, impact summary, suggested ownership, severity guidance, and recommended remediation actions for this incident.
                        </p>
                      </div>
                    </div>
                    <Button onClick={handleAnalyzeWithAI} className="gap-2 bg-indigo-600 hover:bg-indigo-700">
                      <Sparkles className="h-4 w-4" />
                      Analyze with Copilot
                    </Button>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Root Cause & Resolution</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  {incident.fix_explanation ? (
                    <p className="rounded-lg bg-emerald-50 p-4 text-sm text-emerald-800">{incident.fix_explanation}</p>
                  ) : (
                    <p className="text-sm text-slate-500">
                      No AI-generated root cause summary yet. Use <span className="font-semibold text-slate-700">Analyze with Copilot</span> to generate RCA, impact, and next-step recommendations.
                    </p>
                  )}
                </CardContent>
              </Card>
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}

function SummaryItem({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
      <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">{label}</div>
      <div className="mt-1 break-words font-semibold text-slate-800">{value}</div>
    </div>
  );
}

function NoteCard({ note, tone }: { note: IncidentNote; tone: "comment" | "work" }) {
  return (
    <div className={cn(
      "rounded-lg border p-3",
      tone === "work" ? "border-blue-200 bg-blue-50/50" : "border-slate-200 bg-slate-50",
    )}>
      <div className="flex items-center justify-between gap-3">
        <div className="text-xs font-black uppercase tracking-widest text-slate-500">{note.author}</div>
        <div className="text-[11px] text-slate-400">{format(new Date(note.timestamp), "PPpp")}</div>
      </div>
      <div className="mt-2 text-sm text-slate-700">{note.message}</div>
    </div>
  );
}
