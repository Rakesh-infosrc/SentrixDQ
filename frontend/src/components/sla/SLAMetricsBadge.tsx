import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Target, TrendingUp, TrendingDown, Clock } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";

interface SLAMetrics {
  app_id: string;
  avg_ttr_minutes: float;
  sla_compliance_rate: float;
  breach_count_last_30d: int;
}

export function SLAMetricsBadge({ appId }: { appId: string }) {
  const { data: metrics, isLoading } = useQuery({
    queryKey: ["sla_metrics", appId],
    queryFn: () => apiGet<SLAMetrics>(`/sla/metrics/${appId}`),
  });

  if (isLoading || !metrics) return null;

  const isCompliant = metrics.sla_compliance_rate >= 95;

  return (
    <HoverCard openDelay={200}>
      <HoverCardTrigger asChild>
        <Badge 
          variant="outline" 
          className={isCompliant 
            ? "bg-emerald-50 text-emerald-700 border-emerald-100 cursor-help" 
            : "bg-red-50 text-red-700 border-red-100 cursor-help"
          }
        >
          <Target className="w-3 h-3 mr-1.5" />
          SLA: {metrics.sla_compliance_rate.toFixed(1)}%
        </Badge>
      </HoverCardTrigger>
      <HoverCardContent className="w-64 p-4 space-y-3 shadow-2xl border-none">
        <div className="flex items-center justify-between">
           <div className="text-[10px] font-black uppercase tracking-widest text-slate-400">Operational Health</div>
           <Target className="w-4 h-4 text-slate-300" />
        </div>
        
        <div className="space-y-3 pt-1">
           <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-500">Compliance Rate</span>
              <span className={`text-sm font-black ${isCompliant ? 'text-emerald-600' : 'text-red-600'}`}>
                 {metrics.sla_compliance_rate.toFixed(1)}%
              </span>
           </div>
           
           <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-500">Avg. TTR</span>
              <div className="flex items-center gap-1.5">
                 <Clock className="w-3.5 h-3.5 text-slate-400" />
                 <span className="text-sm font-black text-slate-900 dark:text-white">
                    {(metrics.avg_ttr_minutes / 60).toFixed(1)}h
                 </span>
              </div>
           </div>

           <div className="pt-2 border-t border-slate-100 dark:border-slate-800">
              <div className="flex items-center justify-between">
                 <span className="text-xs font-medium text-slate-500">30d Breaches</span>
                 <Badge variant="secondary" className="h-5 text-[10px] font-black bg-slate-100">
                    {metrics.breach_count_last_30d}
                 </Badge>
              </div>
           </div>
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}
