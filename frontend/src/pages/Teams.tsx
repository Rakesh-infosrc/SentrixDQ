import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { 
  Users, UserPlus, Shield, Database, Plus, Search, 
  Trash2, Settings, ChevronRight, Globe, Lock, Info,
  Activity, AlertCircle, CheckCircle2, TrendingUp,
  Layout, ArrowRight, MousePointer2
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson, apiDelete } from "@/lib/api";
import { toast } from "sonner";
import { useNavigate } from "react-router-dom";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";

function memberAvatarLabel(userId: string, username?: string | null) {
  if (username && username.length >= 2) return username.slice(0, 2).toUpperCase();
  const tail = userId.replace(/^user_/i, "");
  return (tail.slice(0, 2) || "??").toUpperCase();
}

interface TeamMetrics {
  members_count: number;
  applications_count: number;
  active_incidents: number;
  sla_breaches: number;
  health_score: number;
  open_incidents?: number;
  active_p1_count?: number;
  avg_mttr_minutes?: number;
  workload_score?: number;
  workload_state?: "HEALTHY" | "LOADED" | "OVERLOADED";
}

interface Team {
  team_id: string;
  name: string;
  description?: string;
  connection_id: string;
  member_ids: string[];
  app_ids: string[];
  metrics: TeamMetrics;
  created_at: string;
}

