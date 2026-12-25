import * as React from "react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Separator } from "@/components/ui/separator";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import * as z from "zod";
import { toast } from "@/hooks/use-toast";
import { useQuery } from "@tanstack/react-query";
import { FlaskConical, Loader2, Cpu, Activity, Calendar, BarChart3 } from "lucide-react";
import type { AnomalyRuleCreate, AnomalyRuleUpdate, AnomalyRule, AnomalyTestResult, DatasourceType } from "@/lib/api-anomalies";
import { testAnomalyRule, testUnsavedAnomalyRule } from "@/lib/api-anomalies";
import { SqlAutocompleteEditor } from "@/components/rules/SqlAutocompleteEditor";
import { apiGet } from "@/lib/api";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { cn } from "@/lib/utils";

const anomalyRuleSchema = z.object({
  table_name: z.string().min(1, "Table name is required"),
  datasource: z.enum(["databricks", "snowflake", "bigquery"]),
  connection_id: z.string().min(1, "Connection is required"),
  schedule: z.object({
    frequency: z.enum(["every5min", "every15min", "every30min", "hourly", "daily", "custom"]),
    time: z.string().nullable().optional(),
    cron: z.string().nullable().optional(),
  }),
  sql: z.string().min(1, "SQL query is required"),
  metric_name: z.string().min(1, "Metric name is required"),

  // New AUTO Threshold fields
  threshold_mode: z.enum(["AUTO", "MANUAL"]).default("AUTO"),
  manual_min: z.number().nullable().optional(),
  manual_max: z.number().nullable().optional(),
  training_window_days: z.number().int().min(1).default(30),
  min_required_points: z.number().int().min(1).default(14),
  sensitivity: z.enum(["LOW", "MEDIUM", "HIGH"]).default("MEDIUM"),
  exclude_anomalies_by_default: z.boolean().default(true),
  allow_mark_as_normal: z.boolean().default(true),

  expected_min: z.number().optional(),
  expected_max: z.number().optional(),
  soft_margin_pct: z.number().min(0).max(100).default(2), // UI percentage 0-100
  min_history_days: z.number().int().min(1).default(7),
  day_of_week_baseline: z.boolean().default(true),
  enable_recommendations: z.boolean().default(true),
  enabled: z.boolean().default(true),
  alert_channels: z.record(z.string()).default({}),
  meta: z.record(z.string()).default({}),
}).refine((data) => {
  if (data.threshold_mode === "MANUAL") {
    if (data.manual_min === undefined || data.manual_min === null) return false;
    if (data.manual_max === undefined || data.manual_max === null) return false;
    return data.manual_min < data.manual_max;
  }
  return true;
}, {
  message: "Manual min must be less than manual max",
  path: ["manual_max"],
});

import { useAuth } from "@/contexts/AuthContext";
import { isConnectionAllowed } from "@/lib/auth-utils";

type AnomalyRuleFormData = z.infer<typeof anomalyRuleSchema>;

interface AnomalyRuleEditorModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "create" | "edit";
  rule?: AnomalyRule | null;
  onSave: (data: AnomalyRuleCreate | AnomalyRuleUpdate) => Promise<void>;
}

