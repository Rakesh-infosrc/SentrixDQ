import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Copy, FileUp, Info, Loader2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";

import { commitConfigImport, previewConfigImport } from "./api-config-import";
import { clientSyntaxCheck } from "./client-parse";
import type {
  DuplicateAction,
  ImportFormat,
  ImportPreviewRule,
  ImportValidationError,
  RuleOverride,
} from "./types";
import { IMPORT_SCOPE_NOTIFICATION_CODES } from "./types";

const MonacoConfigEditor = React.lazy(() =>
  import("./MonacoConfigEditor").then((m) => ({ default: m.MonacoConfigEditor })),
);

const SEVERITIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"] as const;

export const DEFAULT_GE_YAML = `expectations:

  - expectation_type: expect_table_columns_to_match_ordered_list
    kwargs:
      column_list: ["id", "timestamp", "value", "description"]

  - expectation_type: expect_column_values_to_not_be_null
    kwargs:
      column: "id"

  - expectation_type: expect_column_values_to_be_in_set
    kwargs:
      column: "status"
      value_set: ["pending", "active", "inactive"]

  - expectation_type: expect_column_values_to_be_between
    kwargs:
      column: "value"
      min_value: 0
      max_value: 1000
`;

const SAMPLE_GE_YAML = `table: workspace.dqx_test1.bad_customer_transactions_1500

expectations:

  - expectation_type: expect_column_values_to_not_be_null
    kwargs:
      column: customer_id

  - expectation_type: expect_column_values_to_be_between
    kwargs:
      column: age
      min_value: 0
      max_value: 120
`;

const SAMPLE_RULES_YAML = `rules:
  - rule_name: Customer ID Completeness Check
    expectation: expect_column_values_to_not_be_null
    column: customer_id
    severity: HIGH
    weight: 10
    enabled: true
`;

const SAMPLE_GE_JSON = `{
  "table": "workspace.dqx_test1.bad_customer_transactions_1500",
  "expectations": [
    {
      "expectation_type": "expect_column_values_to_not_be_null",
      "kwargs": { "column": "customer_id" }
    },
    {
      "expectation_type": "expect_column_values_to_be_between",
      "kwargs": { "column": "age", "min_value": 0, "max_value": 120 }
    }
  ]
}`;

const SAMPLE_RULES_JSON = `{
  "rules": [
    {
      "rule_name": "Customer ID Completeness Check",
      "expectation": "expect_column_values_to_not_be_null",
      "column": "customer_id",
      "severity": "HIGH",
      "weight": 10,
      "enabled": true
    }
  ]
}`;

function sevLabel(s: string) {
  const v = (s || "").toUpperCase();
  return v.slice(0, 1) + v.slice(1).toLowerCase();
}

type Props = {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  tableColumns?: string[];
  initialText?: string;
  initialFormat?: ImportFormat;
  /** Applied to every imported rule unless overridden per-row in preview */
  defaultSeverity?: string;
  defaultWeight?: number;
  defaultEnabled?: boolean;
  onImported?: () => void;
  onCancel?: () => void;
  compact?: boolean;
};

function errMsg(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}

function toApiSeverity(s: string): string {
  return s.toUpperCase();
}