export default function Teams() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isSuperAdmin } = useAuth();
  const { activeConnectionId } = useConnectionContext();
  const activeConnection = React.useMemo(() => {
    for (const ds in activeConnectionId) {
      const ids = activeConnectionId[ds as any];
      if (ids && ids.length > 0) return ids[0];
    }
    return null;
  }, [activeConnectionId]);
  const [search, setSearch] = React.useState("");
  const [isCreateOpen, setIsCreateOpen] = React.useState(false);
  
  const [newTeam, setNewTeam] = React.useState({ 
    name: "", 
    description: "", 
    connection_id: activeConnection || "",
    member_ids: [] as string[],
    app_ids: [] as string[]
  });

  const { data: teams, isLoading } = useQuery({
    queryKey: ["teams", activeConnection],
    queryFn: () => apiGet<Team[]>(`/teams?connection_ids=${activeConnection || ""}`),
  });

  const { data: users } = useQuery({
    queryKey: ["admin", "users"],
    queryFn: () => apiGet<any[]>("/admin/users"),
    enabled: isSuperAdmin,
  });

  const { data: apps } = useQuery({
    queryKey: ["apps", activeConnection],
    queryFn: () => apiGet<any[]>(`/applications?connection_id=${activeConnection}`),
  });

  const createMutation = useMutation({
    mutationFn: (data: any) => apiPostJson("/teams", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      setIsCreateOpen(false);
      setNewTeam({ name: "", description: "", connection_id: activeConnection || "", member_ids: [], app_ids: [] });
      toast.success("Enterprise Team established");
    },
    onError: (err: any) => toast.error(err.message || "Failed to create team")
  });

  const filteredTeams = teams?.filter(t => 
    t.name.toLowerCase().includes(search.toLowerCase()) ||
    t.description?.toLowerCase().includes(search.toLowerCase())
  );

  const getHealthColor = (score: number) => {
    if (score >= 90) return "text-emerald-500 bg-emerald-50 border-emerald-100";
    if (score >= 70) return "text-amber-500 bg-amber-50 border-amber-100";
    return "text-red-500 bg-red-50 border-red-100";
  };

  const workloadBadge = (metrics?: TeamMetrics) => {
    const state = metrics?.workload_state || "HEALTHY";
    if (state === "OVERLOADED") return "bg-red-50 text-red-700 border-red-200";
    if (state === "LOADED") return "bg-amber-50 text-amber-700 border-amber-200";
    return "bg-emerald-50 text-emerald-700 border-emerald-200";
  };

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/teams/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      toast.success("Team disbanded");
    },
    onError: (err: any) => {
      toast.error(err.message || "Failed to delete team");
    }
  });

  const handleDelete = (e: React.MouseEvent, team: Team) => {
    e.stopPropagation();
    if (confirm(`Are you sure you want to disband "${team.name}"? This will unlink all members and applications.`)) {
      deleteMutation.mutate(team.team_id);
    }
  };

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in slide-in-from-bottom-4 duration-700">
      {/* Header Section */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
        <div className="space-y-1">
          <div className="flex items-center gap-3">
             <div className="h-12 w-12 bg-indigo-600 rounded-2xl flex items-center justify-center shadow-2xl shadow-indigo-200 dark:shadow-none">
                <Users className="h-6 w-6 text-white" />
             </div>
             <div>
                <h1 className="text-3xl font-black tracking-tighter text-slate-900 dark:text-white">Teams Hub</h1>
                <div className="flex items-center gap-2 mt-0.5">
                   <Badge variant="outline" className="bg-indigo-50/50 text-indigo-600 border-indigo-100 font-bold px-2 py-0">
                      {teams?.length || 0} ACTIVE TEAMS
                   </Badge>
                   <div className="h-1 w-1 rounded-full bg-slate-300" />
                   <p className="text-sm text-slate-500 font-medium tracking-tight">Ownership & Governance Control Center</p>
                </div>
             </div>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="relative w-64 group">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400 group-focus-within:text-indigo-500 transition-colors" />
            <Input 
              placeholder="Search teams..." 
              className="pl-10 h-11 bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 rounded-xl font-bold focus:ring-2 focus:ring-indigo-500 transition-all shadow-sm"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>

          {isSuperAdmin ? (
          <Dialog open={isCreateOpen} onOpenChange={setIsCreateOpen}>
            <DialogTrigger asChild>
              <Button className="h-11 px-6 bg-indigo-600 hover:bg-indigo-700 text-white font-bold rounded-xl shadow-xl shadow-indigo-100 dark:shadow-none gap-2">
                <Plus className="w-5 h-5" /> New Team
              </Button>
            </DialogTrigger>
            <DialogContent className="sm:max-w-[600px] rounded-3xl p-0 overflow-hidden border-none shadow-2xl">
              <div className="bg-indigo-600 p-8 text-white">
                <div className="flex items-center gap-3 mb-2">
                  <div className="h-10 w-10 bg-white/20 rounded-xl flex items-center justify-center backdrop-blur-md">
                    <Users className="w-6 h-6 text-white" />
                  </div>
                  <DialogTitle className="text-2xl font-black tracking-tighter">Establish New Team</DialogTitle>
                </div>
                <p className="text-indigo-100 font-medium">Define ownership boundaries and delegate access scopes.</p>
              </div>
              
              <div className="p-8 space-y-6 bg-white dark:bg-slate-950">
                <div className="grid grid-cols-2 gap-6">
                  <div className="space-y-2">
                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Team Identity</label>
                    <Input 
                      placeholder="e.g. Platform SRE" 
                      value={newTeam.name}
                      onChange={(e) => setNewTeam({...newTeam, name: e.target.value})}
                      className="font-bold h-12 rounded-xl"
                    />
                  </div>
                  <div className="space-y-2">
                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Connection Mapping</label>
                    <Select 
                      value={newTeam.connection_id}
                      onValueChange={(val) => setNewTeam({...newTeam, connection_id: val})}
                    >
                      <SelectTrigger className="h-12 rounded-xl font-bold">
                        <SelectValue placeholder="Select Connection" />
                      </SelectTrigger>
                      <SelectContent>
                        {activeConnection && (
                           <SelectItem value={activeConnection} className="font-bold">{activeConnection}</SelectItem>
                        )}
                        {!activeConnection && <SelectItem value="all" disabled>Select from sidebar first</SelectItem>}
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                <div className="space-y-2">
                  <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Mission Statement</label>
                  <Textarea 
                    placeholder="Describe team responsibilities and SLAs..." 
                    className="rounded-xl min-h-[100px] font-medium"
                    value={newTeam.description}
                    onChange={(e) => setNewTeam({...newTeam, description: e.target.value})}
                  />
                </div>

                <div className="grid grid-cols-2 gap-6">
                   <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Initial Members</label>
                      <Select 
                        onValueChange={(val) => {
                          if (!newTeam.member_ids.includes(val)) {
                            setNewTeam({...newTeam, member_ids: [...newTeam.member_ids, val]});
                          }
                        }}
                      >
                        <SelectTrigger className="h-12 rounded-xl font-bold">
                          <SelectValue placeholder="Add Members" />
                        </SelectTrigger>
                        <SelectContent className="max-h-60">
                          {users?.map(u => (
                            <SelectItem key={u.user_id} value={u.user_id} className="font-medium">
                              {u.username} ({u.role})
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <div className="flex flex-wrap gap-1 mt-2">
                         {newTeam.member_ids.map(mid => (
                           <Badge key={mid} variant="secondary" className="bg-slate-100 text-slate-700 font-bold">
                             {users?.find(u => u.user_id === mid)?.username}
                             <button onClick={() => setNewTeam({...newTeam, member_ids: newTeam.member_ids.filter(id => id !== mid)})} className="ml-1 hover:text-red-500">×</button>
                           </Badge>
                         ))}
                      </div>
                   </div>

                   <div className="space-y-2">
                      <label className="text-[10px] font-black uppercase tracking-widest text-slate-500">Link Applications</label>
                      <Select 
                        onValueChange={(val) => {
                          if (!newTeam.app_ids.includes(val)) {
                            setNewTeam({...newTeam, app_ids: [...newTeam.app_ids, val]});
                          }
                        }}
                      >
                        <SelectTrigger className="h-12 rounded-xl font-bold">
                          <SelectValue placeholder="Add Applications" />
                        </SelectTrigger>
                        <SelectContent className="max-h-60">
                          {apps?.map(a => (
                            <SelectItem key={a.app_id} value={a.app_id} className="font-medium">
                              {a.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <div className="flex flex-wrap gap-1 mt-2">
                         {newTeam.app_ids.map(aid => (
                           <Badge key={aid} variant="secondary" className="bg-indigo-50 text-indigo-700 font-bold border-indigo-100">
                             {apps?.find(a => a.app_id === aid)?.name}
                             <button onClick={() => setNewTeam({...newTeam, app_ids: newTeam.app_ids.filter(id => id !== aid)})} className="ml-1 hover:text-red-500">×</button>
                           </Badge>
                         ))}
                      </div>
                   </div>
                </div>
              </div>

              <DialogFooter className="p-8 bg-slate-50 dark:bg-slate-900/50 border-t border-slate-100 dark:border-slate-800">
                <Button variant="ghost" onClick={() => setIsCreateOpen(false)} className="font-bold">Discard</Button>
                <Button 
                  className="bg-indigo-600 hover:bg-indigo-700 text-white font-bold h-11 px-8 rounded-xl shadow-lg"
                  onClick={() => createMutation.mutate(newTeam)}
                  disabled={!newTeam.name || !newTeam.connection_id}
                >
                  Establish Team
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
          ) : null}
        </div>
      </div>

      {/* Grid Section */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
        {isLoading ? (
          [1,2,3,4,5,6].map(i => <div key={i} className="h-[400px] bg-slate-100 dark:bg-slate-900 rounded-[2.5rem] animate-pulse" />)
        ) : filteredTeams?.map((team) => (
          <Card 
            key={team.team_id} 
            className="group relative bg-white dark:bg-slate-950 border-slate-200/60 dark:border-slate-800/60 shadow-sm hover:shadow-2xl hover:shadow-indigo-500/10 hover:-translate-y-2 transition-all duration-500 rounded-[2.5rem] overflow-hidden"
          >
            {/* Top Pattern/Accent */}
            <div className="absolute top-0 left-0 right-0 h-24 bg-gradient-to-br from-indigo-50/50 to-transparent dark:from-indigo-950/20" />
            
            <CardHeader className="relative p-8 pb-4">
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-2">
                  <div className="h-10 w-10 bg-indigo-50 dark:bg-indigo-900/30 rounded-xl flex items-center justify-center">
                    <Users className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                  </div>
                  <div>
                    <span className="text-[10px] font-black uppercase tracking-widest text-slate-400">Team Governance</span>
                    <h3 className="text-xl font-black tracking-tight text-slate-900 dark:text-white group-hover:text-indigo-600 transition-colors">
                      {team.name}
                    </h3>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <div className={`px-3 py-1 rounded-full border text-[11px] font-black tracking-tight flex items-center gap-1.5 ${getHealthColor(team.metrics.health_score)}`}>
                    <TrendingUp className="w-3 h-3" />
                    {team.metrics.health_score}% HEALTH
                  </div>
                  <div className={cn("px-3 py-1 rounded-full border text-[11px] font-black tracking-tight", workloadBadge(team.metrics))}>
                    {team.metrics.workload_state || "HEALTHY"}
                  </div>
                  {isSuperAdmin ? (
                  <Button 
                    variant="ghost" 
                    size="icon" 
                    className="h-8 w-8 text-slate-300 hover:text-red-500 hover:bg-red-50 rounded-lg transition-colors"
                    onClick={(e) => handleDelete(e, team)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                  ) : null}
                </div>
              </div>
              <p className="text-sm font-medium text-slate-500 dark:text-slate-400 mt-4 line-clamp-2 min-h-[40px]">
                {team.description || "Orchestrating data quality and governance for critical enterprise assets."}
              </p>
            </CardHeader>

            <CardContent className="p-8 pt-2 space-y-6">
              {/* Metrics Bar */}
              <div className="grid grid-cols-3 gap-2 bg-slate-50 dark:bg-slate-900/40 p-4 rounded-3xl border border-slate-100/50 dark:border-slate-800/50">
                 <div className="text-center space-y-0.5">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Members</div>
                    <div className="text-lg font-black text-slate-900 dark:text-white">{team.metrics.members_count}</div>
                 </div>
                 <div className="text-center space-y-0.5 border-x border-slate-200 dark:border-slate-800">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Apps</div>
                    <div className="text-lg font-black text-slate-900 dark:text-white">{team.metrics.applications_count}</div>
                 </div>
                 <div className="text-center space-y-0.5">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Incidents</div>
                    <div className="text-lg font-black text-rose-600">{team.metrics.open_incidents ?? team.metrics.active_incidents}</div>
                 </div>
              </div>

              <div className="grid grid-cols-3 gap-2 bg-white dark:bg-slate-950 p-4 rounded-3xl border border-slate-100/50 dark:border-slate-800/50">
                 <div className="text-center space-y-0.5">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">P1</div>
                    <div className="text-lg font-black text-red-600">{team.metrics.active_p1_count ?? 0}</div>
                 </div>
                 <div className="text-center space-y-0.5 border-x border-slate-200 dark:border-slate-800">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Avg MTTR</div>
                    <div className="text-lg font-black text-slate-900 dark:text-white">{Math.round(team.metrics.avg_mttr_minutes ?? 0)}m</div>
                 </div>
                 <div className="text-center space-y-0.5">
                    <div className="text-[10px] font-black text-slate-400 uppercase tracking-widest">Workload</div>
                    <div className="text-lg font-black text-slate-900 dark:text-white">{Math.round(team.metrics.workload_score ?? 0)}</div>
                 </div>
              </div>

              {/* Status Section */}
              <div className="space-y-3">
                 <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                       <AlertCircle className={`w-4 h-4 ${team.metrics.sla_breaches > 0 ? "text-rose-500 animate-pulse" : "text-slate-300"}`} />
                       <span className="text-xs font-bold text-slate-600 dark:text-slate-300">SLA Breaches</span>
                    </div>
                    <span className={`text-xs font-black ${team.metrics.sla_breaches > 0 ? "text-rose-600" : "text-slate-400"}`}>
                       {team.metrics.sla_breaches} CRITICAL
                    </span>
                 </div>
                 <div className="w-full h-1.5 bg-slate-100 dark:bg-slate-900 rounded-full overflow-hidden">
                    <div 
                      className={`h-full transition-all duration-1000 ${team.metrics.health_score > 80 ? "bg-emerald-500" : "bg-rose-500"}`}
                      style={{ width: `${team.metrics.health_score}%` }}
                    />
                 </div>
              </div>

              {/* Members Preview */}
              <div className="flex items-center justify-between">
                 <div className="flex -space-x-3">
                    {team.member_ids.slice(0, 4).map((uid, i) => (
                      <div key={i} className="h-10 w-10 rounded-full border-2 border-white dark:border-slate-950 bg-indigo-100 flex items-center justify-center text-[11px] font-black text-indigo-600 ring-2 ring-transparent group-hover:ring-indigo-100 transition-all">
                        {memberAvatarLabel(uid, users?.find((u) => u.user_id === uid)?.username)}
                      </div>
                    ))}
                    {team.member_ids.length > 4 && (
                      <div className="h-10 w-10 rounded-full border-2 border-white dark:border-slate-950 bg-slate-900 text-white flex items-center justify-center text-[11px] font-black">
                        +{team.member_ids.length - 4}
                      </div>
                    )}
                 </div>
                 
                 <Button 
                   onClick={() => navigate(`/teams/${team.team_id}`)}
                   className="h-10 rounded-2xl bg-slate-900 dark:bg-slate-800 hover:bg-indigo-600 text-white font-bold gap-2 px-6 shadow-xl shadow-slate-200 dark:shadow-none transition-all group-hover:px-8"
                 >
                    View Team <ArrowRight className="w-4 h-4" />
                 </Button>
              </div>
            </CardContent>
          </Card>
        ))}

        {/* Empty State */}
        {!isLoading && filteredTeams?.length === 0 && (
           <div className="col-span-full py-32 flex flex-col items-center justify-center space-y-4">
              <div className="h-20 w-20 bg-slate-50 dark:bg-slate-900 rounded-full flex items-center justify-center">
                 <Users className="h-10 w-10 text-slate-300" />
              </div>
              <h2 className="text-xl font-bold text-slate-900 dark:text-white">
                {isSuperAdmin ? "No teams discovered" : "No teams for you here"}
              </h2>
              <p className="text-slate-500 font-medium text-center max-w-md">
                {isSuperAdmin
                  ? "Get started by establishing a new governance team."
                  : "You are not a member of any team on the selected connection. Ask an administrator to add you to a team."}
              </p>
              {isSuperAdmin ? (
                <Button onClick={() => setIsCreateOpen(true)} className="bg-indigo-600 font-bold rounded-xl mt-4">
                  + Create First Team
                </Button>
              ) : null}
           </div>
        )}
      </div>
    </div>
  );
}