export function AnomalyRuleEditorModal({ open, onOpenChange, mode, rule, onSave }: AnomalyRuleEditorModalProps) {
  const [isTesting, setIsTesting] = React.useState(false);
  const [testResult, setTestResult] = React.useState<AnomalyTestResult | null>(null);
  const { user, isSuperAdmin } = useAuth();

  const form = useForm<AnomalyRuleFormData>({
    resolver: zodResolver(anomalyRuleSchema),
    mode: "onChange",
    defaultValues: rule
      ? {
        table_name: rule.table_name,
        datasource: rule.datasource,
        connection_id: rule.connection_id || "",
        schedule: rule.schedule,
        sql: rule.sql,
        metric_name: rule.metric_name,
        threshold_mode: rule.threshold_mode,
        manual_min: rule.manual_min,
        manual_max: rule.manual_max,
        training_window_days: rule.training_window_days,
        min_required_points: rule.min_required_points,
        sensitivity: rule.sensitivity,
        exclude_anomalies_by_default: rule.exclude_anomalies_by_default,
        allow_mark_as_normal: rule.allow_mark_as_normal,
        expected_min: rule.expected_min,
        expected_max: rule.expected_max,
        soft_margin_pct: (rule.soft_margin_pct || 0) * 100,
        min_history_days: rule.min_history_days,
        day_of_week_baseline: rule.day_of_week_baseline,
        enable_recommendations: rule.enable_recommendations,
        enabled: rule.enabled,
        alert_channels: rule.alert_channels,
        meta: rule.meta,
      }
      : {
        table_name: "",
        datasource: "snowflake",
        connection_id: "",
        schedule: { frequency: "daily", time: "00:00", cron: null },
        sql: "",
        metric_name: "",
        threshold_mode: "AUTO",
        manual_min: null,
        manual_max: null,
        training_window_days: 30,
        min_required_points: 14,
        sensitivity: "MEDIUM",
        exclude_anomalies_by_default: true,
        allow_mark_as_normal: true,
        expected_min: 0,
        expected_max: 100,
        soft_margin_pct: 2, // 2% default
        min_history_days: 7,
        day_of_week_baseline: true,
        enable_recommendations: true,
        enabled: true,
        alert_channels: {},
        meta: {},
      },
  });

  const datasource = form.watch("datasource");
  const connectionId = form.watch("connection_id");

  // Fetch connections for the selected datasource
  const { connections } = useConnectionContext();
  const filteredConnections = React.useMemo(() => {
    return connections.filter(c => {
      const dsMatch = (c.datasource || "").toLowerCase() === (datasource || "").toLowerCase();
      if (!dsMatch) return false;
      return isConnectionAllowed(
        {
          allowedDatasources: user?.allowedDatasources || [],
          allowedConnections: user?.allowedConnections || [],
          allowedTables: user?.allowedTables || [],
        },
        c.datasource || "",
        c.connection_name,
        c.id,
        isSuperAdmin,
      );
    });
  }, [connections, datasource, user, isSuperAdmin]);

  React.useEffect(() => {
    if (open && rule) {
      form.reset({
        table_name: rule.table_name,
        datasource: rule.datasource,
        connection_id: rule.connection_id || "",
        schedule: rule.schedule,
        sql: rule.sql,
        metric_name: rule.metric_name,

        threshold_mode: rule.threshold_mode || "AUTO",
        manual_min: rule.manual_min,
        manual_max: rule.manual_max,
        training_window_days: rule.training_window_days || 30,
        min_required_points: rule.min_required_points || 14,
        sensitivity: rule.sensitivity || "MEDIUM",
        exclude_anomalies_by_default: rule.exclude_anomalies_by_default ?? true,
        allow_mark_as_normal: rule.allow_mark_as_normal ?? true,

        expected_min: rule.expected_min,
        expected_max: rule.expected_max,
        soft_margin_pct: (rule.soft_margin_pct || 0) * 100,
        min_history_days: rule.min_history_days,
        day_of_week_baseline: rule.day_of_week_baseline,
        enable_recommendations: rule.enable_recommendations,
        enabled: rule.enabled,
        alert_channels: rule.alert_channels,
        meta: rule.meta,
      });
    } else if (open && mode === "create") {
      form.reset({
        table_name: "",
        datasource: "snowflake",
        connection_id: "",
        schedule: { frequency: "daily", time: "00:00", cron: null },
        sql: "",
        metric_name: "",

        threshold_mode: "AUTO",
        manual_min: null,
        manual_max: null,
        training_window_days: 30,
        min_required_points: 14,
        sensitivity: "MEDIUM",
        exclude_anomalies_by_default: true,
        allow_mark_as_normal: true,

        expected_min: 0,
        expected_max: 100,
        soft_margin_pct: 0.02,
        min_history_days: 7,
        day_of_week_baseline: true,
        enable_recommendations: true,
        enabled: true,
        alert_channels: {},
        meta: {},
      });
    }
    setTestResult(null);
  }, [open, rule, mode, form]);

  // Sync table_name with metric_name (backend still requires table_name)
  const metricName = form.watch("metric_name");
  React.useEffect(() => {
    form.setValue("table_name", metricName || "custom_query");
  }, [metricName, form]);

  // Available columns state (keeping for future if we add SQL-based detection)
  const [availableColumns] = React.useState<string[]>([]);


  const handleTest = async () => {
    const values = form.getValues();
    if (!values.sql.trim()) {
      toast({ title: "Error", description: "SQL query is required for testing", variant: "destructive" });
      return;
    }
    if (!values.connection_id) {
      toast({ title: "Error", description: "Connection is required for testing", variant: "destructive" });
      return;
    }

    setIsTesting(true);
    try {
      let result;
      if (mode === "edit" && rule) {
        result = await testAnomalyRule(rule.anomaly_rule_id, rule.datasource, values.connection_id);
      } else {
        // Use the new test-unsaved endpoint for creation mode
        const payload = {
          ...values,
          datasource: values.datasource as any,
          schedule: values.schedule as any,
        } as AnomalyRuleCreate;
        result = await testUnsavedAnomalyRule(payload, values.connection_id);
      }
      setTestResult(result);
      toast({
        title: "Test completed",
        description: `Observed value: ${result.observed_value.toFixed(2)}, Status: ${result.status}`,
      });
    } catch (error) {
      toast({
        title: "Test failed",
        description: error instanceof Error ? error.message : "Unknown error",
        variant: "destructive",
      });
    } finally {
      setIsTesting(false);
    }
  };

  const handleSubmit = async (data: AnomalyRuleFormData) => {
    try {
      // Convert UI percentage back to fraction for backend (0-100 -> 0-1)
      const payload = {
        ...data,
        soft_margin_pct: (data.soft_margin_pct || 0) / 100,
      };
      await onSave(payload as any);
      onOpenChange(false);
      form.reset();
      setTestResult(null);
    } catch (error) {
      // Error handling is done in parent
    }
  };

  const scheduleFrequency = form.watch("schedule.frequency");
  const isFormValid = form.formState.isValid;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl h-[90vh] max-h-[90vh] flex flex-col overflow-hidden p-0 rounded-xl border-none shadow-2xl">
        <DialogHeader className="flex-shrink-0 px-8 pt-8 pb-6 bg-gradient-to-br from-primary/5 via-background to-background">
          <DialogTitle className="text-2xl font-bold flex items-center gap-2">
            <Activity className="h-6 w-6 text-primary animate-pulse" />
            {mode === "create" ? "Add Anomaly Intelligence" : "Configure Intelligence Engine"}
          </DialogTitle>
          <DialogDescription className="text-base">
            Powering <b>Enterprise Observability</b> with Multi-Model Ensemble detection and dynamic thresholds.
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 min-h-0 overflow-hidden">
          <form id="anomaly-rule-form" onSubmit={form.handleSubmit(handleSubmit)} className="h-full flex flex-col">
            <ScrollArea className="flex-1 w-full">
              <div className="px-8 py-4 space-y-8">
                {/* 1. Identification Layer */}
                <div className="space-y-4">
                  <div className="flex items-center gap-2 text-sm font-semibold text-muted-foreground uppercase tracking-wider">
                    <BarChart3 className="h-4 w-4" />
                    Metric Discovery
                  </div>
                  <div className="grid grid-cols-2 gap-6 bg-card border rounded-xl p-5 shadow-sm">
                    {/* Datasource */}
                    <div className="space-y-2">
                      <Label htmlFor="datasource" className="text-sm font-medium">Data Warehouse Source</Label>
                      <Select
                        value={datasource}
                        onValueChange={(v) => {
                          form.setValue("datasource", v as any);
                          form.setValue("connection_id", "");
                        }}
                      >
                        <SelectTrigger id="datasource" className="h-11">
                          <SelectValue placeholder="Select warehouse" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="snowflake">Snowflake</SelectItem>
                          <SelectItem value="databricks">Databricks</SelectItem>
                          <SelectItem value="bigquery">BigQuery</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    {/* Connection */}
                    <div className="space-y-2">
                      <Label htmlFor="connection" className="text-sm font-medium">Warehouse Target</Label>
                      <Select
                        value={connectionId}
                        onValueChange={(v) => form.setValue("connection_id", v)}
                        disabled={!datasource}
                      >
                        <SelectTrigger id="connection" className="h-11">
                          <SelectValue placeholder={datasource ? "Select connection" : "Select source first"} />
                        </SelectTrigger>
                        <SelectContent>
                          {filteredConnections.map((c) => (
                            <SelectItem key={c.id} value={c.id}>
                              {c.connection_name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>


                    {/* Metric Name */}
                    <div className="col-span-2 space-y-2">
                      <Label htmlFor="metric_name" className="text-sm font-medium text-primary">Intelligence Metric Handle</Label>
                      <Input id="metric_name" {...form.register("metric_name")} placeholder="e.g., crypto_price_volatility" className="h-11 font-mono text-sm" />
                    </div>
                  </div>
                </div>

                {/* 2. SQL Layer */}
                <div className="space-y-4">
                  <div className="flex items-center gap-2 text-sm font-semibold text-muted-foreground uppercase tracking-wider">
                    <Activity className="h-4 w-4" />
                    Metric Extraction (SQL)
                  </div>
                  <div className="border border-primary/20 rounded-xl overflow-hidden shadow-sm">
                    <SqlAutocompleteEditor
                      value={form.watch("sql")}
                      onChange={(val) => form.setValue("sql", val)}
                      placeholder="-- Return a single numeric value for the indicator&#13;SELECT AVG(current_price) FROM market_data"
                      mode="sql"
                      className="min-h-[160px] text-sm"
                      availableTables={[]}
                      availableColumns={availableColumns}
                    />
                  </div>
                  <p className="text-[11px] text-muted-foreground bg-primary/5 p-2 rounded border border-primary/10">
                    💡 <b>Pro Tip:</b> Your query should return exactly 1 row and 1 numeric column that reflects the metric you want to monitor.
                  </p>
                </div>

                {/* 3. Multi-Model Configuration */}
                <div className="space-y-4">
                  <div className="flex items-center gap-2 text-sm font-semibold text-muted-foreground uppercase tracking-wider">
                    <Cpu className="h-4 w-4" />
                    ML Detection Engine
                  </div>

                  <Accordion type="single" collapsible defaultValue="auto-settings" className="w-full space-y-3">
                    <AccordionItem value="auto-settings" className="border rounded-xl px-4 py-1 bg-card shadow-sm">
                      <AccordionTrigger className="hover:no-underline">
                        <div className="flex flex-col items-start gap-1">
                          <span className="font-bold">Threshold Strategy</span>
                          <span className="text-xs text-muted-foreground font-normal">Dynamic Auto-Scaling vs Fixed Bounds</span>
                        </div>
                      </AccordionTrigger>
                      <AccordionContent className="pt-2 pb-5 space-y-4">
                        <div className="flex items-center gap-4 mb-2 p-1 bg-muted rounded-md w-fit">
                          <Button
                            type="button"
                            variant={form.watch("threshold_mode") === "AUTO" ? "secondary" : "ghost"}
                            className="h-8 text-xs rounded-sm"
                            onClick={() => form.setValue("threshold_mode", "AUTO")}
                          >AUTO ENGINE</Button>
                          <Button
                            type="button"
                            variant={form.watch("threshold_mode") === "MANUAL" ? "secondary" : "ghost"}
                            className="h-8 text-xs rounded-sm"
                            onClick={() => form.setValue("threshold_mode", "MANUAL")}
                          >MANUAL BOUNDS</Button>
                        </div>

                        {form.watch("threshold_mode") === "AUTO" ? (
                          <div className="grid grid-cols-2 gap-6 pt-2">
                            <div className="space-y-2">
                              <Label className="text-sm">Anomaly Sensitivity</Label>
                              <div className="grid grid-cols-3 gap-2">
                                {["LOW", "MEDIUM", "HIGH"].map((level) => (
                                  <Button
                                    key={level}
                                    type="button"
                                    variant={form.watch("sensitivity") === level ? "default" : "outline"}
                                    size="sm"
                                    className="text-[10px] h-9"
                                    onClick={() => form.setValue("sensitivity", level as any)}
                                  >
                                    {level}
                                  </Button>
                                ))}
                              </div>
                              <p className="text-[10px] text-muted-foreground">High sensitivity triggers more alerts for subtle shifts.</p>
                            </div>
                            <div className="space-y-2">
                              <Label className="text-sm">Training Horizon</Label>
                              <div className="relative">
                                <Input
                                  type="number"
                                  className="h-9 pr-12"
                                  {...form.register("training_window_days", { valueAsNumber: true })}
                                />
                                <span className="absolute right-3 top-2.5 text-[10px] text-muted-foreground font-medium">DAYS</span>
                              </div>
                              <p className="text-[10px] text-muted-foreground">Historical window used for model retraining.</p>
                            </div>
                            <div className="col-span-2 flex items-center justify-between p-3 bg-primary/5 rounded-lg border border-primary/10">
                              <div className="space-y-0.5">
                                <Label className="text-xs font-semibold">Recursive Filtering</Label>
                                <p className="text-[10px] text-muted-foreground italic">Automatically prune past anomalies from training sets to prevent threshold widening.</p>
                              </div>
                              <Switch
                                checked={form.watch("exclude_anomalies_by_default")}
                                onCheckedChange={v => form.setValue("exclude_anomalies_by_default", v)}
                              />
                            </div>
                          </div>
                        ) : (
                          <div className="grid grid-cols-2 gap-4">
                            <div className="space-y-2">
                              <Label>Minimum Constraint</Label>
                              <Input type="number" {...form.register("manual_min", { valueAsNumber: true })} />
                            </div>
                            <div className="space-y-2">
                              <Label>Maximum Constraint</Label>
                              <Input type="number" {...form.register("manual_max", { valueAsNumber: true })} />
                            </div>
                          </div>
                        )}
                      </AccordionContent>
                    </AccordionItem>

                    <AccordionItem value="ensemble" className="border rounded-xl px-4 py-1 bg-card shadow-sm">
                      <AccordionTrigger className="hover:no-underline">
                        <div className="flex flex-col items-start gap-1">
                          <span className="font-bold">Multi-Model Ensemble</span>
                          <span className="text-xs text-muted-foreground font-normal">Enterprise AI Engine Configuration</span>
                        </div>
                      </AccordionTrigger>
                      <AccordionContent className="pt-2 pb-5 space-y-6">
                        <div className="bg-primary/5 p-4 rounded-xl border border-primary/20 space-y-3">
                          <div className="flex items-center gap-2 text-xs font-bold text-primary">
                            <Cpu className="h-4 w-4" />
                            Active Intelligence Detectors:
                          </div>
                          <div className="grid grid-cols-2 gap-3">
                            <div className="flex items-center justify-between p-2 bg-background rounded-lg border shadow-sm">
                              <span className="text-xs font-medium">Statistical Model</span>
                              <div className="h-5 px-1.5 rounded-full bg-green-100 text-green-700 text-[9px] font-bold flex items-center">ACTIVE</div>
                            </div>
                            <div className="flex items-center justify-between p-2 bg-background rounded-lg border shadow-sm">
                              <span className="text-xs font-medium">Forecasting Model</span>
                              <div className="h-5 px-1.5 rounded-full bg-primary/10 text-primary text-[9px] font-bold flex items-center">ACTIVE</div>
                            </div>
                            <div className="flex items-center justify-between p-2 bg-background rounded-lg border shadow-sm">
                              <span className="text-xs font-medium">Seasonality Engine</span>
                              <div className="h-5 px-1.5 rounded-full bg-primary/10 text-primary text-[9px] font-bold flex items-center">ACTIVE</div>
                            </div>
                            <div className="flex items-center justify-between p-2 bg-background rounded-lg border shadow-sm opacity-60">
                              <span className="text-xs font-medium">Distribution Drift</span>
                              <div className="h-5 px-1.5 rounded-full bg-slate-100 text-slate-500 text-[9px] font-bold flex items-center">LOCKED</div>
                            </div>
                          </div>
                          <p className="text-[10px] text-muted-foreground text-center italic">Ensemble uses weighted scoring to eliminate noise and spurious alerts.</p>
                        </div>

                        <div className="grid grid-cols-2 gap-6">
                          <div className="space-y-2">
                            <Label className="text-xs font-semibold">Soft Margin % (Grace Zone)</Label>
                            <Input type="number" step="0.01" {...form.register("soft_margin_pct", { valueAsNumber: true })} className="h-9" />
                            <p className="text-[10px] text-muted-foreground">Percentage buffer before a WARNING becomes an ALERT.</p>
                          </div>
                          <div className="space-y-2">
                            <Label className="text-xs font-semibold">Minimum Warm-up Points</Label>
                            <Input type="number" {...form.register("min_history_days", { valueAsNumber: true })} className="h-9" />
                            <p className="text-[10px] text-muted-foreground">Data points required before triggering intelligence logic.</p>
                          </div>
                        </div>

                        <div className="flex items-center justify-between p-4 border rounded-xl bg-card shadow-sm">
                          <div className="space-y-1">
                            <Label className="text-sm font-bold flex items-center gap-2">
                              <Calendar className="h-4 w-4" />
                              Seasonal Baseline Correction
                            </Label>
                            <p className="text-xs text-muted-foreground pr-10">Automatically adjust thresholds for cyclical Day-over-Week and Hour-of-Day patterns.</p>
                          </div>
                          <Switch
                            checked={form.watch("day_of_week_baseline")}
                            onCheckedChange={v => form.setValue("day_of_week_baseline", v)}
                          />
                        </div>
                      </AccordionContent>
                    </AccordionItem>
                  </Accordion>
                </div>

                {/* 4. Infrastructure Layer */}
                <div className="space-y-4">
                  <div className="flex items-center gap-2 text-sm font-semibold text-muted-foreground uppercase tracking-wider">
                    <Activity className="h-4 w-4" />
                    Engine Loop (Schedule)
                  </div>
                  <div className="grid grid-cols-2 gap-6 items-end bg-muted/20 p-5 rounded-xl border border-dashed border-primary/30">
                    <div className="space-y-2">
                      <Label className="text-sm font-medium">Run Frequency</Label>
                      <Select value={scheduleFrequency} onValueChange={v => {
                        form.setValue("schedule.frequency", v as any);
                        if (v !== "custom") form.setValue("schedule.cron", null);
                      }}>
                        <SelectTrigger className="h-11"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          <SelectItem value="every5min">Power Monitor (5 Min)</SelectItem>
                          <SelectItem value="every15min">High Frequency (15 Min)</SelectItem>
                          <SelectItem value="hourly">Hourly Pulse</SelectItem>
                          <SelectItem value="daily">Daily Snapshot</SelectItem>
                          <SelectItem value="custom">Developer (Cron)</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                    {scheduleFrequency === "daily" && (
                      <div className="space-y-2">
                        <Label className="text-sm font-medium">Sync Time (UTC)</Label>
                        <Input type="time" {...form.register("schedule.time")} className="h-11" />
                      </div>
                    )}
                    {scheduleFrequency === "custom" && (
                      <div className="col-span-2 space-y-2 pt-2">
                        <Label className="text-sm font-medium">Cron Expression</Label>
                        <Input
                          placeholder="e.g. 0 0 * * *"
                          {...form.register("schedule.cron")}
                          className="h-11 font-mono"
                        />
                      </div>
                    )}
                  </div>
                </div>

                {/* Validation Errors */}
                {Object.keys(form.formState.errors).length > 0 && (
                  <div className="rounded-xl border border-destructive/30 p-4 bg-destructive/5 text-xs text-destructive animate-in fade-in slide-in-from-top-1">
                    <div className="font-bold text-sm mb-1 px-1">Integrity Errors Found:</div>
                    <ul className="list-disc list-inside space-y-1">
                      {Object.entries(form.formState.errors).map(([key, err]) => (
                        <li key={key}>{err?.message as string || key}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Test Panel */}
                {testResult && (
                  <div className="rounded-xl border-2 border-primary/20 p-6 bg-primary/5 space-y-4 shadow-sm animate-in zoom-in-95 duration-200">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 font-bold text-sm">
                        <Activity className="h-4 w-4" />
                        Live Observation Engine Test
                      </div>
                      <div className={cn(
                        "px-3 py-1 rounded-full text-[10px] font-black tracking-tighter uppercase",
                        testResult.status === "OK" ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"
                      )}>
                        {testResult.status}
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-4">
                      <div className="bg-background/80 p-3 rounded-lg border shadow-sm">
                        <div className="text-[10px] text-muted-foreground font-bold uppercase">Observed Signal</div>
                        <div className="text-xl font-black">{testResult.observed_value.toLocaleString(undefined, { maximumFractionDigits: 4 })}</div>
                      </div>
                      <div className="bg-background/80 p-3 rounded-lg border shadow-sm">
                        <div className="text-[10px] text-muted-foreground font-bold uppercase">Signal Deviation</div>
                        <div className="text-xl font-black">{((testResult.deviation_pct || 0)).toFixed(2)}%</div>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </ScrollArea>

            <footer className="flex-shrink-0 px-8 py-6 border-t bg-card/50 backdrop-blur-md flex justify-between items-center gap-4">
              <div className="flex items-center gap-4 text-[11px] text-muted-foreground">
                <div className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-green-500" />
                  Warehouse Connected
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-primary animate-pulse" />
                  Engine Standby
                </div>
              </div>
              <div className="flex gap-2">
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)} className="rounded-lg">Dismiss</Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={handleTest}
                  disabled={isTesting || !connectionId || !form.watch("sql")}
                  className="rounded-lg group"
                >
                  {isTesting ? <Loader2 className="h-4 w-4 animate-spin" /> : <FlaskConical className="h-4 w-4 mr-2 group-hover:rotate-12 transition-transform" />}
                  Run Live Diagnostic
                </Button>
                <Button type="submit" disabled={!isFormValid || form.formState.isSubmitting} className="rounded-lg shadow-lg shadow-primary/20 px-8">
                  {form.formState.isSubmitting ? "Deploying..." : (mode === "create" ? "Deploy Intelligence" : "Update Model")}
                </Button>
              </div>
            </footer>
          </form>
        </div>
      </DialogContent>
    </Dialog>
  );
}
