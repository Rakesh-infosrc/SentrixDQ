import * as React from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  Boxes,
  Briefcase,
  Check,
  CheckCircle2,
  ChevronsUpDown,
  Clock,
  Eye,
  Info,
  Layers,
  MessageSquare,
  RefreshCw,
  Save,
  ShieldAlert,
  Sparkles,
  Ticket,
  User,
  UserPlus,
  Users,
  X,
} from "lucide-react";

import { apiGet, apiPatchJson, apiPostJson } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";
import { useAICopilot } from "@/contexts/AICopilotContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Textarea } from "@/components/ui/textarea";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";

interface IncidentManagerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  asset: any;
  incident?: any;
}

interface UserOption {
  user_id: string;
  username: string;
  name?: string;
  email?: string;
  team_ids?: string[];
}

interface AppOption {
  app_id: string;
  name: string;
  description?: string;
  team_owner_id?: string;
}

interface IncidentParticipant {
  user_id?: string | null;
  username: string;
  name?: string | null;
  email?: string | null;
}

interface IncidentNote {
  note_id: string;
  author: string;
  message: string;
  timestamp: string;
}

interface TimelineEvent {
  type?: string;
  event_type?: string;
  user: string;
  timestamp: string;
  detail?: string | null;
}

interface IncidentPreview {
  app_id?: string | null;
  app_name?: string | null;
  team_id?: string | null;
  team_name?: string | null;
  ownership_status: string;
  ownership_message: string;
  team_auto_assigned: boolean;
  allow_manual_team_selection: boolean;
  severity: "P1" | "P2" | "P3" | "P4";
  impact: "BUSINESS" | "OPERATIONAL" | "DASHBOARD";
  priority: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  urgency: "HIGH" | "MEDIUM" | "LOW";
  response_sla_minutes: number;
  resolution_sla_minutes: number;
  sla_response_deadline: string;
  sla_resolution_deadline: string;
  escalation_policy: string;
  escalation_queue: string;
  current_sla_health: "HEALTHY" | "APPROACHING" | "BREACHED";
  sla_status: "HEALTHY" | "APPROACHING" | "BREACHED";
  risk_score: number;
  dq_score?: number | null;
  fail_count_24h: number;
  affected_dashboards: string[];
  affected_assets: string[];
  duplicate_incident?: any | null;
  available_teams: Array<{
    team_id: string;
    team_name: string;
    member_count: number;
    open_incidents: number;
    sla_health: "HEALTHY" | "APPROACHING" | "BREACHED";
  }>;
  available_assignees: Array<{
    user_id: string;
    username: string;
    name?: string | null;
    email?: string | null;
  }>;
  detected_at: string;
  severity_auto_detected: boolean;
  severity_override_allowed: boolean;
  title_suggestion: string;
  description_template: string;
}

interface ApplicationMembersResponse {
  app_id: string;
  owners: UserOption[];
  members: UserOption[];
}

const STATUS_OPTIONS = [
  "NEW",
  "ACKNOWLEDGED",
  "INVESTIGATING",
  "MITIGATED",
  "WAITING",
  "RESOLVED",
  "CLOSED",
  "REOPENED",
];

const SEVERITY_OPTIONS = ["AUTO", "P1", "P2", "P3", "P4"];
const PRIORITY_OPTIONS = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
const URGENCY_OPTIONS = ["HIGH", "MEDIUM", "LOW"];
const IMPACT_OPTIONS = ["BUSINESS", "OPERATIONAL", "DASHBOARD"];

