import * as React from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson, apiPutJson, apiDelete } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { 
  Users, Activity, Layout, AlertCircle, Clock, 
  TrendingUp, Shield, Database, ChevronLeft,
  Plus, MoreVertical, Trash2, Mail, ExternalLink,
  CheckCircle2, AlertTriangle, UserCheck
} from "lucide-react";
import { toast } from "sonner";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";

type MemberPreview = {
  user_id: string;
  username: string;
  name?: string | null;
  email?: string | null;
  role?: string | null;
};

export default function TeamDetail() {
  const { teamId } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAdmin, isSuperAdmin } = useAuth();
  const [activeTab, setActiveTab] = React.useState("overview");

  const { data: team, isLoading } = useQuery({
    queryKey: ["team", teamId],
    queryFn: () => apiGet<any>(`/teams/${teamId}`),
  });

  const { data: users } = useQuery({
    queryKey: ["admin", "users"],
    queryFn: () => apiGet<any[]>("/admin/users"),
    enabled: isAdmin,
  });

  const { data: apps } = useQuery({
    queryKey: ["apps", team?.connection_id],
    queryFn: () => apiGet<any[]>(`/applications?connection_id=${team?.connection_id}`),
    enabled: !!team?.connection_id
  });

  const { data: incidents } = useQuery({
    queryKey: ["incidents", teamId],
    queryFn: () => apiGet<any[]>(`/incidents/v2?team_id=${teamId}`),
    enabled: !!teamId
  });

  if (isLoading) return <div className="p-8 animate-pulse space-y-4">
    <div className="h-12 w-64 bg-slate-200 rounded-lg" />
    <div className="h-96 bg-slate-100 rounded-3xl" />
  </div>;

  const teamApps = apps?.filter(a => team.app_ids.includes(a.app_id)) || [];
  const preview = (team.members_preview || []) as MemberPreview[];
  const teamMembers =
    preview.length > 0
      ? preview.map((m) => ({
          user_id: m.user_id,
          username: m.username,
          name: m.name ?? undefined,
          email: m.email ?? undefined,
          role: m.role ?? "USER",
        }))
      : users?.filter((u) => team.member_ids.includes(u.user_id)) || [];
  const activeIncidents = incidents?.filter(inc => !["RESOLVED", "CLOSED"].includes(inc.status)) || [];
  const breachedIncidents = activeIncidents.filter(inc => inc.sla_status === "BREACHED");
  const assignedIncidents = activeIncidents.filter(inc => !!(inc.assigned_user_name || inc.assigned_user || inc.assignee));
  const p1Incidents = activeIncidents.filter(inc => inc.severity === "P1");

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-700">
      {/* Breadcrumbs & Actions */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
        <div className="space-y-1">
          <Button 
            variant="ghost" 
            className="p-0 h-auto hover:bg-transparent text-slate-500 font-bold gap-1 mb-2"
            onClick={() => navigate("/teams")}
          >
            <ChevronLeft className="w-4 h-4" /> Back to Teams
          </Button>
          <div className="flex items-center gap-4">
             <div className="h-14 w-14 bg-indigo-600 rounded-[1.25rem] flex items-center justify-center shadow-xl shadow-indigo-100">
                <Users className="h-7 w-7 text-white" />
             </div>
             <div>
                <h1 className="text-4xl font-black tracking-tighter text-slate-900 dark:text-white">
                  {team.name}
                </h1>
                <div className="flex items-center gap-2 mt-1">
                   <Badge className="bg-emerald-50 text-emerald-600 border-emerald-100 font-bold">
                     Operational Queue
                   </Badge>
                   <span className="text-sm text-slate-500 font-medium">{team.member_ids.length} members in current rotation</span>
                </div>
             </div>
          </div>
        </div>

        {isSuperAdmin ? (
          <div className="flex items-center gap-3">
            <Button variant="outline" className="font-bold rounded-xl h-11 px-6">
              Edit Team
            </Button>
            <Button className="bg-indigo-600 hover:bg-indigo-700 text-white font-bold rounded-xl h-11 px-6">Add Member</Button>
          </div>
        ) : null}
      </div>

      <Tabs defaultValue="overview" className="space-y-8" onValueChange={setActiveTab}>
        <TabsList className="bg-white dark:bg-slate-950 p-1 border border-slate-200 dark:border-slate-800 rounded-2xl h-14 w-full md:w-auto overflow-x-auto justify-start">
          <TabsTrigger value="overview" className="rounded-xl px-6 font-bold data-[state=active]:bg-slate-900 data-[state=active]:text-white">Overview</TabsTrigger>
          <TabsTrigger value="members" className="rounded-xl px-6 font-bold data-[state=active]:bg-slate-900 data-[state=active]:text-white">Members ({team.member_ids.length})</TabsTrigger>
          <TabsTrigger value="applications" className="rounded-xl px-6 font-bold data-[state=active]:bg-slate-900 data-[state=active]:text-white">Applications ({team.app_ids.length})</TabsTrigger>
          <TabsTrigger value="incidents" className="rounded-xl px-6 font-bold data-[state=active]:bg-slate-900 data-[state=active]:text-white">Incidents ({incidents?.length || 0})</TabsTrigger>
          <TabsTrigger value="activity" className="rounded-xl px-6 font-bold data-[state=active]:bg-slate-900 data-[state=active]:text-white">Activity</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-8 animate-in slide-in-from-left-4 duration-500">
           {/* KPI Cards */}
           <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-6">
              {[
                { label: "Total Incidents", val: incidents?.length || 0, icon: Activity, color: "blue" },
                { label: "Active Incidents", val: activeIncidents.length, icon: AlertCircle, color: "rose" },
                { label: "SLA Breaches", val: breachedIncidents.length, icon: AlertTriangle, color: "amber" },
                { label: "P1 Queue", val: p1Incidents.length, icon: Clock, color: "indigo" },
                { label: "Health Score", val: `${team.metrics.health_score}%`, icon: TrendingUp, color: "emerald" },
              ].map((kpi, i) => (
                <Card key={i} className="border-slate-200/60 shadow-sm rounded-3xl overflow-hidden group hover:shadow-lg transition-all">
                  <CardContent className="p-6">
                    <div className={`h-10 w-10 bg-${kpi.color}-50 rounded-xl flex items-center justify-center mb-4 group-hover:scale-110 transition-transform`}>
                       <kpi.icon className={`w-5 h-5 text-${kpi.color}-600`} />
                    </div>
                    <div className="text-[10px] font-black uppercase tracking-widest text-slate-400 mb-1">{kpi.label}</div>
                    <div className="text-2xl font-black text-slate-900 dark:text-white">{kpi.val}</div>
                  </CardContent>
                </Card>
              ))}
           </div>

           <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
              <Card className="lg:col-span-2 border-slate-200/60 rounded-[2.5rem] shadow-sm">
                 <CardHeader className="p-8">
                    <CardTitle className="text-xl font-black tracking-tight">Team Mission</CardTitle>
                    <CardDescription className="text-base font-medium">
                       {team.description || "Ownership and oversight for enterprise data assets and critical pipelines."}
                    </CardDescription>
                 </CardHeader>
                 <CardContent className="px-8 pb-8 space-y-6">
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                       <div className="p-6 bg-slate-50 dark:bg-slate-900/40 rounded-3xl border border-slate-100 dark:border-slate-800">
                          <Database className="w-5 h-5 text-indigo-500 mb-3" />
                          <div className="text-xs font-black text-slate-400 uppercase tracking-widest mb-1">Data Reach</div>
                          <div className="text-lg font-black">{team.allowed_connections.length} Connections</div>
                       </div>
                       <div className="p-6 bg-slate-50 dark:bg-slate-900/40 rounded-3xl border border-slate-100 dark:border-slate-800">
                          <Shield className="w-5 h-5 text-emerald-500 mb-3" />
                          <div className="text-xs font-black text-slate-400 uppercase tracking-widest mb-1">Governance</div>
                          <div className="text-lg font-black">{team.allowed_tables.length} Active Tables</div>
                       </div>
                       <div className="p-6 bg-slate-50 dark:bg-slate-900/40 rounded-3xl border border-slate-100 dark:border-slate-800">
                          <Layout className="w-5 h-5 text-amber-500 mb-3" />
                          <div className="text-xs font-black text-slate-400 uppercase tracking-widest mb-1">Visibility</div>
                          <div className="text-lg font-black">{team.allowed_dashboards.length} Dashboards</div>
                       </div>
                    </div>
                 </CardContent>
              </Card>

              <Card className="border-slate-200/60 rounded-[2.5rem] shadow-sm overflow-hidden">
                 <CardHeader className="p-8 bg-indigo-50/50 dark:bg-indigo-900/10">
                    <CardTitle className="text-xl font-black tracking-tight">Recent Progress</CardTitle>
                 </CardHeader>
                 <CardContent className="p-8">
                    <div className="space-y-6">
                        {[
                         { t: "Queue", msg: `${activeIncidents.length} incidents currently open for this team`, icon: Activity, c: "indigo" },
                         { t: "SLA", msg: `${breachedIncidents.length} incidents are in breach`, icon: AlertTriangle, c: "amber" },
                         { t: "Execution", msg: `${assignedIncidents.length} incidents already have a named executor`, icon: UserCheck, c: "emerald" },
                       ].map((item, i) => (
                         <div key={i} className="flex gap-4">
                            <div className={`h-8 w-8 rounded-full bg-${item.c}-50 flex items-center justify-center flex-shrink-0`}>
                               <item.icon className={`w-4 h-4 text-${item.c}-600`} />
                            </div>
                            <div>
                               <div className="text-xs font-black text-slate-400 uppercase tracking-widest">{item.t}</div>
                               <p className="text-sm font-bold text-slate-700 dark:text-slate-300">{item.msg}</p>
                            </div>
                         </div>
                       ))}
                    </div>
                 </CardContent>
              </Card>
           </div>
        </TabsContent>

        <TabsContent value="members" className="animate-in slide-in-from-left-4 duration-500">
           <Card className="border-slate-200/60 rounded-[2.5rem] shadow-sm overflow-hidden">
              <div className="overflow-x-auto">
                 <table className="w-full text-left">
                    <thead className="bg-slate-50 dark:bg-slate-900/50 border-b border-slate-100 dark:border-slate-800">
                       <tr>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Member</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Role</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Email</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500 text-right">Action</th>
                       </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                       {teamMembers.map(user => (
                         <tr key={user.user_id} className="group hover:bg-slate-50/50 transition-colors">
                            <td className="px-8 py-6">
                               <div className="flex items-center gap-3">
                                  <div className="h-10 w-10 rounded-full bg-indigo-100 flex items-center justify-center text-xs font-black text-indigo-600">
                                     {user.username.slice(0,2).toUpperCase()}
                                  </div>
                                  <div className="font-black text-slate-900 dark:text-white">{user.username}</div>
                               </div>
                            </td>
                            <td className="px-8 py-6">
                               <Badge variant="outline" className="font-bold border-slate-200 uppercase text-[10px]">
                                 {user.role ?? "—"}
                               </Badge>
                            </td>
                            <td className="px-8 py-6 font-medium text-slate-500">{user.email}</td>
                            <td className="px-8 py-6 text-right">
                               {isSuperAdmin ? (
                                 <Button variant="ghost" size="icon" className="text-slate-400 hover:text-rose-600">
                                   <Trash2 className="w-4 h-4" />
                                 </Button>
                               ) : null}
                            </td>
                         </tr>
                       ))}
                    </tbody>
                 </table>
              </div>
           </Card>
        </TabsContent>

        <TabsContent value="applications" className="animate-in slide-in-from-left-4 duration-500">
           <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {teamApps.map(app => (
                <Card key={app.app_id} className="border-slate-200/60 rounded-3xl shadow-sm hover:shadow-lg transition-all group">
                   <CardHeader className="p-6">
                      <div className="flex items-start justify-between mb-4">
                         <div className="h-10 w-10 bg-indigo-50 rounded-xl flex items-center justify-center">
                            <Layout className="w-5 h-5 text-indigo-600" />
                         </div>
                         <Badge className={app.health_score > 90 ? "bg-emerald-50 text-emerald-600" : "bg-rose-50 text-rose-600"}>
                            {app.health_score}% Health
                         </Badge>
                      </div>
                      <CardTitle className="text-lg font-black tracking-tight group-hover:text-indigo-600 transition-colors">
                         {app.name}
                      </CardTitle>
                      <CardDescription className="line-clamp-2 font-medium">
                         {app.description || "Managed application asset under team oversight."}
                      </CardDescription>
                   </CardHeader>
                   <CardContent className="px-6 pb-6 pt-0 flex justify-between items-center">
                      <div className="text-xs font-bold text-slate-400">
                         {app.table_refs?.length || 0} Tables Linked
                      </div>
                      <Button 
                        onClick={() => navigate(`/applications/${app.app_id}`)}
                        variant="ghost" className="text-indigo-600 font-bold hover:bg-indigo-50"
                      >
                         View Assets <ExternalLink className="w-4 h-4 ml-1.5" />
                      </Button>
                   </CardContent>
                </Card>
              ))}
           </div>
        </TabsContent>

        <TabsContent value="incidents" className="animate-in slide-in-from-left-4 duration-500">
           <Card className="border-slate-200/60 rounded-[2.5rem] shadow-sm overflow-hidden">
              <div className="overflow-x-auto">
                 <table className="w-full text-left">
                    <thead className="bg-slate-50 dark:bg-slate-900/50 border-b border-slate-100 dark:border-slate-800">
                       <tr>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Incident</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Severity</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Status</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Application</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">Assigned</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500">SLA</th>
                          <th className="px-8 py-5 text-[10px] font-black uppercase tracking-widest text-slate-500 text-right">Action</th>
                       </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                       {incidents?.map(inc => (
                         <tr key={inc.incident_id} className="group hover:bg-slate-50/50 transition-colors">
                            <td className="px-8 py-6">
                               <div className="font-black text-slate-900 dark:text-white truncate max-w-[200px]">{inc.title}</div>
                               <div className="text-xs text-slate-400 font-bold">{inc.incident_id} • {inc.table_name}</div>
                            </td>
                            <td className="px-8 py-6">
                               <Badge className={inc.severity === "P1" ? "bg-rose-500" : "bg-slate-100 text-slate-900"}>
                                 {inc.severity}
                               </Badge>
                            </td>
                            <td className="px-8 py-6">
                               <div className="flex items-center gap-2">
                                  <div className={`h-2 w-2 rounded-full ${inc.status === "RESOLVED" ? "bg-emerald-500" : "bg-amber-500 animate-pulse"}`} />
                                  <span className="text-xs font-black uppercase tracking-widest text-slate-600">{inc.status}</span>
                               </div>
                            </td>
                            <td className="px-8 py-6">
                               <span className="text-sm font-bold text-slate-700">{inc.app_name || "Unmapped Asset"}</span>
                            </td>
                            <td className="px-8 py-6">
                               <div className="flex items-center gap-2">
                                  <UserCheck className="w-3.5 h-3.5 text-indigo-500" />
                                  <span className="text-sm font-bold text-slate-700">{inc.assigned_user_name || inc.assigned_user || inc.assignee || "Unassigned"}</span>
                                </div>
                             </td>
                            <td className="px-8 py-6">
                               <Badge className={cn(
                                 "border font-bold",
                                 inc.sla_status === "BREACHED" ? "border-red-200 bg-red-50 text-red-700" :
                                 inc.sla_status === "APPROACHING" ? "border-amber-200 bg-amber-50 text-amber-700" :
                                 "border-emerald-200 bg-emerald-50 text-emerald-700"
                               )}>
                                 {inc.sla_status || "HEALTHY"}
                               </Badge>
                            </td>
                            <td className="px-8 py-6 text-right">
                               <Button size="sm" className="bg-slate-900 dark:bg-slate-800 text-white font-bold rounded-lg hover:bg-indigo-600" onClick={() => navigate(`/incidents/${inc.incident_id}`)}>
                                  Open
                               </Button>
                            </td>
                         </tr>
                       ))}
                       {(!incidents || incidents.length === 0) && (
                         <tr>
                           <td colSpan={7} className="px-8 py-20 text-center">
                              <div className="flex flex-col items-center gap-2">
                                 <CheckCircle2 className="w-10 h-10 text-emerald-200" />
                                 <div className="font-bold text-slate-900">Zero incidents active</div>
                                 <div className="text-sm text-slate-500">This team is maintaining high reliability.</div>
                              </div>
                           </td>
                         </tr>
                       )}
                    </tbody>
                 </table>
              </div>
           </Card>
        </TabsContent>

        <TabsContent value="activity" className="animate-in slide-in-from-left-4 duration-500">
           <Card className="border-slate-200/60 rounded-[2.5rem] shadow-sm p-12">
              <div className="relative space-y-12 before:absolute before:inset-0 before:ml-5 before:-translate-x-px md:before:mx-auto md:before:translate-x-0 before:h-full before:w-0.5 before:bg-gradient-to-b before:from-transparent before:via-slate-200 before:to-transparent">
                 {[
                   { t: "10:32 AM", title: "Incident P2-9821 Assigned", desc: "System auto-assigned to John Doe based on app owner mapping.", icon: Activity, bg: "indigo" },
                   { t: "Yesterday", title: "New Application Onboarded", desc: "Team established ownership for 'Inventory v2' data group.", icon: Layout, bg: "emerald" },
                   { t: "2 days ago", title: "SLA Policy Updated", desc: "Target resolution time for P3 incidents reduced to 36 hours.", icon: Clock, bg: "amber" },
                 ].map((act, i) => (
                   <div key={i} className="relative flex items-center justify-between md:justify-normal md:odd:flex-row-reverse group">
                      <div className="flex items-center justify-center w-10 h-10 rounded-full border border-white bg-slate-100 dark:bg-slate-900 shadow shrink-0 md:order-1 md:group-odd:-translate-x-1/2 md:group-even:translate-x-1/2 z-10">
                         <act.icon className="w-4 h-4 text-slate-500" />
                      </div>
                      <div className="w-[calc(100%-4rem)] md:w-[calc(50%-2.5rem)] p-6 rounded-3xl bg-white dark:bg-slate-950 border border-slate-100 dark:border-slate-800 shadow-sm hover:shadow-md transition-shadow">
                         <div className="flex items-center justify-between space-x-2 mb-1">
                            <div className="font-black text-slate-900 dark:text-white">{act.title}</div>
                            <time className="font-bold text-indigo-500 text-xs">{act.t}</time>
                         </div>
                         <div className="text-slate-500 dark:text-slate-400 font-medium text-sm">{act.desc}</div>
                      </div>
                   </div>
                 ))}
              </div>
           </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