export function ConfigImportPanel({
  datasource,
  tableName,
  connectionId,
  tableColumns = [],
  initialText = "",
  initialFormat = "yaml",
  defaultSeverity = "MEDIUM",
  defaultWeight = 10,
  defaultEnabled = true,
  onImported,
  onCancel,
  compact = false,
}: Props) {
  const [format, setFormat] = React.useState<ImportFormat>(initialFormat);
  const [configText, setConfigText] = React.useState(initialText);
  const [importSeverity, setImportSeverity] = React.useState(toApiSeverity(defaultSeverity));
  const [importWeight, setImportWeight] = React.useState(defaultWeight);
  const [importEnabled, setImportEnabled] = React.useState(defaultEnabled);
  const [syntaxErrors, setSyntaxErrors] = React.useState<ImportValidationError[]>([]);
  const [schemaErrors, setSchemaErrors] = React.useState<ImportValidationError[]>([]);
  const [previewRules, setPreviewRules] = React.useState<ImportPreviewRule[]>([]);
  const [duplicates, setDuplicates] = React.useState<
    { rule_name: string; import_index: number; message: string }[]
  >([]);
  const [resolutions, setResolutions] = React.useState<Record<string, DuplicateAction>>({});
  const [rowOverrides, setRowOverrides] = React.useState<Record<number, RuleOverride>>({});
  const [samplesTab, setSamplesTab] = React.useState<"yaml" | "json">("yaml");
  const [samplesOpen, setSamplesOpen] = React.useState(false);
  const [dragOver, setDragOver] = React.useState(false);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const editorJumpRef = React.useRef<((line: number) => void) | null>(null);

  React.useEffect(() => {
    setFormat(initialFormat);
    setConfigText(initialText || "");
    setPreviewRules([]);
    setSchemaErrors([]);
    setDuplicates([]);
    setResolutions({});
    setRowOverrides({});
  }, [initialText, initialFormat, tableName, datasource]);

  React.useEffect(() => {
    const t = window.setTimeout(() => {
      setSyntaxErrors(clientSyntaxCheck(configText, format));
    }, 300);
    return () => window.clearTimeout(t);
  }, [configText, format]);

  function buildOverrides(rules: ImportPreviewRule[]): RuleOverride[] {
    return rules.map((r) => {
      const row = rowOverrides[r.index];
      return {
        rule_index: r.index,
        severity: row?.severity ?? importSeverity,
        weight: row?.weight ?? importWeight,
        rule_name: row?.rule_name,
      };
    });
  }

  function updateRowOverride(index: number, patch: Partial<RuleOverride>) {
    setRowOverrides((prev) => ({ ...prev, [index]: { rule_index: index, ...prev[index], ...patch } }));
  }

  const previewMut = useMutation({
    mutationFn: () =>
      previewConfigImport({
        datasource,
        table_name: tableName,
        config_text: configText,
        format,
        connection_id: connectionId,
        table_columns: tableColumns,
        merge: true,
        rules_overrides:
          previewRules.length > 0 ? buildOverrides(previewRules) : undefined,
      }),
    onSuccess: (data) => {
      if (!data.valid) {
        setSchemaErrors(data.errors);
        setPreviewRules([]);
        const scopeOnly =
          data.errors.length > 0 &&
          data.errors.every((e) => e.code && IMPORT_SCOPE_NOTIFICATION_CODES.has(e.code));
        if (scopeOnly) {
          toast({
            title: "Needs attention",
            description: data.errors[0]?.message,
          });
        } else {
          toast({
            title: "Validation failed",
            description: `${data.errors.length} issue(s) found.`,
            variant: "destructive",
          });
        }
        return;
      }
      setSchemaErrors([]);
      setPreviewRules(data.rules);
      setDuplicates(data.duplicates ?? []);
      const defaultRes: Record<string, DuplicateAction> = {};
      for (const d of data.duplicates ?? []) {
        defaultRes[d.rule_name] = "skip";
      }
      setResolutions(defaultRes);
      toast({ title: "Preview ready", description: `${data.rules.length} rule(s) validated.` });
    },
    onError: (e) =>
      toast({ title: "Validation failed", description: errMsg(e), variant: "destructive" }),
  });

  const importMut = useMutation({
    mutationFn: () => {
      const rules = previewRules.length > 0 ? previewRules : [];
      return commitConfigImport({
        datasource,
        table_name: tableName,
        config_text: configText,
        format,
        connection_id: connectionId,
        table_columns: tableColumns,
        merge: true,
        rules_overrides: buildOverrides(rules),
        resolutions: Object.entries(resolutions).map(([rule_name, action]) => ({
          rule_name,
          action,
        })),
      });
    },
    onSuccess: (data) => {
      toast({ title: "Import complete", description: data.message });
      onImported?.();
    },
    onError: (e) =>
      toast({ title: "Import failed", description: errMsg(e), variant: "destructive" }),
  });

  const allErrors = [...syntaxErrors, ...schemaErrors];
  const scopeNotifications = allErrors.filter(
    (e) => e.code && IMPORT_SCOPE_NOTIFICATION_CODES.has(e.code),
  );
  const validationErrors = allErrors.filter(
    (e) => !e.code || !IMPORT_SCOPE_NOTIFICATION_CODES.has(e.code),
  );
  const hasText = configText.trim().length > 0;
  const canValidate = hasText && syntaxErrors.length === 0;

  function handleFile(file: File) {
    const ext = file.name.split(".").pop()?.toLowerCase();
    if (ext === "json") setFormat("json");
    else if (ext === "yaml" || ext === "yml") setFormat("yaml");
    const reader = new FileReader();
    reader.onload = () => setConfigText(String(reader.result ?? ""));
    reader.readAsText(file);
  }

  function runPreview() {
    previewMut.mutate(undefined, {
      onSuccess: (data) => {
        if (data.valid) setPreviewRules(data.rules);
      },
    });
  }

  return (
    <div className={cn("flex flex-col gap-3", compact ? "min-h-0" : "")}>
      <div className="flex flex-wrap items-center gap-2">
        <Select value={format} onValueChange={(v) => setFormat(v as ImportFormat)}>
          <SelectTrigger className="h-8 w-[100px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="yaml">YAML</SelectItem>
            <SelectItem value="json">JSON</SelectItem>
          </SelectContent>
        </Select>
        <Button type="button" variant="outline" size="sm" onClick={() => fileInputRef.current?.click()}>
          <Upload className="mr-2 h-3.5 w-3.5" />
          Upload config
        </Button>
        <span className="text-xs text-muted-foreground">.yaml, .yml, .json</span>
        <input
          ref={fileInputRef}
          type="file"
          accept=".yaml,.yml,.json"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleFile(f);
          }}
        />
      </div>

      <div
        className={cn(
          "grid gap-3",
          compact ? "grid-cols-1" : "grid-cols-1 lg:grid-cols-[1fr_280px]",
        )}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const f = e.dataTransfer.files[0];
          if (f) handleFile(f);
        }}
      >
        <div
          className={cn(
            "grid gap-2 min-h-0",
            dragOver && "ring-2 ring-primary ring-offset-2 rounded-md",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <Label>Config (YAML / JSON)</Label>
            <Dialog open={samplesOpen} onOpenChange={setSamplesOpen}>
              <DialogTrigger asChild>
                <Button type="button" size="icon" variant="ghost" className="h-7 w-7">
                  <Info className="h-4 w-4 text-muted-foreground" />
                </Button>
              </DialogTrigger>
              <DialogContent className="max-w-4xl">
                <DialogHeader>
                  <DialogTitle>Samples</DialogTitle>
                </DialogHeader>
                <div className="text-xs text-muted-foreground">
                  Use this one universal config shape for YAML/JSON. (Internally we also accept other shapes, but these
                  are the recommended ones.)
                </div>

                <Tabs value={samplesTab} onValueChange={(v) => setSamplesTab(v as "yaml" | "json")} className="mt-2">
                  <TabsList className="grid w-full grid-cols-2">
                    <TabsTrigger value="yaml">YAML</TabsTrigger>
                    <TabsTrigger value="json">JSON</TabsTrigger>
                  </TabsList>

                  <TabsContent value="yaml" className="mt-4">
                    <ScrollArea className="h-[62vh] pr-3">
                      <div className="grid gap-6">
                        <div>
                          <div className="text-xs font-medium mb-2">Universal YAML sample</div>
                          <pre className="rounded-md border bg-muted/40 p-3 text-xs leading-relaxed whitespace-pre-wrap">
{SAMPLE_GE_YAML}
                          </pre>
                          <div className="mt-2 flex items-center justify-end gap-2">
                            <Button type="button" size="sm" variant="ghost" onClick={() => void navigator.clipboard.writeText(SAMPLE_GE_YAML)}>
                              <Copy className="mr-2 h-3.5 w-3.5" />
                              Copy
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                setFormat("yaml");
                                setConfigText(SAMPLE_GE_YAML);
                                setSamplesOpen(false);
                              }}
                            >
                              Use this
                            </Button>
                          </div>
                        </div>
                      </div>
                    </ScrollArea>
                  </TabsContent>

                  <TabsContent value="json" className="mt-4">
                    <ScrollArea className="h-[62vh] pr-3">
                      <div className="grid gap-6">
                        <div>
                          <div className="text-xs font-medium mb-2">Universal JSON sample</div>
                          <pre className="rounded-md border bg-muted/40 p-3 text-xs leading-relaxed whitespace-pre-wrap">
{SAMPLE_GE_JSON}
                          </pre>
                          <div className="mt-2 flex items-center justify-end gap-2">
                            <Button type="button" size="sm" variant="ghost" onClick={() => void navigator.clipboard.writeText(SAMPLE_GE_JSON)}>
                              <Copy className="mr-2 h-3.5 w-3.5" />
                              Copy
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                setFormat("json");
                                setConfigText(SAMPLE_GE_JSON);
                                setSamplesOpen(false);
                              }}
                            >
                              Use this
                            </Button>
                          </div>
                        </div>
                      </div>
                    </ScrollArea>
                  </TabsContent>
                </Tabs>
              </DialogContent>
            </Dialog>
          </div>
          <React.Suspense
            fallback={
              <div className="flex h-[240px] items-center justify-center rounded-md border text-sm text-muted-foreground">
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Loading editor…
              </div>
            }
          >
            <div className="relative">
              <MonacoConfigEditor
                value={configText}
                onChange={setConfigText}
                format={format}
                errors={validationErrors}
                onEditorMount={(ed) => {
                  editorJumpRef.current = (line: number) => {
                    ed.revealLineInCenter(line);
                    ed.setPosition({ lineNumber: line, column: 1 });
                    ed.focus();
                  };
                }}
              />
              {!configText.trim() && (
                <div className="pointer-events-none absolute inset-0 flex items-start justify-start p-3">
                  <div className="rounded-md bg-background/80 px-2 py-1 text-xs text-muted-foreground shadow-sm border">
                    Upload or paste a config to begin. Use the <span className="font-medium">i</span> icon (top right) to view samples.
                  </div>
                </div>
              )}
            </div>
          </React.Suspense>
        </div>

        <div className="grid gap-3 rounded-md border bg-card p-3 h-fit">
          <div className="text-sm font-medium">Imported rule defaults</div>
          <div className="grid gap-2">
            <Label className="text-xs">Severity</Label>
            <Select value={importSeverity} onValueChange={setImportSeverity}>
              <SelectTrigger className="h-8">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SEVERITIES.map((s) => (
                  <SelectItem key={s} value={s}>
                    {s.charAt(0) + s.slice(1).toLowerCase()}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-2">
            <Label className="text-xs">Rule weight</Label>
            <Input
              type="number"
              min={0}
              max={100}
              className="h-8"
              value={importWeight}
              onChange={(e) => setImportWeight(Number(e.target.value))}
            />
          </div>
          <div className="flex items-center justify-between gap-2">
            <Label className="text-xs">Status</Label>
            <Switch checked={importEnabled} onCheckedChange={setImportEnabled} />
          </div>
        </div>
      </div>

      {scopeNotifications.map((e, i) => (
        <Alert
          key={`scope-${i}`}
          className="border-amber-500/40 bg-amber-500/5 text-foreground [&>svg]:text-amber-600"
        >
          <Info className="h-4 w-4" />
          <AlertTitle className="text-sm font-medium">
            {e.code === "DATASOURCE_MISMATCH"
              ? "Not for this data source"
              : e.code === "COLUMN_NOT_IN_TABLE"
                ? "Columns don’t match this table"
                : "Not for this table"}
          </AlertTitle>
          <AlertDescription className="text-sm text-muted-foreground">
            <p>{e.message}</p>
            {e.details?.config_table && e.details?.selected_table && (
              <p className="mt-2 text-xs">
                Config table:{" "}
                <span className="font-mono text-foreground">{e.details.config_table}</span>
                <br />
                Selected table:{" "}
                <span className="font-mono text-foreground">{e.details.selected_table}</span>
              </p>
            )}
          </AlertDescription>
        </Alert>
      ))}

      {validationErrors.length > 0 && (
        <ScrollArea className="max-h-24 rounded-md border border-destructive/30 bg-destructive/5 p-2">
          <ul className="space-y-1 text-xs text-destructive">
            {validationErrors.map((e, i) => (
              <li key={i} className="flex items-start gap-2">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <button
                  type="button"
                  className="text-left hover:underline"
                  onClick={() => e.line && editorJumpRef.current?.(e.line)}
                >
                  {e.line != null && `Line ${e.line}: `}
                  {e.rule_index != null && `Rule ${e.rule_index + 1}: `}
                  {e.message}
                </button>
              </li>
            ))}
          </ul>
        </ScrollArea>
      )}

      <div className="rounded-md border bg-card p-3">
        <div className="text-sm font-medium mb-2">
          Preview ({previewRules.length > 0 ? previewRules.length : previewMut.isPending ? "…" : 0} found)
        </div>
        {previewMut.isPending ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground py-4">
            <Loader2 className="h-4 w-4 animate-spin" />
            Validating…
          </div>
        ) : previewRules.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {!hasText
              ? "Paste or upload a config to preview rules."
              : canValidate
                ? 'Click "Validate & preview" to parse rules.'
                : "Fix syntax errors above."}
          </p>
        ) : (
          <ScrollArea className="h-[260px] pr-2">
            <div className="grid gap-2">
              {previewRules.map((row) => {
                const ov = rowOverrides[row.index];
                const sev = (ov?.severity ?? importSeverity).toUpperCase();
                const wt = ov?.weight ?? importWeight;
                const en = (ov as { enabled?: boolean } | undefined)?.enabled ?? importEnabled;

                return (
                  <div key={row.index} className="rounded-md border bg-background p-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-sm font-medium break-words">{row.rule_name}</div>
                        <div className="text-xs text-muted-foreground break-words">
                          {row.expectation}
                          {row.column ? ` · ${row.column}` : ""}
                        </div>
                      </div>
                      <Badge variant="secondary" className="shrink-0">Supported</Badge>
                    </div>

                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-[140px_120px_1fr]">
                      <div className="grid gap-1">
                        <Label className="text-[10px] text-muted-foreground">Severity</Label>
                        <Select
                          value={sev}
                          onValueChange={(v) => updateRowOverride(row.index, { severity: v })}
                        >
                          <SelectTrigger className="h-8">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {SEVERITIES.map((s) => (
                              <SelectItem key={s} value={s}>
                                {sevLabel(s)}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>

                      <div className="grid gap-1">
                        <Label className="text-[10px] text-muted-foreground">Weight</Label>
                        <Input
                          type="number"
                          min={0}
                          max={100}
                          className="h-8"
                          value={wt}
                          onChange={(e) => updateRowOverride(row.index, { weight: Number(e.target.value) })}
                        />
                      </div>

                      <div className="grid gap-1">
                        <Label className="text-[10px] text-muted-foreground">Enabled</Label>
                        <div className="flex h-8 items-center justify-between rounded-md border bg-background px-3">
                          <div className="text-xs text-muted-foreground">{en ? "Enabled" : "Disabled"}</div>
                          <Switch
                            checked={!!en}
                            onCheckedChange={(v) =>
                              setRowOverrides((prev) => ({
                                ...prev,
                                [row.index]: { rule_index: row.index, ...prev[row.index], enabled: v } as any,
                              }))
                            }
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </ScrollArea>
        )}

        {duplicates.length > 0 && (
          <div className="mt-3 space-y-2 border-t pt-3">
            <p className="text-xs font-medium text-amber-700 dark:text-amber-400">Duplicates on table</p>
            {duplicates.map((d) => (
              <div key={d.rule_name} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-muted-foreground flex-1 min-w-[120px]">{d.message}</span>
                <Select
                  value={resolutions[d.rule_name] ?? "skip"}
                  onValueChange={(v) =>
                    setResolutions((prev) => ({ ...prev, [d.rule_name]: v as DuplicateAction }))
                  }
                >
                  <SelectTrigger className="h-7 w-[130px]">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="skip">Skip</SelectItem>
                    <SelectItem value="overwrite">Overwrite</SelectItem>
                    <SelectItem value="import_new">Import as new</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-wrap justify-end gap-2 pt-1">
        {onCancel ? (
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
        ) : null}
        <Button
          type="button"
          variant="secondary"
          disabled={!canValidate || previewMut.isPending}
          onClick={runPreview}
        >
          {previewMut.isPending ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <CheckCircle2 className="mr-2 h-4 w-4" />
          )}
          Validate &amp; preview
        </Button>
        <Button
          type="button"
          disabled={!canValidate || previewRules.length === 0 || importMut.isPending}
          onClick={() => importMut.mutate()}
        >
          {importMut.isPending ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <FileUp className="mr-2 h-4 w-4" />
          )}
          Import rules
        </Button>
      </div>
    </div>
  );
}
