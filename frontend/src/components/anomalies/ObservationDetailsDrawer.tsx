import * as React from "react";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Play, Edit, Trash2, FlaskConical, CheckCircle, AlertTriangle, AlertCircle, XCircle, Clock, ThumbsUp, XCircle as ExcludeIcon, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AnomalyObservation, AnomalyStatus } from "@/lib/api-anomalies";
import { markObservationNormal, excludeObservationFromTraining } from "@/lib/api-anomalies";
import { format } from "date-fns";
import { Button } from "@/components/ui/button";
import { toast } from "@/hooks/use-toast";

interface ObservationDetailsDrawerProps {
  observation: AnomalyObservation | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRefresh?: () => void;
}

const statusColors: Record<AnomalyStatus, string> = {
  OK: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
  WARN: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
  ALERT: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  SUPPRESSED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
  ERROR: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20 border-dashed",
};

export function ObservationDetailsDrawer({ observation, open, onOpenChange, onRefresh }: ObservationDetailsDrawerProps) {
  if (!observation) return null;

  const [detailsOpen, setDetailsOpen] = React.useState(false);
  const [isProcessing, setIsProcessing] = React.useState(false);

  const handleMarkNormal = async () => {
    setIsProcessing(true);
    try {
      await markObservationNormal(observation.observation_id);
      toast({ title: "Updated", description: "Observation marked as normal for training." });
      onRefresh?.();
    } catch (error) {
      toast({ title: "Error", description: "Failed to update observation.", variant: "destructive" });
    } finally {
      setIsProcessing(false);
    }
  };

  const handleExclude = async () => {
    setIsProcessing(true);
    try {
      await excludeObservationFromTraining(observation.observation_id);
      toast({ title: "Updated", description: "Observation excluded from training." });
      onRefresh?.();
    } catch (error) {
      toast({ title: "Error", description: "Failed to update observation.", variant: "destructive" });
    } finally {
      setIsProcessing(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-[480px] sm:w-[540px]">
        <SheetHeader>
          <SheetTitle>Observation Details</SheetTitle>
        </SheetHeader>

        <ScrollArea className="mt-4 h-[calc(100vh-80px)]">
          <div className="space-y-4 pr-4">
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Summary</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Timestamp</span>
                  <span className="text-sm font-medium">{format(new Date(observation.execution_ts), "PPpp")}</span>
                </div>
                <Separator />
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Observed Value</span>
                  <span className="text-sm font-semibold tabular-nums">{observation.observed_value.toFixed(2)}</span>
                </div>
                <Separator />
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Status</span>
                  <Badge variant="outline" className={cn("text-xs", statusColors[observation.status])}>
                    {observation.status}
                  </Badge>
                </div>
                <Separator />
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Threshold Range</span>
                  <span className="text-sm font-medium tabular-nums text-right">
                    {(observation.threshold_low ?? observation.expected_min ?? 0).toFixed(2)} – {(observation.threshold_high ?? observation.expected_max ?? 0).toFixed(2)}
                  </span>
                </div>
                {observation.deviation_pct !== null && observation.deviation_pct !== undefined && (
                  <>
                    <Separator />
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-muted-foreground">Deviation %</span>
                      <span
                        className={cn(
                          "text-sm font-medium tabular-nums",
                          (observation.deviation_pct ?? 0) > 0 && "text-red-600 dark:text-red-400"
                        )}
                      >
                        {(observation.deviation_pct ?? 0) > 0 ? "+" : ""}
                        {(observation.deviation_pct ?? 0).toFixed(1)}%
                      </span>
                    </div>
                  </>
                )}
                {observation.z_score !== null && observation.z_score !== undefined && (
                  <>
                    <Separator />
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-muted-foreground">Z-Score</span>
                      <span className="text-sm font-medium tabular-nums">{(observation.z_score ?? 0).toFixed(2)}</span>
                    </div>
                  </>
                )}
                <Separator />
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Duration</span>
                  <span className="text-sm font-medium tabular-nums">{observation.execution_duration_ms ?? 0}ms</span>
                </div>
                <Separator />
                <div className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Training Status</span>
                  <div className="flex items-center gap-1.5">
                    {observation.is_in_training_set ? (
                      <Badge variant="outline" className="text-[10px] bg-green-500/5 text-green-600 border-green-500/20">Included</Badge>
                    ) : (
                      <Badge variant="outline" className="text-[10px] bg-slate-500/5 text-slate-600 border-slate-500/20">Excluded</Badge>
                    )}
                    {observation.user_feedback && (
                      <Badge variant="secondary" className="text-[10px]">{observation.user_feedback.replace("_", " ")}</Badge>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>

            {observation.status === "ERROR" && (
              <Card className="border-red-500/50 bg-red-50 dark:bg-red-950/20">
                <CardHeader className="pb-2">
                  <div className="flex items-center gap-2">
                    <XCircle className="h-4 w-4 text-red-600 dark:text-red-400" />
                    <CardTitle className="text-sm font-semibold text-red-700 dark:text-red-400">Execution Error</CardTitle>
                  </div>
                </CardHeader>
                <CardContent className="space-y-2">
                  <p className="text-sm text-red-800 dark:text-red-300 font-medium">
                    {observation.reason_code}
                  </p>
                  {(observation.details_json as any)?.error && (
                    <div className="rounded border border-red-200 bg-white/50 dark:bg-black/20 p-3">
                      <pre className="text-xs font-mono text-red-900 dark:text-red-200 whitespace-pre-wrap break-words leading-relaxed">
                        {(observation.details_json as any).error}
                      </pre>
                    </div>
                  )}
                  <p className="text-xs text-red-600/80 dark:text-red-400/80 italic">
                    Refer to the SQL query configuration to troubleshoot this error.
                  </p>
                </CardContent>
              </Card>
            )}

            {(observation.status === "ALERT" || observation.status === "WARN") && (
              <div className="flex gap-2">
                <Button
                  className="flex-1"
                  variant="outline"
                  size="sm"
                  onClick={handleMarkNormal}
                  disabled={isProcessing || observation.user_feedback === "MARKED_NORMAL"}
                >
                  <ThumbsUp className="h-4 w-4 mr-2" />
                  Mark as Normal
                </Button>
                <Button
                  className="flex-1"
                  variant="outline"
                  size="sm"
                  onClick={handleExclude}
                  disabled={isProcessing || observation.user_feedback === "EXCLUDED"}
                >
                  <ExcludeIcon className="h-4 w-4 mr-2" />
                  Exclude from Training
                </Button>
              </div>
            )}

            {observation.recommendation_text && (
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-sm">Recommendation</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className="text-sm">{observation.recommendation_text}</p>
                  <div className="mt-2 text-xs text-muted-foreground">
                    <span className="font-medium">Reason Code:</span> {observation.reason_code}
                  </div>
                </CardContent>
              </Card>
            )}

            {Object.keys(observation.details_json || {}).length > 0 && (
              <Card>
                <Collapsible open={detailsOpen} onOpenChange={setDetailsOpen}>
                  <CollapsibleTrigger asChild>
                    <CardHeader className="pb-3 cursor-pointer hover:bg-muted/50 transition-colors">
                      <div className="flex items-center justify-between">
                        <CardTitle className="text-sm">Details (JSON)</CardTitle>
                        <ChevronDown className={cn("h-4 w-4 transition-transform", detailsOpen && "rotate-180")} />
                      </div>
                    </CardHeader>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <CardContent>
                      <ScrollArea className="h-[200px] w-full rounded-md border bg-muted/30 p-3">
                        <pre className="text-xs font-mono whitespace-pre-wrap break-words">
                          {JSON.stringify(observation.details_json, null, 2)}
                        </pre>
                      </ScrollArea>
                    </CardContent>
                  </CollapsibleContent>
                </Collapsible>
              </Card>
            )}
          </div>
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}
