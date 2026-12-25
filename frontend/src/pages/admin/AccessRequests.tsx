import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { 
  ShieldCheck, Clock, User, Filter, CheckCircle2, XCircle, Search, 
  Calendar, ArrowRight, MessageSquare, ShieldAlert, History
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson } from "@/lib/api";
import { formatDistanceToNow } from "date-fns";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";

interface AccessRequest {
  request_id: string;
  user_id: string;
  username: string;
  requested_scope: {
    connection_id?: string;
    tables: string[];
    applications: string[];
    datasources: string[];
  };
  status: "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";
  reason: string;
  created_at: string;
  expires_at?: string;
}

export default function AccessRequests() {
  const queryClient = useQueryClient();
  const [filterStatus, setFilterStatus] = React.useState<string>("PENDING");

  const { data: requests, isLoading } = useQuery({
    queryKey: ["access_requests", filterStatus],
    queryFn: () => apiGet<AccessRequest[]>(`/access/requests?status=${filterStatus}`),
    staleTime: 30000,
  });

  const reviewMutation = useMutation({
    mutationFn: ({ id, status, comment }: { id: string; status: string; comment?: string }) =>
      apiPostJson(`/access/requests/${id}/review`, { status, admin_comment: comment }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["access_requests"] });
      toast.success("Request processed successfully");
    },
    onError: () => {
      toast.error("Failed to process request");
    }
  });

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-700">
      <div className="flex items-center justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
             <div className="h-8 w-8 bg-indigo-600 rounded-lg flex items-center justify-center shadow-lg shadow-indigo-200 dark:shadow-none">
                <ShieldCheck className="h-5 w-5 text-white" />
             </div>
             <h1 className="text-3xl font-black tracking-tight text-slate-900 dark:text-white">Access Governance</h1>
          </div>
          <p className="text-slate-500 dark:text-slate-400 font-medium">
            Review and manage scoped permission requests from across the platform.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Badge variant="outline" className="bg-white dark:bg-slate-950 font-bold gap-1.5 px-3 py-1 text-xs">
             <History className="w-3.5 h-3.5 text-slate-400" /> Auto-Expiring Grants Active
          </Badge>
          <Button variant="outline" className="font-bold h-10 gap-2">
            <Filter className="w-4 h-4" /> Export Audit Log
          </Button>
        </div>
      </div>

      <div className="flex items-center gap-4 bg-white dark:bg-slate-950 p-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div className="flex-1 relative">
           <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
           <Input placeholder="Search by user or resource..." className="pl-10 border-none shadow-none h-10 font-medium" />
        </div>
        <Select value={filterStatus} onValueChange={setFilterStatus}>
          <SelectTrigger className="w-[180px] h-10 border-slate-200 font-bold text-xs uppercase tracking-wider">
            <SelectValue placeholder="Filter Status" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="PENDING">Pending Requests</SelectItem>
            <SelectItem value="APPROVED">Approved</SelectItem>
            <SelectItem value="REJECTED">Rejected</SelectItem>
            <SelectItem value="EXPIRED">Expired</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="grid gap-4">
        {isLoading ? (
          [1,2,3].map(i => <div key={i} className="h-32 bg-slate-100 dark:bg-slate-900 rounded-2xl animate-pulse" />)
        ) : requests?.length === 0 ? (
          <div className="py-20 flex flex-col items-center text-center space-y-4">
             <div className="h-20 w-20 bg-slate-50 dark:bg-slate-900 rounded-full flex items-center justify-center">
                <ShieldCheck className="h-10 w-10 text-slate-300" />
             </div>
             <div className="space-y-1">
                <h3 className="text-lg font-bold text-slate-900 dark:text-white">No requests found</h3>
                <p className="text-sm text-slate-500">All access boundaries are currently quiet.</p>
             </div>
          </div>
        ) : (
          requests?.map((req) => (
            <Card key={req.request_id} className="overflow-hidden border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition-shadow group">
              <div className={cn(
                 "h-1.5 w-full",
                 req.status === "PENDING" ? "bg-amber-400" : 
                 req.status === "APPROVED" ? "bg-emerald-500" : "bg-slate-300"
              )} />
              <CardContent className="p-0">
                <div className="flex flex-col md:flex-row">
                   <div className="p-6 flex-1 space-y-4">
                      <div className="flex items-start justify-between">
                         <div className="flex items-center gap-3">
                            <div className="h-10 w-10 bg-slate-100 dark:bg-slate-800 rounded-full flex items-center justify-center font-black text-slate-600 dark:text-slate-400">
                               {req.username.slice(0,2).toUpperCase()}
                            </div>
                            <div>
                               <div className="font-black text-slate-900 dark:text-white text-lg leading-tight flex items-center gap-2">
                                  {req.username} 
                                  <Badge variant="secondary" className="text-[10px] h-5 bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-400">USER</Badge>
                               </div>
                               <div className="text-xs text-slate-500 font-medium flex items-center gap-1.5">
                                  <Calendar className="w-3 h-3" /> Requested {formatDistanceToNow(new Date(req.created_at), { addSuffix: true })}
                               </div>
                            </div>
                         </div>
                         <Badge 
                            variant="secondary" 
                            className={cn(
                               "font-black text-[10px] px-2.5 py-1 tracking-widest",
                               req.status === "PENDING" ? "bg-amber-50 text-amber-700" : 
                               req.status === "APPROVED" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"
                            )}
                         >
                            {req.status}
                         </Badge>
                      </div>

                      <div className="grid grid-cols-2 gap-6 pt-2">
                         <div className="space-y-2">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Requested Scopes</label>
                            <div className="space-y-1.5">
                               {req.requested_scope.applications.length > 0 && (
                                  <div className="flex items-center gap-2">
                                     <div className="h-6 w-6 bg-violet-50 dark:bg-violet-950/30 rounded flex items-center justify-center">
                                        <ShieldAlert className="w-3.5 h-3.5 text-violet-600" />
                                     </div>
                                     <span className="text-[11px] font-bold text-slate-700 dark:text-slate-300">
                                        Apps: {req.requested_scope.applications.join(", ")}
                                     </span>
                                  </div>
                               )}
                               {req.requested_scope.connection_id && (
                                  <div className="flex items-center gap-2">
                                     <div className="h-6 w-6 bg-sky-50 dark:bg-sky-950/30 rounded flex items-center justify-center">
                                        <ShieldCheck className="w-3.5 h-3.5 text-sky-600" />
                                     </div>
                                     <span className="text-[11px] font-bold text-slate-700 dark:text-slate-300">
                                        Conn: {req.requested_scope.connection_id}
                                     </span>
                                  </div>
                               )}
                            </div>
                         </div>

                         <div className="space-y-2">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Business Justification</label>
                            <div className="flex gap-2">
                               <MessageSquare className="w-4 h-4 text-slate-300 shrink-0 mt-0.5" />
                               <p className="text-xs font-medium text-slate-600 dark:text-slate-400 italic leading-relaxed">
                                  "{req.reason || "No reason provided."}"
                               </p>
                            </div>
                         </div>
                      </div>
                   </div>

                   {req.status === "PENDING" && (
                     <div className="w-full md:w-[240px] bg-slate-50 dark:bg-slate-900/50 border-l border-slate-200 dark:border-slate-800 p-6 flex flex-col justify-center gap-3">
                        <Button 
                          className="w-full bg-emerald-600 hover:bg-emerald-700 text-white font-black text-xs uppercase tracking-widest gap-2 h-10 shadow-lg shadow-emerald-100 dark:shadow-none"
                          onClick={() => reviewMutation.mutate({ id: req.request_id, status: "APPROVED" })}
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" /> Approve Access
                        </Button>
                        <Button 
                          variant="ghost" 
                          className="w-full text-slate-500 hover:text-red-600 font-bold text-xs uppercase tracking-widest h-10"
                          onClick={() => reviewMutation.mutate({ id: req.request_id, status: "REJECTED" })}
                        >
                          <XCircle className="w-3.5 h-3.5 mr-2" /> Reject
                        </Button>
                        <div className="pt-2 flex items-center justify-center gap-1.5 text-[9px] font-black text-slate-400 uppercase tracking-tighter">
                           <Clock className="w-3 h-3" /> Auto-Expiring: 7 Days
                        </div>
                     </div>
                   )}

                   {req.status === "APPROVED" && (
                     <div className="w-full md:w-[240px] bg-emerald-50/50 dark:bg-emerald-950/10 border-l border-emerald-100 dark:border-emerald-900/30 p-6 flex flex-col justify-center items-center text-center gap-2">
                        <div className="h-10 w-10 bg-emerald-100 dark:bg-emerald-900/40 rounded-full flex items-center justify-center">
                           <UserCheck className="h-5 w-5 text-emerald-600" />
                        </div>
                        <div className="text-[10px] font-black text-emerald-700 dark:text-emerald-400 uppercase tracking-widest">
                           Active Grant
                        </div>
                        <div className="text-[9px] font-medium text-slate-500">
                           Expires: {req.expires_at ? new Date(req.expires_at).toLocaleDateString() : "Never"}
                        </div>
                     </div>
                   )}
                </div>
              </CardContent>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}
