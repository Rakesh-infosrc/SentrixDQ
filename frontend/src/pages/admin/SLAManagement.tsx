import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { 
  Target, Clock, ShieldAlert, Activity, Plus, Search, 
  Trash2, Settings, ChevronRight, Bell, AlertTriangle, CheckCircle2,
  TrendingUp, BarChart3
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson } from "@/lib/api";
import { toast } from "sonner";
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

interface SLAConfig {
  sla_id: string;
  name: string;
  app_id: string;
  targets: any[];
  is_active: bool;
  notification_channels: string[];
}

export default function SLAManagement() {
  const queryClient = useQueryClient();
  const [isCreateOpen, setIsCreateOpen] = React.useState(false);

  const { data: configs, isLoading } = useQuery({
    queryKey: ["sla_configs"],
    queryFn: () => apiGet<SLAConfig[]>("/sla/configs"),
  });

  const { data: apps } = useQuery({
    queryKey: ["apps"],
    queryFn: () => apiGet<any[]>("/applications"),
  });

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-700">
      <div className="flex items-center justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
             <div className="h-8 w-8 bg-emerald-600 rounded-lg flex items-center justify-center shadow-lg shadow-emerald-200 dark:shadow-none">
                <Target className="h-5 w-5 text-white" />
             </div>
             <h1 className="text-3xl font-black tracking-tight text-slate-900 dark:text-white">Service Level Governance</h1>
          </div>
          <p className="text-slate-500 dark:text-slate-400 font-medium">
            Define performance targets and operational policies for critical data applications.
          </p>
        </div>

        <Button className="bg-emerald-600 hover:bg-emerald-700 text-white font-bold gap-2 h-11 px-6 shadow-xl shadow-emerald-200 dark:shadow-none">
          <Plus className="w-5 h-5" /> Create SLA Policy
        </Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Card className="border-none shadow-sm bg-white dark:bg-slate-950">
           <CardContent className="p-6 flex items-center gap-4">
              <div className="h-12 w-12 bg-emerald-50 dark:bg-emerald-950/30 rounded-2xl flex items-center justify-center">
                 <CheckCircle2 className="h-6 w-6 text-emerald-600" />
              </div>
              <div>
                 <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Global Compliance</div>
                 <div className="text-2xl font-black text-slate-900 dark:text-white">98.4%</div>
                 <div className="text-[10px] font-bold text-emerald-600 flex items-center gap-1">
                    <TrendingUp className="w-3 h-3" /> +1.2% from last month
                 </div>
              </div>
           </CardContent>
        </Card>
        <Card className="border-none shadow-sm bg-white dark:bg-slate-950">
           <CardContent className="p-6 flex items-center gap-4">
              <div className="h-12 w-12 bg-amber-50 dark:bg-amber-950/30 rounded-2xl flex items-center justify-center">
                 <Clock className="h-6 w-6 text-amber-600" />
              </div>
              <div>
                 <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Avg. Time to Resolve</div>
                 <div className="text-2xl font-black text-slate-900 dark:text-white">4.2h</div>
                 <div className="text-[10px] font-bold text-amber-600 flex items-center gap-1">
                    Target: &lt; 8h
                 </div>
              </div>
           </CardContent>
        </Card>
        <Card className="border-none shadow-sm bg-white dark:bg-slate-950">
           <CardContent className="p-6 flex items-center gap-4">
              <div className="h-12 w-12 bg-red-50 dark:bg-red-950/30 rounded-2xl flex items-center justify-center">
                 <ShieldAlert className="h-6 w-6 text-red-600" />
              </div>
              <div>
                 <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Active Breaches</div>
                 <div className="text-2xl font-black text-slate-900 dark:text-white">3</div>
                 <div className="text-[10px] font-bold text-red-600 flex items-center gap-1">
                    Across 2 Applications
                 </div>
              </div>
           </CardContent>
        </Card>
      </div>

      <div className="grid gap-6">
        <h2 className="text-lg font-black uppercase tracking-widest text-slate-800 dark:text-slate-200 flex items-center gap-2 px-1">
           <BarChart3 className="w-5 h-5 text-emerald-600" /> Application Policies
        </h2>
        
        {isLoading ? (
          [1,2].map(i => <div key={i} className="h-40 bg-slate-100 dark:bg-slate-900 rounded-3xl animate-pulse" />)
        ) : configs?.map((config) => {
          const app = apps?.find(a => a.app_id === config.app_id);
          return (
            <Card key={config.sla_id} className="overflow-hidden border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition-all group">
              <CardContent className="p-0">
                <div className="flex flex-col md:flex-row">
                   <div className="p-6 flex-1 space-y-4">
                      <div className="flex items-start justify-between">
                         <div className="flex items-center gap-4">
                            <div className="h-12 w-12 bg-slate-100 dark:bg-slate-800 rounded-xl flex items-center justify-center font-black text-slate-600 dark:text-slate-400">
                               {app?.name?.slice(0,2).toUpperCase() || "APP"}
                            </div>
                            <div>
                               <div className="font-black text-slate-900 dark:text-white text-xl leading-tight">
                                  {config.name}
                               </div>
                               <div className="text-xs text-slate-500 font-medium">
                                  Application: {app?.name || "Unknown"}
                               </div>
                            </div>
                         </div>
                         <div className="flex items-center gap-2">
                            <Badge variant="outline" className="bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-400 border-emerald-100 dark:border-emerald-900 font-black text-[10px] py-1">ACTIVE</Badge>
                            <Button variant="ghost" size="icon" className="h-8 w-8 text-slate-400">
                               <Settings className="w-4 h-4" />
                            </Button>
                         </div>
                      </div>

                      <div className="grid grid-cols-4 gap-4">
                         {config.targets.map((target, idx) => (
                           <div key={idx} className="bg-slate-50 dark:bg-slate-900/50 p-3 rounded-xl border border-slate-100 dark:border-slate-800">
                              <div className="text-[9px] font-black uppercase tracking-widest text-slate-400 mb-1">{target.target_type}</div>
                              <div className="text-sm font-bold text-slate-900 dark:text-white">
                                 {target.threshold_minutes ? `${target.threshold_minutes} min` : `${target.min_value}%`}
                              </div>
                           </div>
                         ))}
                         <div className="bg-slate-50 dark:bg-slate-900/50 p-3 rounded-xl border border-slate-100 dark:border-slate-800">
                            <div className="text-[9px] font-black uppercase tracking-widest text-slate-400 mb-1">Channels</div>
                            <div className="flex items-center gap-1.5 pt-0.5">
                               {config.notification_channels.map(c => (
                                 <Bell key={c} className="w-3.5 h-3.5 text-blue-500" />
                               ))}
                            </div>
                         </div>
                      </div>
                   </div>

                   <div className="w-full md:w-[280px] bg-slate-50 dark:bg-slate-900/50 border-l border-slate-200 dark:border-slate-800 p-6 flex flex-col justify-center gap-4">
                      <div className="space-y-1">
                         <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Current Performance</div>
                         <div className="text-3xl font-black text-slate-900 dark:text-white">99.2%</div>
                         <div className="h-1.5 w-full bg-slate-200 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-500 w-[99.2%]" />
                         </div>
                      </div>
                      <Button variant="outline" className="w-full font-bold text-xs uppercase tracking-widest h-9 gap-2">
                         View Analytics <ChevronRight className="w-4 h-4" />
                      </Button>
                   </div>
                </div>
              </CardContent>
            </Card>
          )
        })}
      </div>
    </div>
  );
}
