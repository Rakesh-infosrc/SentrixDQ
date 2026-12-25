import * as React from "react";
import { useQuery, useQueries, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson, apiDelete } from "@/lib/api";
import { useNavigate } from "react-router-dom";
import { 
  Layers, 
  Plus, 
  Search, 
  Users, 
  Database, 
  ShieldCheck,
  Loader2,
  ArrowRight,
  ChevronRight,
  LayoutGrid,
  Activity,
  Trash2
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { 
  Dialog, 
  DialogContent, 
  DialogHeader, 
  DialogTitle, 
  DialogDescription,
  DialogFooter
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Checkbox } from "@/components/ui/checkbox";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { cn } from "@/lib/utils";
import { toast } from "sonner";
import { getVisibleTables, type VisibleTable } from "@/lib/api-integrations-connections";

import { useConnectionContext } from "@/contexts/ConnectionContext";
import { useAuth } from "@/contexts/AuthContext";

interface App {
  app_id: string;
  name: string;
  description?: string;
  connection_id: string;
  health_score: number;
  risk_score: number;
  incident_count: number;
  team_owner_id?: string;
  tags: string[];
  table_refs: TableRef[];
  created_at: string;
}

interface TableRef {
  connection_id: string;
  datasource: string;
  table_name: string;
}

export default function Applications() {
  const [isCreateOpen, setIsCreateOpen] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { isSuperAdmin } = useAuth();

  const { data: apps, isLoading } = useQuery<App[]>({
    queryKey: ["observability-apps"],
    queryFn: () => apiGet("/applications"),
  });

  const filteredApps = apps?.filter(app => 
    app.name.toLowerCase().includes(search.toLowerCase()) || 
    app.description?.toLowerCase().includes(search.toLowerCase())
  );

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiDelete(`/applications/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["observability-apps"] });
      toast.success("Application removed");
    },
    onError: (err: any) => {
      toast.error(err.message || "Failed to delete application");
    }
  });

  const handleDelete = (e: React.MouseEvent, app: App) => {
    e.stopPropagation();
    if (confirm(`Are you sure you want to delete "${app.name}"? This cannot be undone.`)) {
      deleteMutation.mutate(app.app_id);
    }
  };

  return (
    <div className="space-y-8 animate-in fade-in duration-700">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
             <div className="h-8 w-8 rounded-lg bg-indigo-600/10 flex items-center justify-center">
                <Layers className="h-5 w-5 text-indigo-600" />
             </div>
             <h1 className="text-3xl font-black tracking-tight text-slate-800">Applications</h1>
          </div>
          <p className="text-slate-500 text-sm max-w-xl">
            Group your data assets into logical business applications to monitor end-to-end reliability and enforce SLAs.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="relative w-64">
             <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
             <Input 
                placeholder="Search apps..." 
                className="pl-9 h-10 rounded-xl bg-white border-slate-200" 
                value={search}
                onChange={(e) => setSearch(e.target.value)}
             />
          </div>
          {isSuperAdmin ? (
            <Button
              className="rounded-xl h-10 bg-indigo-600 hover:bg-indigo-500 shadow-lg shadow-indigo-200 gap-2"
              onClick={() => setIsCreateOpen(true)}
            >
              <Plus className="h-4 w-4" />
              New Application
            </Button>
          ) : null}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {isLoading ? (
          Array.from({ length: 3 }).map((_, i) => (
            <Card key={i} className="rounded-2xl border-slate-200/60 bg-white/50 animate-pulse h-48" />
          ))
        ) : filteredApps?.length === 0 ? (
          <div className="col-span-full py-20 flex flex-col items-center justify-center border-2 border-dashed border-slate-200 rounded-3xl bg-slate-50/50">
             <div className="h-16 w-16 rounded-3xl bg-white shadow-xl flex items-center justify-center mb-4">
                <Layers className="h-8 w-8 text-slate-300" />
             </div>
             <h3 className="text-lg font-bold text-slate-600">No applications in your scope</h3>
             <p className="text-slate-400 text-sm mb-6 max-w-md text-center">
               {isSuperAdmin
                 ? "Start by grouping your tables into a business application."
                 : "Applications are assigned by your platform administrator. If you expect to see assets here, check your connection and team access."}
             </p>
             {isSuperAdmin ? (
               <Button variant="outline" className="rounded-xl" onClick={() => setIsCreateOpen(true)}>
                 Create First App
               </Button>
             ) : null}
          </div>
        ) : (
          filteredApps?.map(app => (
            <Card key={app.app_id} className="rounded-2xl border-slate-200/60 bg-white hover:shadow-2xl hover:shadow-indigo-500/10 transition-all duration-300 group overflow-hidden border-t-4 border-t-indigo-600/20">
              <CardHeader className="pb-2">
                <div className="flex items-start justify-between">
                  <div className="space-y-1">
                    <CardTitle className="text-lg font-bold text-slate-800 group-hover:text-indigo-600 transition-colors">
                      {app.name}
                    </CardTitle>
                    <CardDescription className="text-xs line-clamp-1">
                      {app.description || "No description provided."}
                    </CardDescription>
                  </div>
                  <div className="flex gap-2">
                    <div className={cn(
                      "h-10 w-10 rounded-xl flex flex-col items-center justify-center font-black",
                      app.health_score >= 90 ? "bg-emerald-50 text-emerald-600 border border-emerald-100" :
                      app.health_score >= 70 ? "bg-amber-50 text-amber-600 border border-amber-100" :
                      "bg-red-50 text-red-600 border border-red-100"
                    )}>
                      <span className="text-[10px] leading-none">{Math.round(app.health_score)}%</span>
                      <span className="text-[7px] uppercase tracking-tighter opacity-70">Health</span>
                    </div>
                    <div className={cn(
                      "h-10 w-10 rounded-xl flex flex-col items-center justify-center font-black",
                      app.risk_score >= 70 ? "bg-red-50 text-red-600 border border-red-100" :
                      app.risk_score >= 40 ? "bg-orange-50 text-orange-600 border border-orange-100" :
                      "bg-emerald-50 text-emerald-600 border border-emerald-100"
                    )}>
                      <span className="text-[10px] leading-none">{Math.round(app.risk_score)}</span>
                      <span className="text-[7px] uppercase tracking-tighter opacity-70">Risk</span>
                    </div>
                    {isSuperAdmin ? (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-slate-300 hover:text-red-500 hover:bg-red-50 rounded-lg transition-colors"
                        onClick={(e) => handleDelete(e, app)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    ) : null}
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-center gap-4 py-2 border-y border-slate-50">
                  <div className="flex flex-col">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Assets</span>
                    <div className="flex items-center gap-1.5 mt-0.5">
                       <Database className="h-3 w-3 text-indigo-500" />
                       <span className="text-sm font-bold text-slate-700">{app.table_refs.length}</span>
                    </div>
                  </div>
                  <div className="h-8 w-[1px] bg-slate-100" />
                  <div className="flex flex-col">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Incidents</span>
                    <div className="flex items-center gap-1.5 mt-0.5">
                       <ShieldCheck className={cn("h-3 w-3", app.incident_count > 0 ? "text-red-500" : "text-emerald-500")} />
                       <span className={cn("text-sm font-bold", app.incident_count > 0 ? "text-red-600" : "text-slate-700")}>
                         {app.incident_count} Active
                       </span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                   {app.tags.map(tag => (
                     <Badge key={tag} variant="secondary" className="text-[9px] h-5 rounded-md font-bold uppercase tracking-tighter bg-slate-100 text-slate-500">
                        {tag}
                     </Badge>
                   ))}
                </div>

                <Button 
                  variant="ghost" 
                  className="w-full justify-between h-9 rounded-xl group/btn hover:bg-indigo-50 hover:text-indigo-600 transition-all"
                  onClick={() => navigate(`/applications/${encodeURIComponent(app.app_id)}`)}
                >
                  <span className="text-xs font-bold">View Application Details</span>
                  <ChevronRight className="h-4 w-4 group-hover/btn:translate-x-1 transition-transform" />
                </Button>
              </CardContent>
            </Card>
          ))
        )}
      </div>

      {isSuperAdmin ? (
        <CreateApplicationModal
          isOpen={isCreateOpen}
          onClose={() => setIsCreateOpen(false)}
          onSuccess={() => {
            setIsCreateOpen(false);
            queryClient.invalidateQueries({ queryKey: ["observability-apps"] });
          }}
        />
      ) : null}
    </div>
  );
}

function CreateApplicationModal({ isOpen, onClose, onSuccess }: { isOpen: boolean, onClose: () => void, onSuccess: () => void }) {
  const [step, setStep] = React.useState(1);
  const { activeConnectionId, connections } = useConnectionContext();
  
  // Get the first active connection ID to associate with the app
  const defaultConnId = React.useMemo(() => {
    for (const ids of Object.values(activeConnectionId)) {
      if (ids && ids.length > 0) return ids[0];
    }
    return "";
  }, [activeConnectionId]);

  const [formData, setFormData] = React.useState({
    name: "",
    description: "",
    tags: [] as string[],
    table_refs: [] as TableRef[],
    connection_id: defaultConnId,
    member_user_ids: [] as string[],
  });

  // Update connection_id if the global selection changes before Step 1 is submitted
  React.useEffect(() => {
    if (defaultConnId && !formData.connection_id) {
      setFormData(prev => ({ ...prev, connection_id: defaultConnId }));
    }
  }, [defaultConnId]);

  const [tableSearch, setTableSearch] = React.useState("");
  const [userSearch, setUserSearch] = React.useState("");

  // Fetch hierarchical tables only for the selected application connection.
  const activeEntries = React.useMemo(() => {
    const entries: Array<{ ds: string; id: string }> = [];
    Object.entries(activeConnectionId).forEach(([ds, ids]) => {
      if (Array.isArray(ids)) {
        ids.forEach(id => {
          if (id === formData.connection_id) entries.push({ ds, id });
        });
      }
    });
    return entries;
  }, [activeConnectionId, formData.connection_id]);

  const discoveryQueries = useQueries({
    queries: activeEntries.map(entry => ({
      queryKey: ["visible-tables", entry.ds, entry.id],
      queryFn: () => getVisibleTables(entry.ds, entry.id),
      enabled: isOpen && step === 2
    }))
  });

  const { data: adminUsers = [], isLoading: adminUsersLoading } = useQuery({
    queryKey: ["admin-users-app-create"],
    queryFn: () =>
      apiGet<
        Array<{ user_id: string; username: string; name?: string; email?: string; role?: string }>
      >("/admin/users"),
    enabled: isOpen && step === 3,
  });

  const filteredAdminUsers = React.useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    if (!q) return adminUsers;
    return adminUsers.filter(
      (u) =>
        u.username.toLowerCase().includes(q) ||
        (u.name || "").toLowerCase().includes(q) ||
        (u.email || "").toLowerCase().includes(q)
    );
  }, [adminUsers, userSearch]);

  const isLoadingAssets = discoveryQueries.some(q => q.isLoading);

  // Build hierarchical tree
  const tableTree = React.useMemo(() => {
    const dbMap = new Map<string, Map<string, (VisibleTable & { ds: string })[]>>();
    
    discoveryQueries.forEach((q, idx) => {
      const entry = activeEntries[idx];
      if (!q.data?.tables) return;

      q.data.tables.forEach(t => {
        const db = t.catalog || t.database || "Default";
        const schema = t.schema || "Public";
        
        if (!dbMap.has(db)) dbMap.set(db, new Map());
        const schemaMap = dbMap.get(db)!;
        
        if (!schemaMap.has(schema)) schemaMap.set(schema, []);
        schemaMap.get(schema)!.push({ ...t, ds: entry.ds });
      });
    });
    
    return Array.from(dbMap.entries()).map(([dbName, schemas]) => ({
      name: dbName,
      schemas: Array.from(schemas.entries()).map(([schemaName, tables]) => ({
        name: schemaName,
        tables: tables.filter(t => 
          t.table_name.toLowerCase().includes(tableSearch.toLowerCase())
        )
      })).filter(s => s.tables.length > 0)
    })).filter(d => d.schemas.length > 0);
  }, [discoveryQueries, tableSearch, activeEntries]);

  const createMutation = useMutation({
    mutationFn: (data: typeof formData) =>
      apiPostJson("/applications", {
        name: data.name,
        description: data.description || undefined,
        connection_id: data.connection_id,
        tags: data.tags,
        table_refs: data.table_refs,
        application_member_ids: data.member_user_ids,
      }),
    onSuccess: () => {
      toast.success("Application created successfully");
      onSuccess();
      setStep(1);
      setUserSearch("");
      setFormData({
        name: "",
        description: "",
        tags: [],
        table_refs: [],
        connection_id: defaultConnId,
        member_user_ids: [],
      });
    },
    onError: (err) => {
      toast.error("Failed to create application");
    }
  });

  const toggleMemberUser = (userId: string) => {
    setFormData((prev) => ({
      ...prev,
      member_user_ids: prev.member_user_ids.includes(userId)
        ? prev.member_user_ids.filter((id) => id !== userId)
        : [...prev.member_user_ids, userId],
    }));
  };

  const toggleAsset = (ref: TableRef) => {
    if (ref.connection_id !== formData.connection_id) {
      toast.error("Applications can only contain tables from one connection.");
      return;
    }
    const key = `${ref.connection_id}:${ref.datasource}:${ref.table_name}`;
    setFormData((prev) => ({
      ...prev,
      table_refs: prev.table_refs.some(
        (r) => `${r.connection_id}:${r.datasource}:${r.table_name}` === key
      )
        ? prev.table_refs.filter((r) => `${r.connection_id}:${r.datasource}:${r.table_name}` !== key)
        : [...prev.table_refs, ref],
    }));
  };

  const resetModal = () => {
    setStep(1);
    setTableSearch("");
    setUserSearch("");
    setFormData({
      name: "",
      description: "",
      tags: [],
      table_refs: [],
      connection_id: defaultConnId,
      member_user_ids: [],
    });
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(val) => {
        if (!val) {
          resetModal();
          onClose();
        }
      }}
    >
      <DialogContent className="sm:max-w-[600px] p-0 overflow-hidden border-none rounded-3xl shadow-2xl">
        <div className="h-2 w-full bg-slate-100 relative">
           <div 
             className="absolute left-0 top-0 h-full bg-indigo-600 transition-all duration-500" 
             style={{ width: `${(step / 3) * 100}%` }}
           />
        </div>

        <DialogHeader className="p-8 pb-0">
          <div className="flex items-center gap-3 mb-2">
             <div className="h-10 w-10 rounded-2xl bg-indigo-50 flex items-center justify-center">
                <LayoutGrid className="h-6 w-6 text-indigo-600" />
             </div>
             <div className="space-y-1 text-left">
                <DialogTitle className="text-2xl font-black text-slate-800 tracking-tight">
                  {step === 1 ? "Define Application" : step === 2 ? "Select Data Assets" : "Assign users"}
                </DialogTitle>
                <DialogDescription className="text-xs font-medium">
                  {step === 1
                    ? "Start by naming your new logical business grouping."
                    : step === 2
                      ? "Select the tables that belong to this application."
                      : "Choose users who should see this application in their workspace. You remain an owner automatically."}
                </DialogDescription>
             </div>
          </div>
        </DialogHeader>

        <div className="p-8">
          {step === 1 ? (
            <div className="space-y-6 animate-in slide-in-from-right-4 duration-300">
              <div className="space-y-2">
                <label className="text-[11px] font-black uppercase tracking-widest text-slate-400">Application Name</label>
                <Input 
                  placeholder="e.g. Sales Analytics Production" 
                  className="h-12 rounded-xl border-slate-200 focus-visible:ring-indigo-500/30"
                  value={formData.name}
                  onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                />
              </div>
              <div className="space-y-2">
                <label className="text-[11px] font-black uppercase tracking-widest text-slate-400">Description</label>
                <textarea 
                  placeholder="What is the purpose of this application?"
                  className="w-full min-h-[100px] rounded-xl border border-slate-200 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500/30 transition-all"
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                />
              </div>
              <div className="space-y-2">
                <label className="text-[11px] font-black uppercase tracking-widest text-slate-400">Connection</label>
                <select
                  className="w-full h-12 rounded-xl border border-slate-200 bg-white px-3 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                  value={formData.connection_id}
                  onChange={(e) => setFormData({ ...formData, connection_id: e.target.value, table_refs: [] })}
                >
                  <option value="">Select a connection</option>
                  {connections
                    .filter(c => Object.values(activeConnectionId).some(ids => Array.isArray(ids) && ids.includes(c.id)))
                    .map(c => (
                      <option key={c.id} value={c.id}>
                        {c.connection_name || c.id} ({c.datasource})
                      </option>
                    ))}
                </select>
              </div>
            </div>
          ) : step === 2 ? (
            <div className="space-y-4 animate-in slide-in-from-right-4 duration-300">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <Input 
                  placeholder="Filter tables by name or source..."
                  className="h-10 pl-10 rounded-xl border-slate-200"
                  value={tableSearch}
                  onChange={(e) => setTableSearch(e.target.value)}
                />
              </div>

              <ScrollArea className="h-[300px] rounded-2xl border border-slate-100 bg-slate-50/50 p-2">
                {isLoadingAssets ? (
                  <div className="h-full flex items-center justify-center">
                    <Loader2 className="h-6 w-6 animate-spin text-indigo-500" />
                  </div>
                ) : tableTree.length === 0 ? (
                  <div className="h-full flex items-center justify-center text-xs text-slate-400">
                    {formData.connection_id ? "No tables found for this connection." : "Select a connection first."}
                  </div>
                ) : (
                  <div className="p-2">
                    <Accordion type="multiple" className="w-full">
                      {tableTree.map((db, dbIdx) => (
                        <AccordionItem key={db.name} value={`db-${dbIdx}`} className="border-none mb-2">
                          <AccordionTrigger className="hover:no-underline py-2 px-3 bg-slate-100/50 rounded-xl">
                            <div className="flex items-center gap-2">
                               <Database className="h-4 w-4 text-indigo-500" />
                               <span className="text-xs font-black text-slate-700">{db.name}</span>
                               <Badge variant="secondary" className="text-[9px] h-4 rounded-md font-bold">
                                 {db.schemas.length} Schema(s)
                               </Badge>
                            </div>
                          </AccordionTrigger>
                          <AccordionContent className="pt-2 pl-4">
                            <Accordion type="multiple" className="w-full">
                              {db.schemas.map((schema, sIdx) => (
                                <AccordionItem key={schema.name} value={`schema-${dbIdx}-${sIdx}`} className="border-none mb-1">
                                  <AccordionTrigger className="hover:no-underline py-1.5 px-3 bg-white border border-slate-100 rounded-lg">
                                    <div className="flex items-center gap-2">
                                       <Layers className="h-3.5 w-3.5 text-indigo-400" />
                                       <span className="text-[11px] font-bold text-slate-600">{schema.name}</span>
                                       <span className="text-[9px] text-slate-400 font-medium">({schema.tables.length} tables)</span>
                                    </div>
                                  </AccordionTrigger>
                                  <AccordionContent className="pt-1 pl-4 space-y-1">
                                    {schema.tables.map(table => {
                                      const ref = {
                                        connection_id: formData.connection_id,
                                        datasource: table.ds,
                                        table_name: table.table_name,
                                      };
                                      const refKey = `${ref.connection_id}:${ref.datasource}:${ref.table_name}`;
                                      const isSelected = formData.table_refs.some(r => `${r.connection_id}:${r.datasource}:${r.table_name}` === refKey);
                                      return (
                                        <div 
                                          key={refKey}
                                          className={cn(
                                            "flex items-center gap-3 p-2 rounded-lg cursor-pointer transition-all border border-transparent",
                                            isSelected ? "bg-indigo-50/50 border-indigo-100" : "hover:bg-slate-100/50"
                                          )}
                                          onClick={() => toggleAsset(ref)}
                                        >
                                          <Checkbox checked={isSelected} className="rounded-sm border-slate-300" />
                                          <div className="flex flex-col min-w-0">
                                            <span className={cn("text-[11px] font-bold truncate", isSelected ? "text-indigo-600" : "text-slate-700")}>
                                              {table.table_name.split('.').pop()}
                                            </span>
                                            <span className="text-[9px] text-slate-400 truncate opacity-70">
                                              {table.table_name}
                                            </span>
                                          </div>
                                        </div>
                                      );
                                    })}
                                  </AccordionContent>
                                </AccordionItem>
                              ))}
                            </Accordion>
                          </AccordionContent>
                        </AccordionItem>
                      ))}
                    </Accordion>
                  </div>
                )}
              </ScrollArea>
              <div className="text-[10px] font-bold text-slate-400 flex items-center gap-1 px-1">
                 <Activity className="h-3 w-3" />
                 {formData.table_refs.length} asset(s) selected for this application.
              </div>
            </div>
          ) : (
            <div className="space-y-4 animate-in slide-in-from-right-4 duration-300">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <Input
                  placeholder="Search users by name, email, or username..."
                  className="h-10 pl-10 rounded-xl border-slate-200"
                  value={userSearch}
                  onChange={(e) => setUserSearch(e.target.value)}
                />
              </div>
              <ScrollArea className="h-[300px] rounded-2xl border border-slate-100 bg-slate-50/50 p-2">
                {adminUsersLoading ? (
                  <div className="h-full flex items-center justify-center py-16">
                    <Loader2 className="h-6 w-6 animate-spin text-indigo-500" />
                  </div>
                ) : filteredAdminUsers.length === 0 ? (
                  <div className="h-full flex items-center justify-center text-xs text-slate-400 py-16">
                    No users match your search.
                  </div>
                ) : (
                  <div className="p-2 space-y-1">
                    {filteredAdminUsers.map((u) => {
                      const checked = formData.member_user_ids.includes(u.user_id);
                      return (
                        <div
                          key={u.user_id}
                          className={cn(
                            "flex items-center gap-3 p-2.5 rounded-xl cursor-pointer border transition-all",
                            checked ? "bg-indigo-50/60 border-indigo-100" : "border-transparent hover:bg-slate-100/60"
                          )}
                          onClick={() => toggleMemberUser(u.user_id)}
                        >
                          <Checkbox checked={checked} className="rounded-sm border-slate-300" />
                          <div className="flex flex-col min-w-0 flex-1">
                            <span className={cn("text-xs font-bold truncate", checked ? "text-indigo-700" : "text-slate-800")}>
                              {u.name || u.username}
                            </span>
                            <span className="text-[10px] text-slate-500 truncate">
                              {u.username}
                              {u.email ? ` · ${u.email}` : ""}
                            </span>
                          </div>
                          <Badge variant="outline" className="text-[9px] shrink-0 font-bold uppercase">
                            {u.role || "USER"}
                          </Badge>
                        </div>
                      );
                    })}
                  </div>
                )}
              </ScrollArea>
              <div className="text-[10px] font-bold text-slate-400 flex items-center gap-1 px-1">
                <Users className="h-3 w-3" />
                {formData.member_user_ids.length} user(s) selected as application members (in addition to you as owner).
              </div>
            </div>
          )}
        </div>

        <DialogFooter className="p-8 pt-0 bg-slate-50/50 flex flex-row items-center justify-between border-t border-slate-100">
           <div className="text-xs font-medium text-slate-400">
              {step === 1 ? "Step 1 of 3" : step === 2 ? "Step 2 of 3" : "Step 3 of 3"}
           </div>
           <div className="flex gap-2">
              <Button
                variant="ghost"
                className="rounded-xl"
                onClick={() => {
                  if (step === 1) {
                    resetModal();
                    onClose();
                  } else {
                    setStep(step - 1);
                  }
                }}
              >
                {step === 1 ? "Cancel" : "Back"}
              </Button>
              <Button 
                className="rounded-xl bg-slate-900 hover:bg-slate-800 min-w-[100px] gap-2"
                disabled={
                  step === 1
                    ? !formData.name || !formData.connection_id
                    : step === 2
                      ? formData.table_refs.length === 0 || createMutation.isPending
                      : createMutation.isPending
                }
                onClick={() => {
                  if (step === 1) setStep(2);
                  else if (step === 2) setStep(3);
                  else createMutation.mutate(formData);
                }}
              >
                {createMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
                {step === 3 ? "Create Application" : "Continue"}
                {step !== 3 ? <ArrowRight className="h-4 w-4" /> : null}
              </Button>
           </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

