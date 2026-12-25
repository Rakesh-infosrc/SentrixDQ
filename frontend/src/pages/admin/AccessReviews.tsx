import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { 
  ShieldCheck, Clock, User, Filter, CheckCircle2, XCircle, Search, 
  Calendar, ArrowRight, MessageSquare, ShieldAlert, History, Trash2,
  AlertTriangle
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPostJson } from "@/lib/api";
import { formatDistanceToNow } from "date-fns";
import { toast } from "sonner";
import { cn } from "@/lib/utils";

interface AccessReview {
  grant: {
    grant_id: string;
    user_id: string;
    granted_by: string;
    scope: any;
    expires_at: string;
    created_at: string;
  };
  user: {
    username: string;
    user_id: string;
  };
}

export default function AccessReviews() {
  const queryClient = useQueryClient();

  const { data: reviews, isLoading } = useQuery({
    queryKey: ["access_reviews"],
    queryFn: () => apiGet<AccessReview[]>("/access/reviews"),
  });

  const revokeMutation = useMutation({
    mutationFn: (grantIds: string[]) => apiPostJson("/access/reviews/revoke", { grant_ids: grantIds }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["access_reviews"] });
      toast.success("Grants revoked successfully");
    }
  });

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-700">
      <div className="flex items-center justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
             <div className="h-8 w-8 bg-amber-500 rounded-lg flex items-center justify-center shadow-lg shadow-amber-200 dark:shadow-none">
                <ShieldAlert className="h-5 w-5 text-white" />
             </div>
             <h1 className="text-3xl font-black tracking-tight text-slate-900 dark:text-white">Access Certification</h1>
          </div>
          <p className="text-slate-500 dark:text-slate-400 font-medium">
            Perform periodic reviews and bulk revocation of temporary platform access.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Button 
            variant="destructive" 
            className="font-black text-xs uppercase tracking-widest h-10 gap-2"
            disabled={!reviews?.length}
            onClick={() => {
               if (reviews) revokeMutation.mutate(reviews.map(r => r.grant.grant_id))
            }}
          >
            <Trash2 className="w-4 h-4" /> Bulk Revoke All
          </Button>
        </div>
      </div>

      <div className="grid gap-4">
        {isLoading ? (
          [1,2,3].map(i => <div key={i} className="h-24 bg-slate-100 dark:bg-slate-900 rounded-2xl animate-pulse" />)
        ) : reviews?.length === 0 ? (
          <div className="py-20 flex flex-col items-center text-center space-y-4">
             <div className="h-20 w-20 bg-emerald-50 dark:bg-emerald-900/20 rounded-full flex items-center justify-center">
                <CheckCircle2 className="h-10 w-10 text-emerald-500" />
             </div>
             <div className="space-y-1">
                <h3 className="text-lg font-bold text-slate-900 dark:text-white">Clean Slate</h3>
                <p className="text-sm text-slate-500">No active temporary grants require review at this time.</p>
             </div>
          </div>
        ) : (
          reviews?.map((review) => (
            <Card key={review.grant.grant_id} className="overflow-hidden border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition-all group">
              <CardContent className="p-0">
                <div className="flex items-center p-6">
                   <div className="flex-1 flex items-center gap-6">
                      <div className="h-12 w-12 bg-slate-100 dark:bg-slate-800 rounded-full flex items-center justify-center font-black text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                         {review.user.username.slice(0,2).toUpperCase()}
                      </div>
                      
                      <div className="grid grid-cols-3 gap-12 flex-1">
                         <div className="space-y-1">
                            <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">User & Authenticator</div>
                            <div className="font-bold text-slate-900 dark:text-white leading-tight">
                               {review.user.username}
                            </div>
                            <div className="text-[10px] text-slate-500 font-medium flex items-center gap-1.5">
                               By: {review.grant.granted_by}
                            </div>
                         </div>

                         <div className="space-y-1">
                            <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Resources Granted</div>
                            <div className="flex flex-wrap gap-1.5 pt-1">
                               {review.grant.scope.connections?.map((c: string) => (
                                 <Badge key={c} variant="secondary" className="text-[9px] h-5 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-400">{c}</Badge>
                               ))}
                               {review.grant.scope.applications?.map((a: string) => (
                                 <Badge key={a} variant="secondary" className="text-[9px] h-5 bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-400">{a}</Badge>
                               ))}
                            </div>
                         </div>

                         <div className="space-y-1">
                            <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Expiration Status</div>
                            <div className="flex items-center gap-2 pt-1">
                               <Clock className="w-3.5 h-3.5 text-amber-500" />
                               <span className="text-xs font-bold text-slate-700 dark:text-slate-300">
                                  {formatDistanceToNow(new Date(review.grant.expires_at), { addSuffix: true })}
                               </span>
                            </div>
                         </div>
                      </div>
                   </div>

                   <div className="flex items-center gap-3">
                      <Button 
                        variant="ghost" 
                        size="icon" 
                        className="h-10 w-10 text-red-600 hover:bg-red-50"
                        onClick={() => revokeMutation.mutate([review.grant.grant_id])}
                      >
                         <XCircle className="w-5 h-5" />
                      </Button>
                   </div>
                </div>
              </CardContent>
            </Card>
          ))
        )}
      </div>

      <div className="bg-blue-50 dark:bg-blue-950/20 border border-blue-100 dark:border-blue-900/30 rounded-2xl p-6 flex items-start gap-4">
         <div className="h-10 w-10 bg-blue-100 dark:bg-blue-900/40 rounded-full flex items-center justify-center shrink-0">
            <AlertTriangle className="h-5 w-5 text-blue-600" />
         </div>
         <div className="space-y-1">
            <h4 className="font-bold text-blue-900 dark:text-blue-300">Enterprise Compliance Note</h4>
            <p className="text-xs text-blue-700/80 dark:text-blue-400/80 leading-relaxed max-w-3xl">
               In order to maintain compliance with SOC2 and ISO 27001, administrators must perform a formal access certification review every 30 days. 
               The list above represents all active temporary permissions that have not yet reached their auto-expiration date.
            </p>
         </div>
      </div>
    </div>
  );
}