function severityTone(severity?: string) {
  switch (severity) {
    case "P1":
      return "bg-red-50 text-red-700 border-red-200";
    case "P2":
      return "bg-orange-50 text-orange-700 border-orange-200";
    case "P3":
      return "bg-amber-50 text-amber-700 border-amber-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
}

function statusTone(status?: string) {
  switch (status) {
    case "RESOLVED":
    case "CLOSED":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "MITIGATED":
      return "bg-indigo-50 text-indigo-700 border-indigo-200";
    case "WAITING":
      return "bg-blue-50 text-blue-700 border-blue-200";
    case "INVESTIGATING":
    case "ACKNOWLEDGED":
      return "bg-amber-50 text-amber-700 border-amber-200";
    case "REOPENED":
      return "bg-rose-50 text-rose-700 border-rose-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
}

function impactTone(impact?: string) {
  switch (impact) {
    case "BUSINESS":
      return "bg-red-50 text-red-700 border-red-200";
    case "OPERATIONAL":
      return "bg-blue-50 text-blue-700 border-blue-200";
    default:
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
  }
}

function slaTone(status?: string) {
  switch (status) {
    case "BREACHED":
      return "bg-red-50 text-red-700 border-red-200";
    case "APPROACHING":
      return "bg-amber-50 text-amber-700 border-amber-200";
    default:
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
  }
}

function riskTone(score: number) {
  if (score >= 70) return "bg-red-50 text-red-700 border-red-200";
  if (score >= 40) return "bg-amber-50 text-amber-700 border-amber-200";
  return "bg-emerald-50 text-emerald-700 border-emerald-200";
}

function durationCopy(minutes?: number) {
  if (minutes == null) return "n/a";
  if (minutes < 60) return `${minutes} mins`;
  const hours = Math.floor(minutes / 60);
  const rem = minutes % 60;
  return rem ? `${hours}h ${rem}m` : `${hours}h`;
}

function displayUser(user?: UserOption | IncidentParticipant | null) {
  if (!user) return "Unassigned";
  return user.name || user.username;
}

function makeWatcher(user: UserOption): IncidentParticipant {
  return {
    user_id: user.user_id,
    username: user.username,
    name: user.name || user.username,
    email: user.email,
  };
}

export function IncidentManager({ open, onOpenChange, asset, incident }: IncidentManagerProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const { setIsOpen: setCopilotOpen, sendMessage: sendCopilotMessage } = useAICopilot();

  const [submitting, setSubmitting] = React.useState(false);
  const [title, setTitle] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [customerComment, setCustomerComment] = React.useState("");
  const [workNote, setWorkNote] = React.useState("");
  const [selectedAppId, setSelectedAppId] = React.useState("");
  const [selectedUserId, setSelectedUserId] = React.useState("");
  const [watchers, setWatchers] = React.useState<IncidentParticipant[]>([]);
  const [status, setStatus] = React.useState("NEW");
  const [severityOverride, setSeverityOverride] = React.useState("AUTO");
  const [priority, setPriority] = React.useState("MEDIUM");
  const [urgency, setUrgency] = React.useState("MEDIUM");
  const [impact, setImpact] = React.useState("OPERATIONAL");
  const [appSelectionDirty, setAppSelectionDirty] = React.useState(false);
  const [priorityDirty, setPriorityDirty] = React.useState(false);
  const [urgencyDirty, setUrgencyDirty] = React.useState(false);
  const [impactDirty, setImpactDirty] = React.useState(false);
  const [titleDirty, setTitleDirty] = React.useState(false);
  const [descriptionDirty, setDescriptionDirty] = React.useState(false);

  const isCreateMode = !incident;

  const { data: users = [] } = useQuery<UserOption[]>({
    queryKey: ["incident-routing-users", open],
    queryFn: () => apiGet<UserOption[]>("/admin/users"),
    enabled: open && isAdmin && !isCreateMode,
  });

  const { data: apps = [] } = useQuery<AppOption[]>({
    queryKey: ["incident-routing-apps", open],
    queryFn: () => apiGet<AppOption[]>("/applications"),
    enabled: open,
  });

  const { data: preview, isFetching: previewLoading } = useQuery<IncidentPreview>({
    queryKey: [
      "incident-preview",
      open,
      asset?.connection_id,
      asset?.datasource,
      asset?.table_name,
      selectedAppId,
      severityOverride,
    ],
    queryFn: () =>
      apiPostJson<IncidentPreview>("/incidents/v2/preview", {
        connection_id: asset.connection_id,
        datasource: asset.datasource,
        table_name: asset.table_name,
        app_id: selectedAppId || null,
        execution_id: asset.latest_execution_id || asset.execution_id,
        rule_id: asset.rule_id || asset.latest_failed_rule || null,
        failure_source: asset.failure_source || asset.last_failure_type || null,
        dq_score: asset.dq_score ?? asset.latest_dq_score ?? null,
        risk_score: asset.risk_score ?? null,
        fail_count_24h: asset.fail_count_24h ?? 0,
        team_id: null,
        severity_override: severityOverride === "AUTO" ? null : severityOverride,
      }),
    enabled: open && !!asset && !incident,
  });

  const resolvedAppId = selectedAppId || preview?.app_id || incident?.app_id || "";

  const { data: assignableUsersFallback = [] } = useQuery<UserOption[]>({
    queryKey: ["incident-assignable-users", asset?.connection_id, resolvedAppId],
    queryFn: () => {
      const params = new URLSearchParams({ connection_id: asset.connection_id });
      if (resolvedAppId) params.set("app_id", resolvedAppId);
      return apiGet<UserOption[]>(`/incidents/v2/assignable-users?${params.toString()}`);
    },
    enabled: Boolean(open && isCreateMode && asset?.connection_id),
  });

  const duplicateIncident = preview?.duplicate_incident;
  const selectedApp = React.useMemo(
    () => apps.find((app) => app.app_id === selectedAppId) || null,
    [apps, selectedAppId],
  );

  const { data: appMembers } = useQuery<ApplicationMembersResponse>({
    queryKey: ["application-members", resolvedAppId],
    enabled: Boolean(open && resolvedAppId),
    queryFn: () => apiGet<ApplicationMembersResponse>(`/applications/${resolvedAppId}/members`),
    retry: 1,
  });
  const applicationDisplayName = React.useMemo(() => {
    if (selectedAppId) return selectedApp?.name || preview?.app_name || incident?.app_name || "Unmapped Asset";
    if (appSelectionDirty) return "Unmapped Asset";
    return preview?.app_name || incident?.app_name || "Unmapped Asset";
  }, [appSelectionDirty, incident?.app_name, preview?.app_name, selectedApp?.name, selectedAppId]);
  const applicationPayloadName = selectedAppId
    ? selectedApp?.name || preview?.app_name || incident?.app_name || null
    : null;
  const previewAssignees = React.useMemo(
    () => preview?.available_assignees || [],
    [preview?.available_assignees],
  );
  const teamUsers = React.useMemo(() => {
    if (previewAssignees.length > 0) {
      return previewAssignees.map((a) => ({
        user_id: a.user_id,
        username: a.username,
        name: a.name ?? undefined,
        email: a.email ?? undefined,
      }));
    }
    return [];
  }, [previewAssignees]);

  const appOwnerIds = React.useMemo(() => new Set((appMembers?.owners || []).map((u) => u.user_id)), [appMembers?.owners]);

  const assignableUsers = React.useMemo(() => {
    if (isCreateMode) {
      if (appMembers?.members?.length) return appMembers.members;
      if (previewAssignees.length) {
        return previewAssignees.map((a) => ({
          user_id: a.user_id,
          username: a.username,
          name: a.name ?? undefined,
          email: a.email ?? undefined,
        }));
      }
      if (assignableUsersFallback.length) return assignableUsersFallback;
      return [];
    }
    if (appMembers?.members?.length) return appMembers.members;
    return teamUsers;
  }, [isCreateMode, appMembers?.members, previewAssignees, assignableUsersFallback, teamUsers]);

  const selectedUser = React.useMemo(
    () => assignableUsers.find((user) => user.user_id === selectedUserId) || null,
    [assignableUsers, selectedUserId],
  );

  const availableWatcherUsers = React.useMemo(() => {
    const pool = users.length > 0 ? users : teamUsers;
    return pool.filter((user) => !watchers.some((watcher) => watcher.user_id === user.user_id));
  }, [users, teamUsers, watchers]);

  React.useEffect(() => {
    if (!open) return;
    if (incident) {
      setTitle(incident.title || "");
      setDescription(incident.description || "");
      setCustomerComment("");
      setWorkNote("");
      setSelectedAppId(incident.app_id || "");
      setSelectedUserId(incident.assigned_user_id || "");
      setWatchers(incident.watchers || []);
      setStatus(incident.status || "NEW");
      setSeverityOverride("AUTO");
      setPriority(incident.priority || "MEDIUM");
      setUrgency(incident.urgency || "MEDIUM");
      setImpact(incident.impact || "OPERATIONAL");
      setAppSelectionDirty(false);
      setPriorityDirty(false);
      setUrgencyDirty(false);
      setImpactDirty(false);
      setTitleDirty(false);
      setDescriptionDirty(false);
      return;
    }
    setTitle("");
    setDescription("");
    setCustomerComment("");
    setWorkNote("");
    setSelectedAppId("");
    setSelectedUserId("");
    setWatchers([]);
    setStatus("NEW");
    setSeverityOverride("AUTO");
    setPriority("MEDIUM");
    setUrgency("MEDIUM");
    setImpact("OPERATIONAL");
    setAppSelectionDirty(false);
    setPriorityDirty(false);
    setUrgencyDirty(false);
    setImpactDirty(false);
    setTitleDirty(false);
    setDescriptionDirty(false);
  }, [open, incident]);

  React.useEffect(() => {
    if (!incident || selectedUserId) return;
    const pool = users.length > 0 ? users : teamUsers;
    if (!pool.length) return;
    const matched = pool.find(
      (user) => user.user_id === incident.assigned_user_id || user.username === incident.assigned_user,
    );
    if (matched) {
      setSelectedUserId(matched.user_id);
    }
  }, [incident, selectedUserId, users, teamUsers]);

  React.useEffect(() => {
    if (!preview || incident) return;
    if (!appSelectionDirty && !selectedAppId && preview.app_id) {
      setSelectedAppId(preview.app_id);
    }
    if (!titleDirty) {
      setTitle(preview.title_suggestion || "");
    }
    if (!descriptionDirty) {
      setDescription(preview.description_template || "");
    }
    if (!priorityDirty) {
      setPriority(preview.priority || "MEDIUM");
    }
    if (!urgencyDirty) {
      setUrgency(preview.urgency || "MEDIUM");
    }
    if (!impactDirty) {
      setImpact(preview.impact || "OPERATIONAL");
    }
  }, [
    preview,
    incident,
    appSelectionDirty,
    selectedAppId,
    titleDirty,
    descriptionDirty,
    priorityDirty,
    urgencyDirty,
    impactDirty,
  ]);

  React.useEffect(() => {
    if (!selectedUserId) return;
    if (!assignableUsers.some((user) => user.user_id === selectedUserId)) {
      setSelectedUserId("");
    }
  }, [selectedUserId, assignableUsers]);

  const isResolved = status === "RESOLVED" || status === "CLOSED";
  const timeline = React.useMemo(() => {
    const items = incident?.activity_timeline || [];
    return [...items].sort((a: TimelineEvent, b: TimelineEvent) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
  }, [incident]);

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["governance_data"] });
    queryClient.invalidateQueries({ queryKey: ["incidents-v2"] });
    queryClient.invalidateQueries({ queryKey: ["incident-v2"] });
    queryClient.invalidateQueries({ queryKey: ["app_detail"] });
    queryClient.invalidateQueries({ queryKey: ["apps"] });
    queryClient.invalidateQueries({ queryKey: ["incident-routing-apps"] });
  };

  const handleAnalyzeWithAI = () => {
    setCopilotOpen(true);
    sendCopilotMessage(
      incident
        ? `Analyze the root cause, ownership recommendation, severity, impact, and next actions for incident ${incident.incident_id}`
        : `Analyze the root cause, suggested owner team, severity, impact, and recommended actions for ${asset?.table_name}`,
      incident?.incident_id || asset?.table_name,
      incident ? "incident" : "table",
    );
  };

  const handleAction = async (allowDuplicate = false) => {
    setSubmitting(true);
    try {
      if (incident) {
        const updatePayload: Record<string, unknown> = {
          title,
          description,
          app_id: selectedAppId || null,
          app_name: applicationPayloadName,
          team_id: incident.team_id || null,
          team_name: incident.team_name || null,
          assigned_user_id: selectedUser?.user_id || null,
          assigned_user: selectedUser?.username || incident.assigned_user || null,
          assigned_user_name: selectedUser?.name || selectedUser?.username || incident.assigned_user_name || incident.assigned_user || null,
          watchers,
          priority,
          urgency,
          impact,
          severity: preview?.severity || incident.severity,
          status,
        };
        await apiPatchJson(`/incidents/v2/${incident.incident_id}`, updatePayload);
        if (customerComment.trim()) {
          await apiPostJson(`/incidents/v2/${incident.incident_id}/comment`, { comment: customerComment.trim() });
        }
        if (workNote.trim()) {
          await apiPostJson(`/incidents/v2/${incident.incident_id}/work-note`, { note: workNote.trim() });
        }
        toast.success("Incident updated");
      } else {
        if (!selectedUserId) {
          toast.error("Select who to assign this incident to.");
          return;
        }
        if (previewLoading) {
          toast.error("Still building routing and SLA context. Try again in a moment.");
          return;
        }
        const resolvedSeverity = severityOverride !== "AUTO" ? severityOverride : (preview?.severity || "P3");
        const resolvedPriority = priority || preview?.priority || "MEDIUM";
        const resolvedUrgency = urgency || preview?.urgency || "MEDIUM";
        const resolvedImpact = impact || preview?.impact || "OPERATIONAL";
        await apiPostJson("/incidents/v2", {
          connection_id: asset.connection_id,
          datasource: asset.datasource,
          table_name: asset.table_name,
          execution_id: asset.latest_execution_id || asset.execution_id,
          rule_id: asset.rule_id || asset.latest_failed_rule || null,
          failure_source: asset.failure_source || asset.last_failure_type || null,
          title,
          description,
          app_id: resolvedAppId || null,
          app_name: applicationPayloadName,
          team_id: null,
          team_name: null,
          assigned_user_id: selectedUser?.user_id || null,
          assigned_user: selectedUser?.username || null,
          assigned_user_name: selectedUser?.name || selectedUser?.username || null,
          severity: resolvedSeverity,
          impact: resolvedImpact,
          priority: resolvedPriority,
          urgency: resolvedUrgency,
          affected_dashboards: preview?.affected_dashboards || [],
          watchers,
          comment: customerComment.trim() || null,
          work_note: workNote.trim() || null,
          allow_duplicate: allowDuplicate,
          source: "MANUAL",
        });
        toast.success("Incident created and routed");
      }
      invalidateAll();
      onOpenChange(false);
    } catch (error: any) {
      const detail = error?.details || error?.detail;
      const duplicate = typeof detail === "object" ? detail?.incident : null;
      if (duplicate?.incident_id) {
        toast.warning(`Active incident already exists: ${duplicate.incident_id}`);
      } else {
        toast.error(error?.message || "Failed to process incident");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleAddWatcher = (user: UserOption) => {
    setWatchers((prev) => [...prev, makeWatcher(user)]);
  };

  const handleRemoveWatcher = (userId?: string | null) => {
    setWatchers((prev) => prev.filter((watcher) => watcher.user_id !== userId));
  };

  if (!asset && !incident) return null;

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex flex-col gap-0 border-l border-border/40 bg-white p-0 dark:bg-slate-950 sm:max-w-[980px]">
        <SheetHeader className="border-b border-border/40 bg-slate-50 p-6 dark:bg-slate-900">
          <div className="mb-2 flex items-center gap-3">
            <div className="rounded-xl bg-slate-900 p-2.5 text-white dark:bg-white dark:text-slate-900">
              <Ticket className="h-4 w-4" />
            </div>
            <div>
              <SheetTitle className="text-[13px] font-black uppercase tracking-[0.18em] text-slate-800 dark:text-slate-100">
                {incident ? "Incident Operations Workspace" : "Enterprise Incident Routing"}
              </SheetTitle>
              <SheetDescription className="mt-1 text-[11px] font-medium leading-relaxed text-slate-600 dark:text-slate-400">
                {incident
                  ? `Manage ownership, collaboration, SLA pressure, and lifecycle for ${incident.incident_id}.`
                  : "Raise an incident for this asset: assign an owner, set priority, and add context."}
              </SheetDescription>
            </div>
          </div>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto">
          <div className="space-y-6 p-6">
            {!isCreateMode && (
            <div className="flex flex-col gap-3 rounded-3xl border border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(15,23,42,0.05),_transparent_55%),linear-gradient(135deg,_rgba(248,250,252,1),_rgba(241,245,249,0.9))] p-5 dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="rounded-xl bg-indigo-600 p-2 text-white shadow-lg shadow-indigo-500/20">
                    <Bot className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="text-[11px] font-black uppercase tracking-widest text-indigo-900 dark:text-indigo-300">AI Observability Assistant</p>
                    <p className="text-[10px] font-medium text-slate-500 dark:text-slate-400">Root cause summary, suggested owner team, severity, impact, and remediation guidance.</p>
                  </div>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleAnalyzeWithAI}
                  className="h-9 gap-2 rounded-xl border-indigo-200 bg-white text-[10px] font-black uppercase tracking-widest text-indigo-700 dark:border-indigo-900/40 dark:bg-slate-950 dark:text-indigo-300"
                >
                  <Sparkles className="h-3 w-3" /> Analyze
                </Button>
              </div>
            </div>
            )}

            {previewLoading && !incident && (
              <div className="flex items-center gap-2 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                <RefreshCw className="h-4 w-4 animate-spin" />
                Building assignment, SLA, and routing context...
              </div>
            )}

            {duplicateIncident && !incident && (
              <Section title="Duplicate Detection" icon={AlertTriangle}>
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
                  <div className="flex items-start gap-3">
                    <AlertTriangle className="mt-0.5 h-4 w-4 text-amber-700" />
                    <div className="space-y-2">
                      <div className="text-sm font-black text-amber-900">Existing active incident detected</div>
                      <div className="text-xs text-amber-800">
                        {duplicateIncident.incident_id} already covers this table and failure context. You can jump there, add a work note, or continue anyway if this needs a separate operational thread.
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Badge variant="outline" className="border-amber-300 bg-white text-amber-800">{duplicateIncident.status}</Badge>
                        <Badge variant="outline" className="border-amber-300 bg-white text-amber-800">{duplicateIncident.severity}</Badge>
                        {duplicateIncident.assigned_user_name || duplicateIncident.assigned_user ? (
                          <Badge variant="outline" className="border-amber-300 bg-white text-amber-800">
                            {duplicateIncident.assigned_user_name || duplicateIncident.assigned_user}
                          </Badge>
                        ) : null}
                      </div>
                    </div>
                  </div>
                  <div className="mt-4 grid gap-3 md:grid-cols-2">
                    <Textarea
                      value={workNote}
                      onChange={(e) => setWorkNote(e.target.value)}
                      placeholder="Add a work note to the existing incident..."
                      className="min-h-[92px] rounded-2xl border-amber-200 bg-white text-xs"
                    />
                    <div className="flex flex-col gap-2">
                      <Button
                        variant="outline"
                        className="justify-between rounded-xl border-amber-300 bg-white text-[10px] font-black uppercase tracking-widest text-amber-900"
                        onClick={() => {
                          onOpenChange(false);
                          navigate(`/incidents/${duplicateIncident.incident_id}`);
                        }}
                      >
                        View Existing <Eye className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="outline"
                        className="justify-between rounded-xl border-amber-300 bg-white text-[10px] font-black uppercase tracking-widest text-amber-900"
                        onClick={async () => {
                          if (!workNote.trim()) {
                            toast.error("Add a work note first.");
                            return;
                          }
                          setSubmitting(true);
                          try {
                            await apiPostJson(`/incidents/v2/${duplicateIncident.incident_id}/work-note`, { note: workNote.trim() });
                            toast.success(`Work note added to ${duplicateIncident.incident_id}`);
                            invalidateAll();
                            onOpenChange(false);
                          } catch (error: any) {
                            toast.error(error?.message || "Failed to add work note");
                          } finally {
                            setSubmitting(false);
                          }
                        }}
                        disabled={submitting || !workNote.trim()}
                      >
                        Add Work Note <MessageSquare className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        className="justify-between rounded-xl bg-amber-600 text-[10px] font-black uppercase tracking-widest hover:bg-amber-700"
                        onClick={() => handleAction(true)}
                        disabled={submitting}
                      >
                        Continue Anyway <ArrowRight className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                </div>
              </Section>
            )}

            {isCreateMode ? (
              <Section title="Asset & Assignment" icon={Layers}>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <InfoTile label="Asset" value={asset?.table_name || incident?.table_name || "n/a"} />
                  <InfoTile
                    label="Application"
                    value={resolvedAppId ? applicationDisplayName : "Not in any application"}
                  />
                </div>
                <SearchableSelect
                  label="Assign to"
                  icon={User}
                  placeholder="Select assignee"
                  valueLabel={selectedUser ? displayUser(selectedUser) : "Select assignee"}
                  items={assignableUsers}
                  onSelect={(user) => setSelectedUserId(user.user_id)}
                  renderItem={(user) => (
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <div className="font-semibold">{displayUser(user)}</div>
                        {appOwnerIds.has(user.user_id) && (
                          <Badge variant="outline" className="text-[10px]">Owner</Badge>
                        )}
                      </div>
                      <div className="truncate text-xs text-slate-500">{user.email || user.username}</div>
                    </div>
                  )}
                  isSelected={(user) => user.user_id === selectedUserId}
                  emptyLabel={
                    resolvedAppId
                      ? "No application members configured."
                      : "No assignable users found for this connection."
                  }
                />
                <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                  {preview?.ownership_message ||
                    (resolvedAppId
                      ? "Only members with access to this application are shown."
                      : "All eligible users for this connection are shown.")}
                </div>
              </Section>
            ) : (
              <>
            <Section title="Business Context" icon={Layers}>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <InfoTile label="Asset" value={(asset?.table_name || incident?.table_name || "n/a").split(".").pop() || "n/a"} />
                <InfoTile label="Application" value={applicationDisplayName} />
                <InfoTile label="Ownership Mode" value={preview?.ownership_status?.replaceAll("_", " ") || "Manual team routing"} />
              </div>

              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-slate-500">
                    <Boxes className="h-3 w-3" /> Application
                  </label>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 rounded-lg px-2 text-[10px] font-black uppercase tracking-widest text-slate-500"
                    onClick={() => {
                      setAppSelectionDirty(true);
                      setSelectedAppId("");
                    }}
                  >
                    Clear Selection
                  </Button>
                </div>
                <SearchableSelect
                  label="Application"
                  icon={Boxes}
                  placeholder="Assign Application"
                  valueLabel={applicationDisplayName}
                  hideLabel
                  items={apps}
                  onSelect={(app) => {
                    setAppSelectionDirty(true);
                    setSelectedAppId(app.app_id);
                  }}
                  renderItem={(app) => (
                    <div className="min-w-0">
                      <div className="font-semibold">{app.name}</div>
                      <div className="truncate text-xs text-slate-500">{app.description || "Business application context"}</div>
                    </div>
                  )}
                  isSelected={(app) => app.app_id === selectedAppId}
                  emptyLabel="No scoped applications available."
                />
                <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                  {preview?.ownership_message || "Application is optional business context. Assign a user to own resolution."}
                </div>
              </div>
            </Section>

            <Section title="Assignment" icon={Users}>
              <div className="grid grid-cols-1 gap-4">
                <SearchableSelect
                  label="Assigned User"
                  icon={User}
                  placeholder={selectedAppId ? "Suggested application members" : "Optional assignee"}
                  valueLabel={selectedUser ? displayUser(selectedUser) : (incident?.assigned_user_name || incident?.assigned_user || "Optional assignee")}
                  items={assignableUsers}
                  onSelect={(user) => setSelectedUserId(user.user_id)}
                  renderItem={(user) => (
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <div className="font-semibold">{displayUser(user)}</div>
                        {appOwnerIds.has(user.user_id) && (
                          <Badge variant="outline" className="text-[10px]">Owner</Badge>
                        )}
                      </div>
                      <div className="truncate text-xs text-slate-500">{user.email || user.username}</div>
                    </div>
                  )}
                  isSelected={(user) => user.user_id === selectedUserId}
                  disabled={false}
                  emptyLabel={selectedAppId ? "No application members configured." : "No suggested assignees available."}
                />
              </div>

              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-slate-500">
                    <UserPlus className="h-3 w-3" /> Watchers
                  </label>
                  <SearchableSelect
                    label="Watchers"
                    icon={UserPlus}
                    placeholder="Add watcher"
                    valueLabel="Add watcher"
                    items={availableWatcherUsers}
                    onSelect={handleAddWatcher}
                    renderItem={(user) => (
                      <div className="min-w-0">
                        <div className="font-semibold">{displayUser(user)}</div>
                        <div className="truncate text-xs text-slate-500">{user.email || user.username}</div>
                      </div>
                    )}
                    isSelected={() => false}
                    compact
                    emptyLabel="All available watchers already added."
                  />
                </div>
                <div className="flex min-h-[44px] flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
                  {watchers.length > 0 ? watchers.map((watcher) => (
                    <Badge key={`${watcher.user_id || watcher.username}`} variant="outline" className="gap-2 px-2 py-1 text-[10px] font-bold uppercase tracking-wider">
                      {displayUser(watcher)}
                      <button onClick={() => handleRemoveWatcher(watcher.user_id)} className="text-slate-400 hover:text-slate-700">
                        x
                      </button>
                    </Badge>
                  )) : (
                    <span className="text-xs text-slate-500">No watchers subscribed yet.</span>
                  )}
                </div>
              </div>
            </Section>

              </>
            )}

            <Section title="Priority & Severity" icon={ShieldAlert}>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                <Select value={severityOverride} onValueChange={setSeverityOverride}>
                  <SelectTrigger className="h-10 rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950">
                    <SelectValue placeholder="Severity" />
                  </SelectTrigger>
                  <SelectContent className="dark:bg-slate-950">
                    {SEVERITY_OPTIONS.map((option) => (
                      <SelectItem key={option} value={option}>
                        {option === "AUTO" ? "Severity: Auto" : `Severity: ${option}`}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <Select value={priority} onValueChange={(value) => {
                  setPriorityDirty(true);
                  setPriority(value);
                }}>
                  <SelectTrigger className="h-10 rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950">
                    <SelectValue placeholder="Priority" />
                  </SelectTrigger>
                  <SelectContent className="dark:bg-slate-950">
                    {PRIORITY_OPTIONS.map((option) => (
                      <SelectItem key={option} value={option}>Priority: {option}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <Select value={urgency} onValueChange={(value) => {
                  setUrgencyDirty(true);
                  setUrgency(value);
                }}>
                  <SelectTrigger className="h-10 rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950">
                    <SelectValue placeholder="Urgency" />
                  </SelectTrigger>
                  <SelectContent className="dark:bg-slate-950">
                    {URGENCY_OPTIONS.map((option) => (
                      <SelectItem key={option} value={option}>Urgency: {option}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <Select value={impact} onValueChange={(value) => {
                  setImpactDirty(true);
                  setImpact(value);
                }}>
                  <SelectTrigger className="h-10 rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950">
                    <SelectValue placeholder="Impact" />
                  </SelectTrigger>
                  <SelectContent className="dark:bg-slate-950">
                    {IMPACT_OPTIONS.map((option) => (
                      <SelectItem key={option} value={option}>Impact: {option}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              {!isCreateMode && (
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <BadgeTile label="Severity" value={preview?.severity || incident?.severity || "P3"} className={severityTone(preview?.severity || incident?.severity)} />
                <BadgeTile label="Priority" value={priority} className="bg-slate-100 text-slate-700 border-slate-200" />
                <BadgeTile label="Urgency" value={urgency} className="bg-blue-50 text-blue-700 border-blue-200" />
                <BadgeTile label="Impact" value={impact} className={impactTone(impact)} />
              </div>
              )}
            </Section>

            {(preview || incident) && (
              <>
                <Section title="SLA Preview" icon={Clock}>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                    <InfoTile label="Response SLA" value={durationCopy(preview?.response_sla_minutes)} />
                    <InfoTile label="Resolution SLA" value={durationCopy(preview?.resolution_sla_minutes)} />
                    <InfoTile label="Escalation Policy" value={preview?.escalation_policy || incident?.escalation_policy || "Standard Team Escalation"} />
                    <BadgeTile label="Current SLA Health" value={preview?.current_sla_health || incident?.current_sla_health || incident?.sla_status || "HEALTHY"} className={slaTone(preview?.current_sla_health || incident?.current_sla_health || incident?.sla_status)} />
                  </div>
                </Section>

                {!isCreateMode && (
                <>
                <Section title="Routing Preview" icon={Briefcase}>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <InfoTile label="Application" value={applicationDisplayName} />
                    <InfoTile label="Assigned User" value={selectedUser ? displayUser(selectedUser) : (incident?.assigned_user_name || incident?.assigned_user || "Unassigned")} />
                    <InfoTile label="Escalation Queue" value={preview?.escalation_queue || incident?.escalation_queue || "Data Reliability Queue"} />
                  </div>
                </Section>
                <Section title="Observability Context" icon={Activity}>
                  <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                    <InfoTile label="DQ Score" value={preview?.dq_score != null ? `${Math.round(preview.dq_score)}` : asset?.dq_score != null ? `${Math.round(asset.dq_score)}` : "n/a"} />
                    <BadgeTile label="Risk" value={`${Math.round(preview?.risk_score ?? asset?.risk_score ?? 0)}`} className={riskTone(preview?.risk_score ?? asset?.risk_score ?? 0)} />
                    <InfoTile label="24h Failures" value={`${preview?.fail_count_24h ?? asset?.fail_count_24h ?? 0}`} />
                    <BadgeTile label="Lifecycle" value={incident?.status || "NEW"} className={statusTone(incident?.status || "NEW")} />
                  </div>
                </Section>
                </>
                )}
              </>
            )}

            <Section title="Incident Description" icon={Info}>
              <div className="space-y-2">
                <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Short Description</label>
                <Input
                  value={title}
                  onChange={(e) => {
                    setTitleDirty(true);
                    setTitle(e.target.value);
                  }}
                  placeholder="Operational incident title"
                  className="h-10 rounded-xl border-border/60 bg-white text-xs font-bold dark:bg-slate-950"
                />
              </div>
              <div className="space-y-2">
                <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Description</label>
                <Textarea
                  value={description}
                  onChange={(e) => {
                    setDescriptionDirty(true);
                    setDescription(e.target.value);
                  }}
                  placeholder="Describe the failure, business impact, and what changed."
                  className="min-h-[120px] rounded-2xl border-border/60 bg-white text-xs dark:bg-slate-950"
                />
              </div>
            </Section>

            <Section title="Collaboration" icon={MessageSquare}>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Customer Comments</label>
                  <Textarea
                    value={customerComment}
                    onChange={(e) => setCustomerComment(e.target.value)}
                    placeholder="Business-facing update or customer-visible communication..."
                    className="min-h-[108px] rounded-2xl border-border/60 bg-white text-xs dark:bg-slate-950"
                  />
                </div>
                <div className="space-y-2">
                  <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Internal Work Notes</label>
                  <Textarea
                    value={workNote}
                    onChange={(e) => setWorkNote(e.target.value)}
                    placeholder="Operator note, investigation detail, mitigation, or escalation context..."
                    className="min-h-[108px] rounded-2xl border-border/60 bg-white text-xs dark:bg-slate-950"
                  />
                </div>
              </div>
            </Section>

            {incident && (
              <>
                <Section title="Lifecycle Management" icon={CheckCircle2}>
                  <Select value={status} onValueChange={setStatus}>
                    <SelectTrigger className="h-10 rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950">
                      <SelectValue placeholder="State" />
                    </SelectTrigger>
                    <SelectContent className="dark:bg-slate-950">
                      {STATUS_OPTIONS.map((option) => (
                        <SelectItem key={option} value={option}>{option}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Section>

                <Section title="Incident Timeline" icon={Activity}>
                  <ScrollArea className="h-[220px] rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
                    <div className="space-y-4">
                      {timeline.length > 0 ? timeline.map((event, idx) => (
                        <div key={`${event.timestamp}-${idx}`} className="grid grid-cols-[90px_18px_1fr] gap-3 text-sm">
                          <div className="text-[11px] font-bold text-slate-500">
                            {new Date(event.timestamp).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                          </div>
                          <div className="relative flex justify-center">
                            <div className="h-3 w-3 rounded-full bg-indigo-600" />
                            {idx < timeline.length - 1 && <div className="absolute top-3 h-8 w-px bg-slate-200 dark:bg-slate-800" />}
                          </div>
                          <div>
                            <div className="text-xs font-black uppercase tracking-widest text-slate-500">{event.type || event.event_type}</div>
                            <div className="mt-1 text-sm font-semibold text-slate-800 dark:text-slate-100">{event.detail}</div>
                            <div className="mt-1 text-xs text-slate-400">{event.user}</div>
                          </div>
                        </div>
                      )) : (
                        <div className="text-sm text-slate-500">No timeline activity yet.</div>
                      )}
                    </div>
                  </ScrollArea>
                </Section>

                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <Section title="Comments" icon={MessageSquare}>
                    <ScrollArea className="h-[180px] rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
                      <div className="space-y-3">
                        {(incident.comments || []).length > 0 ? (incident.comments as IncidentNote[]).map((note) => (
                          <NoteCard key={note.note_id} note={note} tone="comment" />
                        )) : (
                          <div className="text-sm text-slate-500">No customer comments yet.</div>
                        )}
                      </div>
                    </ScrollArea>
                  </Section>

                  <Section title="Work Notes" icon={ShieldAlert}>
                    <ScrollArea className="h-[180px] rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
                      <div className="space-y-3">
                        {(incident.work_notes || []).length > 0 ? (incident.work_notes as IncidentNote[]).map((note) => (
                          <NoteCard key={note.note_id} note={note} tone="work" />
                        )) : (
                          <div className="text-sm text-slate-500">No internal work notes yet.</div>
                        )}
                      </div>
                    </ScrollArea>
                  </Section>
                </div>
              </>
            )}
          </div>
        </div>

        <SheetFooter className="gap-3 border-t border-border/40 bg-slate-50 p-6 dark:bg-slate-900 sm:justify-start">
          <Button
            className="h-11 flex-1 gap-2 rounded-xl bg-slate-900 text-[11px] font-black uppercase tracking-widest text-white hover:bg-slate-800 dark:bg-white dark:text-slate-900"
            onClick={() => handleAction(false)}
            disabled={
              submitting ||
              previewLoading ||
              !title.trim() ||
              !description.trim() ||
              (isCreateMode && !selectedUserId) ||
              (incident && isResolved && !workNote.trim() && status !== incident.status)
            }
          >
            {submitting ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            {incident ? "Update Incident" : duplicateIncident ? "Create Separate Incident" : "Create Incident"}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="h-11 w-11 rounded-xl text-muted-foreground hover:bg-slate-100 dark:hover:bg-slate-800"
            onClick={() => onOpenChange(false)}
          >
            <X className="h-5 w-5" />
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

function Section({
  title,
  icon: Icon,
  children,
}: {
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">
        <Icon className="h-3.5 w-3.5" />
        {title}
      </div>
      <div className="space-y-3 rounded-3xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/40">
        {children}
      </div>
    </div>
  );
}

function InfoTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
      <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-800 dark:text-slate-100">{value}</div>
    </div>
  );
}

function BadgeTile({ label, value, className }: { label: string; value: string; className?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
      <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">{label}</div>
      <div className="mt-2">
        <Badge variant="outline" className={cn("border-slate-200 text-xs font-black uppercase tracking-widest", className)}>
          {value}
        </Badge>
      </div>
    </div>
  );
}

function NoteCard({ note, tone }: { note: IncidentNote; tone: "comment" | "work" }) {
  return (
    <div className={cn(
      "rounded-xl border p-3",
      tone === "work" ? "border-blue-200 bg-blue-50/50" : "border-slate-200 bg-slate-50/80",
    )}>
      <div className="flex items-center justify-between gap-3">
        <div className="text-xs font-black uppercase tracking-widest text-slate-500">{note.author}</div>
        <div className="text-[11px] text-slate-400">{new Date(note.timestamp).toLocaleString()}</div>
      </div>
      <div className="mt-2 text-sm text-slate-700">{note.message}</div>
    </div>
  );
}

function SearchableSelect<T>({
  label,
  icon: Icon,
  placeholder,
  valueLabel,
  items,
  onSelect,
  renderItem,
  isSelected,
  disabled,
  emptyLabel = "No options found.",
  compact = false,
  hideLabel = false,
}: {
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  placeholder: string;
  valueLabel: string;
  items: T[];
  onSelect: (item: T) => void;
  renderItem: (item: T) => React.ReactNode;
  isSelected: (item: T) => boolean;
  disabled?: boolean;
  emptyLabel?: string;
  compact?: boolean;
  hideLabel?: boolean;
}) {
  const [open, setOpen] = React.useState(false);

  return (
    <div className={compact ? "" : "space-y-2"}>
      {!compact && !hideLabel && (
        <label className="flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-slate-500">
          <Icon className="h-3 w-3" /> {label}
        </label>
      )}
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            className={cn(
              "justify-between rounded-xl border-border/60 bg-white text-xs font-semibold dark:bg-slate-950",
              compact ? "h-8 px-3" : "h-10 w-full px-3",
            )}
          >
            <span className="truncate">{valueLabel || placeholder}</span>
            <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-[360px] p-0" align="start">
          <Command>
            <CommandInput placeholder={`Search ${label.toLowerCase()}...`} />
            <CommandList>
              <CommandEmpty>{emptyLabel}</CommandEmpty>
              <CommandGroup>
                {items.map((item, idx) => (
                  <CommandItem
                    key={idx}
                    value={`${idx}`}
                    onSelect={() => {
                      onSelect(item);
                      setOpen(false);
                    }}
                    className="gap-2"
                  >
                    <Check className={cn("h-4 w-4", isSelected(item) ? "opacity-100" : "opacity-0")} />
                    <div className="min-w-0 flex-1">{renderItem(item)}</div>
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}
