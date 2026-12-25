import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { 
  Users, UserPlus, Shield, Database, Plus, Search, 
  Trash2, Settings, ChevronRight, Globe, Lock, Info
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson, apiPutJson, apiDelete } from "@/lib/api";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  DialogFooter,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";

interface Team {
  team_id: string;
  name: string;
  description?: string;
  members: string[];
  allowed_connections: string[];
  allowed_tables: string[];
  created_at: string;
}

export default function TeamManagement() {
  const queryClient = useQueryClient();
  const [isCreateOpen, setIsCreateOpen] = React.useState(false);
  const [newTeam, setNewTeam] = React.useState({ name: "", description: "" });

  const { data: teams, isLoading } = useQuery({
    queryKey: ["teams"],
    queryFn: () => apiGet<Team[]>("/teams"),
  });

  const createMutation = useMutation({
    mutationFn: (data: any) => apiPostJson("/teams", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      setIsCreateOpen(false);
      setNewTeam({ name: "", description: "" });
      toast.success("Team created successfully");
    }
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/teams/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      toast.success("Team deleted");
    }
  });

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-700">
      <div className="flex items-center justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
             <div className="h-8 w-8 bg-blue-600 rounded-lg flex items-center justify-center shadow-lg shadow-blue-200 dark:shadow-none">
                <Users className="h-5 w-5 text-white" />
             </div>
             <h1 className="text-3xl font-black tracking-tight text-slate-900 dark:text-white">Team Management</h1>
          </div>
          <p className="text-slate-500 dark:text-slate-400 font-medium">
            Define organizational structures and delegate resource access via inherited scopes.
          </p>
        </div>

        <Dialog open={isCreateOpen} onOpenChange={setIsCreateOpen}>
          <DialogTrigger asChild>
            <Button className="bg-blue-600 hover:bg-blue-700 text-white font-bold gap-2 h-11 px-6 shadow-xl shadow-blue-200 dark:shadow-none">
              <Plus className="w-5 h-5" /> Create New Team
            </Button>
          </DialogTrigger>
          <DialogContent className="sm:max-w-[425px]">
            <DialogHeader>
              <DialogTitle className="text-xl font-black tracking-tight">New Governance Team</DialogTitle>
              <CardDescription>Establish a new team container for members and scopes.</CardDescription>
            </DialogHeader>
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <label className="text-xs font-black uppercase tracking-widest text-slate-500">Team Name</label>
                <Input 
                  placeholder="e.g. Data Science Ops" 
                  value={newTeam.name}
                  onChange={(e) => setNewTeam({...newTeam, name: e.target.value})}
                  className="font-bold h-11"
                />
              </div>
              <div className="space-y-2">
                <label className="text-xs font-black uppercase tracking-widest text-slate-500">Description</label>
                <Textarea 
                  placeholder="Describe the team's responsibility..." 
                  value={newTeam.description}
                  onChange={(e) => setNewTeam({...newTeam, description: e.target.value})}
                  className="resize-none"
                />
              </div>
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setIsCreateOpen(false)}>Cancel</Button>
              <Button 
                className="bg-blue-600 hover:bg-blue-700 text-white font-bold"
                onClick={() => createMutation.mutate(newTeam)}
                disabled={!newTeam.name.trim()}
              >
                Create Team
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {isLoading ? (
          [1,2,3].map(i => <div key={i} className="h-64 bg-slate-100 dark:bg-slate-900 rounded-3xl animate-pulse" />)
        ) : teams?.map((team) => (
          <Card key={team.team_id} className="group overflow-hidden border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-xl hover:-translate-y-1 transition-all duration-300">
            <CardHeader className="bg-slate-50 dark:bg-slate-900/50 border-b border-slate-100 dark:border-slate-800 p-6">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                   <div className="h-6 w-6 bg-white dark:bg-slate-950 rounded flex items-center justify-center shadow-sm">
                      <Lock className="w-3.5 h-3.5 text-slate-400" />
                   </div>
                   <span className="text-[10px] font-black uppercase tracking-widest text-slate-400">Team Resource</span>
                </div>
                <Button 
                  variant="ghost" 
                  size="icon" 
                  className="h-8 w-8 text-slate-400 hover:text-red-600 hover:bg-red-50"
                  onClick={() => deleteMutation.mutate(team.team_id)}
                >
                  <Trash2 className="w-4 h-4" />
                </Button>
              </div>
              <CardTitle className="text-xl font-black tracking-tight text-slate-900 dark:text-white">
                {team.name}
              </CardTitle>
              <CardDescription className="line-clamp-2 font-medium h-10 mt-1">
                {team.description || "No description provided."}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 space-y-6">
              <div className="flex items-center justify-between">
                 <div className="space-y-1">
                    <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Active Members</div>
                    <div className="flex -space-x-2">
                       {team.members.slice(0, 4).map((m, i) => (
                         <div key={i} className="h-8 w-8 rounded-full bg-slate-200 border-2 border-white dark:border-slate-950 flex items-center justify-center text-[10px] font-bold">
                            {m.slice(0, 2).toUpperCase()}
                         </div>
                       ))}
                       {team.members.length > 4 && (
                         <div className="h-8 w-8 rounded-full bg-blue-100 text-blue-600 border-2 border-white dark:border-slate-950 flex items-center justify-center text-[10px] font-bold">
                            +{team.members.length - 4}
                         </div>
                       )}
                       {team.members.length === 0 && <span className="text-xs text-slate-400 italic">No members</span>}
                    </div>
                 </div>
                 <Button variant="ghost" size="sm" className="h-8 text-blue-600 hover:text-blue-700 hover:bg-blue-50 font-bold">
                    <UserPlus className="w-4 h-4 mr-1.5" /> Invite
                 </Button>
              </div>

              <div className="space-y-3">
                 <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Inherited Scopes</div>
                 <div className="grid grid-cols-2 gap-2">
                    <div className="bg-slate-50 dark:bg-slate-900/50 p-2 rounded-lg border border-slate-100 dark:border-slate-800 flex items-center gap-2">
                       <Database className="w-3.5 h-3.5 text-blue-500" />
                       <span className="text-[11px] font-bold">{team.allowed_connections.length} Conns</span>
                    </div>
                    <div className="bg-slate-50 dark:bg-slate-900/50 p-2 rounded-lg border border-slate-100 dark:border-slate-800 flex items-center gap-2">
                       <Shield className="w-3.5 h-3.5 text-emerald-500" />
                       <span className="text-[11px] font-bold">{team.allowed_tables.length} Tables</span>
                    </div>
                 </div>
              </div>

              <Button className="w-full h-10 font-bold tracking-tight bg-slate-900 dark:bg-slate-800 text-white hover:bg-slate-800 gap-2">
                 Configure Scopes <ChevronRight className="w-4 h-4" />
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
