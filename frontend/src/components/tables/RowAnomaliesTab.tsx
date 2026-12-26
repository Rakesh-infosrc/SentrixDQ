import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { toast } from "@/hooks/use-toast";
import { apiPostJson } from "@/lib/api";
import { Activity, Loader2, Sparkles } from "lucide-react";

type AnomalyDetectResp = {
  total_rows_scored: number;
  anomalies_found: number;
  anomaly_rate_pct: number;
  features_used: string[];
  baseline_by: string[];
  baseline_over_time?: string | null;
  threshold_score: number;
  feature_importance: Array<{ feature: string; importance_pct: number }>;
  anomalous_rows: Array<{
    row_index: number;
    anomaly_score: number;
    sigma_distance: number;
    primary_driver: string;
    feature_contributions_pct: Record<string, number>;
    values: Record<string, unknown>;
  }>;
  note?: string;
};

export function RowAnomaliesTab({
  datasource,
  tableName,
  connectionId,
  columns,
}: {
  datasource: string;
  tableName: string;
  connectionId: string | null;
  columns: string[];
}) {
  const [baselineCol, setBaselineCol] = React.useState<string>("__none__");
  const [timeCol, setTimeCol] = React.useState<string>("__none__");
  const [thresholdPct, setThresholdPct] = React.useState<number>(95);
  const [result, setResult] = React.useState<AnomalyDetectResp | null>(null);

  const detectMut = useMutation({
    mutationFn: () =>
      apiPostJson<AnomalyDetectResp>(
        `/tables/${encodeURIComponent(datasource)}/${encodeURIComponent(tableName)}/anomalies/detect`,
        {
          connection_id: connectionId ?? undefined,
          baseline_by: baselineCol !== "__none__" ? [baselineCol] : undefined,
          baseline_over_time: timeCol !== "__none__" ? timeCol : undefined,
          threshold_pct: thresholdPct,
          sample_limit: 5000,
        },
      ),
    onSuccess: (res) => {
      setResult(res);
      toast({
        title: "Anomaly Detection Completed",
        description: `Scored ${res.total_rows_scored.toLocaleString()} rows; flagged ${res.anomalies_found} anomalies.`,
      });
    },
    onError: (e: unknown) => toast({ title: "Anomaly detection failed", description: String(e), variant: "destructive" }),
  });

  return (
    <div className="space-y-4">
      <Card className="shadow-none">
        <CardHeader className="pb-2">
          <CardTitle className="text-sm flex items-center gap-2">
            <Activity className="h-4 w-4 text-indigo-600" />
            Grouped & Time-Trend Row Anomaly Detection
          </CardTitle>
          <p className="text-xs text-muted-foreground">
            Scores multivariate numeric telemetry against per-entity baselines (<code>baseline_by</code>, e.g.{" "}
            <code>hardware_id</code>) and temporal trend residuals with per-feature attribution.
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 items-end">
            <div>
              <Label className="text-xs">Group Baseline (<code>baseline_by</code>)</Label>
              <Select value={baselineCol} onValueChange={setBaselineCol}>
                <SelectTrigger className="mt-1 h-9 rounded-xl text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__none__">Whole Table (No Grouping)</SelectItem>
                  {columns.map((c) => (
                    <SelectItem key={c} value={c}>{c}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Time Axis (<code>baseline_over_time</code>)</Label>
              <Select value={timeCol} onValueChange={setTimeCol}>
                <SelectTrigger className="mt-1 h-9 rounded-xl text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__none__">None (Static Distribution)</SelectItem>
                  {columns.map((c) => (
                    <SelectItem key={c} value={c}>{c}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Cutoff Percentile (50–99.9)</Label>
              <Input
                type="number"
                min={50}
                max={99.9}
                step={0.5}
                value={thresholdPct}
                onChange={(e) => setThresholdPct(Number(e.target.value))}
                className="mt-1 h-9 rounded-xl text-xs"
              />
            </div>
          </div>
          <div className="flex justify-end">
            <Button onClick={() => detectMut.mutate()} disabled={detectMut.isPending} className="h-9 rounded-full bg-slate-900 text-white hover:bg-slate-800 px-5 whitespace-nowrap shrink-0">
              {detectMut.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Sparkles className="mr-2 h-4 w-4 text-sky-300" />}
              Detect Row Anomalies
            </Button>
          </div>

          {result && (
            <div className="space-y-3 pt-2 border-t">
              {result.note && <div className="text-xs text-amber-700">{result.note}</div>}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="rounded-md border p-2.5 bg-muted/20">
                  <div className="text-[11px] text-muted-foreground">Rows Scored</div>
                  <div className="text-lg font-bold">{result.total_rows_scored.toLocaleString()}</div>
                </div>
                <div className="rounded-md border p-2.5 bg-rose-50/50 dark:bg-rose-950/20">
                  <div className="text-[11px] text-muted-foreground">Anomalies Flagged</div>
                  <div className="text-lg font-bold text-rose-700 dark:text-rose-400">
                    {result.anomalies_found} ({result.anomaly_rate_pct}%)
                  </div>
                </div>
                <div className="rounded-md border p-2.5 bg-muted/20">
                  <div className="text-[11px] text-muted-foreground">Cutoff Score</div>
                  <div className="text-lg font-bold">{result.threshold_score}</div>
                </div>
                <div className="rounded-md border p-2.5 bg-muted/20">
                  <div className="text-[11px] text-muted-foreground">Features Analyzed</div>
                  <div className="text-xs font-medium mt-1 truncate">{result.features_used.join(", ") || "—"}</div>
                </div>
              </div>

              {result.feature_importance.length > 0 && (
                <div className="flex flex-wrap gap-2 items-center text-xs">
                  <span className="font-semibold text-muted-foreground">Feature Drivers:</span>
                  {result.feature_importance.slice(0, 6).map((fi) => (
                    <Badge key={fi.feature} variant="secondary">
                      {fi.feature}: {fi.importance_pct}%
                    </Badge>
                  ))}
                </div>
              )}

              {result.anomalous_rows.length > 0 && (
                <div className="divide-y rounded-md border max-h-72 overflow-y-auto">
                  {result.anomalous_rows.map((row) => (
                    <div key={row.row_index} className="p-2.5 text-xs space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Badge variant="destructive">Score {row.anomaly_score}</Badge>
                          <span className="font-semibold">Row #{row.row_index}</span>
                          <span className="text-muted-foreground">Driver: {row.primary_driver} ({row.sigma_distance}σ)</span>
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {Object.entries(row.feature_contributions_pct).slice(0, 3).map(([k, pct]) => (
                            <Badge key={k} variant="outline" className="text-[10px]">{k}: {pct}%</Badge>
                          ))}
                        </div>
                      </div>
                      <div className="text-[11px] text-muted-foreground font-mono truncate">
                        {JSON.stringify(row.values)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
