import * as React from "react";
import { 
  ShieldCheck, ShieldAlert, Clock, User, Info, 
  ChevronRight, ArrowRight, HelpCircle, AlertCircle
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import { apiGet } from "@/lib/api";
import { useQuery } from "@tanstack/react-query";
import { cn } from "@/lib/utils";

interface AccessExplanation {
  user_id: string;
  username: string;
  role: string;
  direct_scopes: any;
  team_scopes: any[];
  granted_scopes: any[];
}

export function AccessDetailsPanel({ resourceType, resourceId }: { resourceType: string, resourceId: string }) {
  const { data: explanation, isLoading } = useQuery({
    queryKey: ["access_explain"],
    queryFn: () => apiGet<AccessExplanation>("/access/explain"),
    staleTime: 60000,
  });

  if (isLoading || !explanation) return null;

  // Determine source of access (naive for v1)
  const isDirect = explanation.direct_scopes.connections.includes("*") || 
                   explanation.direct_scopes.connections.includes(resourceId);
  
  const fromTeam = explanation.team_scopes.find(t => 
    t.connections.includes("*") || t.connections.includes(resourceId)
  );

  const fromGrant = explanation.granted_scopes.find(g => 
    g.scope.connections?.includes(resourceId) || g.scope.connection_id === resourceId
  );

  return (
    <HoverCard openDelay={200}>
      <HoverCardTrigger asChild>
        <div className="flex items-center gap-1.5 cursor-help hover:opacity-80 transition-opacity">
           <Badge variant="outline" className="h-5 text-[9px] font-black uppercase tracking-widest bg-emerald-50 text-emerald-700 border-emerald-100 dark:bg-emerald-950 dark:text-emerald-400 dark:border-emerald-900">
              <ShieldCheck className="w-2.5 h-2.5 mr-1" /> Access Active
           </Badge>
           <HelpCircle className="w-3 h-3 text-slate-400" />
        </div>
      </HoverCardTrigger>
      <HoverCardContent className="w-80 p-0 overflow-hidden border-none shadow-2xl">
        <div className="bg-slate-900 p-4 text-white">
           <div className="flex items-center justify-between mb-1">
              <h4 className="text-xs font-black uppercase tracking-widest text-slate-400">Access Transparency</h4>
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
           </div>
           <p className="text-[11px] font-medium text-slate-300">
              Detailed lineage for your authorized access to this resource.
           </p>
        </div>

        <div className="p-4 space-y-4 bg-white dark:bg-slate-950">
           {/* Direct Access */}
           <div className={cn(
             "p-3 rounded-xl border transition-colors",
             isDirect ? "bg-blue-50/50 border-blue-100 dark:bg-blue-950/10 dark:border-blue-900/30" : "bg-slate-50 opacity-50 border-slate-100 dark:bg-slate-900/50 dark:border-slate-800"
           )}>
              <div className="flex items-center justify-between mb-1.5">
                 <div className="flex items-center gap-2">
                    <User className={cn("w-3.5 h-3.5", isDirect ? "text-blue-600" : "text-slate-400")} />
                    <span className={cn("text-[10px] font-black uppercase tracking-widest", isDirect ? "text-blue-900 dark:text-blue-300" : "text-slate-500")}>Direct Assignment</span>
                 </div>
                 {isDirect && <Badge className="h-4 text-[8px] bg-blue-600">Active</Badge>}
              </div>
              <p className="text-[10px] font-medium text-slate-500 italic">
                 Granted directly to your user profile by an Administrator.
              </p>
           </div>

           {/* Team Access */}
           <div className={cn(
             "p-3 rounded-xl border transition-colors",
             fromTeam ? "bg-indigo-50/50 border-indigo-100 dark:bg-indigo-950/10 dark:border-indigo-900/30" : "bg-slate-50 opacity-50 border-slate-100 dark:bg-slate-900/50 dark:border-slate-800"
           )}>
              <div className="flex items-center justify-between mb-1.5">
                 <div className="flex items-center gap-2">
                    <Info className={cn("w-3.5 h-3.5", fromTeam ? "text-indigo-600" : "text-slate-400")} />
                    <span className={cn("text-[10px] font-black uppercase tracking-widest", fromTeam ? "text-indigo-900 dark:text-indigo-300" : "text-slate-500")}>Team Inheritance</span>
                 </div>
                 {fromTeam && <Badge className="h-4 text-[8px] bg-indigo-600">Via {fromTeam.team_name}</Badge>}
              </div>
              <p className="text-[10px] font-medium text-slate-500 italic">
                 Inherited through your membership in the **{fromTeam?.team_name || "authorized"}** team.
              </p>
           </div>

           {/* Temporary Access */}
           <div className={cn(
             "p-3 rounded-xl border transition-colors",
             fromGrant ? "bg-amber-50/50 border-amber-100 dark:bg-amber-950/10 dark:border-amber-900/30" : "bg-slate-50 opacity-50 border-slate-100 dark:bg-slate-900/50 dark:border-slate-800"
           )}>
              <div className="flex items-center justify-between mb-1.5">
                 <div className="flex items-center gap-2">
                    <Clock className={cn("w-3.5 h-3.5", fromGrant ? "text-amber-600" : "text-slate-400")} />
                    <span className={cn("text-[10px] font-black uppercase tracking-widest", fromGrant ? "text-amber-900 dark:text-amber-300" : "text-slate-500")}>Temporary Grant</span>
                 </div>
                 {fromGrant && <Badge className="h-4 text-[8px] bg-amber-600">Expires soon</Badge>}
              </div>
              <p className="text-[10px] font-medium text-slate-500 italic">
                 Break-glass or requested access approved by an Admin.
              </p>
           </div>
        </div>

        <div className="bg-slate-50 dark:bg-slate-900/80 px-4 py-2 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
           <span className="text-[9px] font-black text-slate-400 uppercase tracking-tighter">Auth Engine v2.5</span>
           <AlertCircle className="w-3 h-3 text-slate-300" />
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}
