import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Copy,
  FileUp,
  Loader2,
  Upload,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";

import { commitConfigImport, previewConfigImport } from "./api-config-import";
import { clientSyntaxCheck } from "./client-parse";
import { IMPORT_TEMPLATES } from "./import-templates";
import type {
  DuplicateAction,
  ImportFormat,
  ImportPreviewRule,
  ImportValidationError,
  RuleOverride,
} from "./types";

const MonacoConfigEditor = React.lazy(() =>
  import("./MonacoConfigEditor").then((m) => ({ default: m.MonacoConfigEditor })),
);

const SEVERITIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"] as const;

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  initialText?: string;
  initialFormat?: ImportFormat;
  onImported?: () => void;
};

function errMsg(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}

export function ImportConfigWizard({
  open,
  onOpenChange,
  datasource,
  tableName,
  connectionId,
  initialText = "",
  initialFormat = "yaml",
  onImported,
}: Props) {
  const [format, setFormat] = React.useState<ImportFormat>(initialFormat);
  const [configText, setConfigText] = React.useState(initialText);
  const [step, setStep] = React.useState<"edit" | "preview">("edit");
  const [syntaxErrors, setSyntaxErrors] = React.useState<ImportValidationError[]>([]);
  const [schemaErrors, setSchemaErrors] = React.useState<ImportValidationError[]>([]);
  const [previewRules, setPreviewRules] = React.useState<ImportPreviewRule[]>([]);
  const [summary, setSummary] = React.useState<Record<string, number>>({});
  const [rulesDetected, setRulesDetected] = React.useState(0);
  const [duplicates, setDuplicates] = React.useState<
    { rule_name: string; import_index: number; message: string }[]
  >([]);
  const [resolutions, setResolutions] = React.useState<Record<string, DuplicateAction>>({});
  const [overrides, setOverrides] = React.useState<Record<number, RuleOverride>>({});
  const [dragOver, setDragOver] = React.useState(false);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const editorJumpRef = React.useRef<((line: number) => void) | null>(null);

  React.useEffect(() => {
    if (open) {
      setFormat(initialFormat);
      setConfigText(initialText || "");
      setStep("edit");
      setSyntaxErrors([]);
      setSchemaErrors([]);
      setPreviewRules([]);
      setDuplicates([]);
      setResolutions({});
      setOverrides({});
    }
  }, [open, initialFormat, initialText]);

  React.useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      setSyntaxErrors(clientSyntaxCheck(configText, format));
    }, 300);
    return () => window.clearTimeout(t);
  }, [configText, format, open]);

  const previewMut = useMutation({
    mutationFn: () =>
      previewConfigImport({
        datasource,
        table_name: tableName,
        config_text: configText,
        format,
        connection_id: connectionId,
        merge: true,
        rules_overrides: Object.values(overrides),
      }),
    onSuccess: (data) => {
      if (!data.valid) {
        setSchemaErrors(data.errors);
        setPreviewRules([]);
        toast({
          title: "Validation failed",
          description: `${data.errors.length} issue(s) found.`,
          variant: "destructive",
        });
        return;
      }
      setSchemaErrors([]);
      setPreviewRules(data.rules);
      setRulesDetected(data.summary?.rules_detected ?? data.rules.length);
      setSummary(data.summary?.by_category ?? {});
      setDuplicates(data.duplicates ?? []);
      const defaultRes: Record<string, DuplicateAction> = {};
      for (const d of data.duplicates ?? []) {
        defaultRes[d.rule_name] = "skip";
      }
      setResolutions(defaultRes);
      setStep("preview");
    },
    onError: (e) =>
      toast({ title: "Validation failed", description: errMsg(e), variant: "destructive" }),
  });

  const importMut = useMutation({
    mutationFn: () =>
      commitConfigImport({
        datasource,
        table_name: tableName,
        config_text: configText,
        format,
        connection_id: connectionId,
        merge: true,
        rules_overrides: Object.values(overrides),
        resolutions: Object.entries(resolutions).map(([rule_name, action]) => ({
          rule_name,
          action,
        })),
      }),
    onSuccess: (data) => {
      toast({
        title: "Import complete",
        description: data.message || "Rules imported successfully.",
      });
      onOpenChange(false);
      onImported?.();
    },
    onError: (e) =>
      toast({ title: "Import failed", description: errMsg(e), variant: "destructive" }),
  });

  const allErrors = [...syntaxErrors, ...schemaErrors];
  const canValidate = configText.trim().length > 0 && syntaxErrors.length === 0;

  function handleFile(file: File) {
    const ext = file.name.split(".").pop()?.toLowerCase();
    if (ext === "json") setFormat("json");
    else if (ext === "yaml" || ext === "yml") setFormat("yaml");
    const reader = new FileReader();
    reader.onload = () => setConfigText(String(reader.result ?? ""));
    reader.readAsText(file);
  }

  function applyTemplate(yaml: string) {
    setFormat("yaml");
    setConfigText(yaml);
  }

  function updateOverride(index: number, patch: Partial<RuleOverride>) {
    setOverrides((prev) => ({
      ...prev,
      [index]: { rule_index: index, ...prev[index], ...patch },
    }));
  }

  function displayRule(row: ImportPreviewRule) {
    const o = overrides[row.index];
    return {
      name: o?.rule_name ?? row.rule_name,
      severity: o?.severity ?? row.severity,
      weight: o?.weight ?? row.weight,
    };
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-5xl max-h-[92vh] flex flex-col gap-0 p-0">
        <DialogHeader className="px-6 pt-6 pb-2">
          <DialogTitle>Import Config</DialogTitle>
          <DialogDescription>
            Upload or paste YAML/JSON rule definitions for{" "}
            <span className="font-medium text-foreground">{tableName}</span>. Validate and preview
            before importing.
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={step}
          onValueChange={(v) => setStep(v as "edit" | "preview")}
          className="flex min-h-0 flex-1 flex-col px-6"
        >
          <TabsList className="grid w-full max-w-md grid-cols-2">
            <TabsTrigger value="edit">1. Edit &amp; Validate</TabsTrigger>
            <TabsTrigger value="preview" disabled={previewRules.length === 0}>
              2. Preview &amp; Import
            </TabsTrigger>
          </TabsList>

          <TabsContent value="edit" className="mt-4 flex min-h-0 flex-1 flex-col gap-3 data-[state=inactive]:hidden">
            <div className="grid grid-cols-2 gap-2 text-sm lg:grid-cols-4">
              <div>
                <Label className="text-xs text-muted-foreground">Datasource</Label>
                <Input readOnly value={datasource} className="h-8" />
              </div>
              <div className="col-span-1 lg:col-span-2">
                <Label className="text-xs text-muted-foreground">Table</Label>
                <Input readOnly value={tableName} className="h-8" />
              </div>
              <div>
                <Label className="text-xs text-muted-foreground">Format</Label>
                <Select value={format} onValueChange={(v) => setFormat(v as ImportFormat)}>
                  <SelectTrigger className="h-8">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="yaml">YAML</SelectItem>
                    <SelectItem value="json">JSON</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div
              className={cn(
                "rounded-lg border border-dashed p-4 transition-colors",
                dragOver && "border-primary bg-primary/5",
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
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" variant="outline" size="sm" onClick={() => fileInputRef.current?.click()}>
                  <Upload className="mr-2 h-4 w-4" />
                  Browse file
                </Button>
                <span className="text-xs text-muted-foreground">.yaml, .yml, .json — or paste below</span>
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
            </div>

            <React.Suspense
              fallback={
                <div className="flex h-[320px] items-center justify-center rounded-md border text-sm text-muted-foreground">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Loading editor…
                </div>
              }
            >
              <MonacoConfigEditor
                value={configText}
                onChange={setConfigText}
                format={format}
                errors={allErrors}
                onEditorMount={(ed) => {
                  editorJumpRef.current = (line: number) => {
                    ed.revealLineInCenter(line);
                    ed.setPosition({ lineNumber: line, column: 1 });
                    ed.focus();
                  };
                }}
              />
            </React.Suspense>

            {allErrors.length > 0 && (
              <ScrollArea className="max-h-28 rounded-md border border-destructive/30 bg-destructive/5 p-2">
                <ul className="space-y-1 text-xs text-destructive">
                  {allErrors.map((e, i) => (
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

            <details className="rounded-md border p-3">
              <summary className="cursor-pointer text-sm font-medium">View sample templates</summary>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {IMPORT_TEMPLATES.map((t) => (
                  <div key={t.id} className="rounded border p-2 text-xs">
                    <div className="font-medium">{t.title}</div>
                    <p className="text-muted-foreground mb-2">{t.description}</p>
                    <div className="flex gap-2">
                      <Button type="button" size="sm" variant="secondary" onClick={() => applyTemplate(t.yaml)}>
                        Use template
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          void navigator.clipboard.writeText(t.yaml);
                          toast({ title: "Copied", description: t.title });
                        }}
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            </details>
          </TabsContent>

          <TabsContent value="preview" className="mt-4 flex min-h-0 flex-1 flex-col gap-3 data-[state=inactive]:hidden">
            <div className="flex flex-wrap gap-3 rounded-lg border bg-muted/30 p-3 text-sm">
              <div>
                <span className="text-muted-foreground">Rules detected: </span>
                <strong>{rulesDetected}</strong>
              </div>
              {Object.entries(summary).map(([cat, n]) => (
                <Badge key={cat} variant="secondary">
                  {cat}: {n}
                </Badge>
              ))}
            </div>

            {duplicates.length > 0 && (
              <div className="rounded-md border border-amber-500/40 bg-amber-500/5 p-3 text-sm">
                <p className="font-medium mb-2">Duplicate rules detected</p>
                <ul className="space-y-2">
                  {duplicates.map((d) => (
                    <li key={d.rule_name} className="flex flex-wrap items-center gap-2">
                      <span className="text-muted-foreground">{d.message}</span>
                      <Select
                        value={resolutions[d.rule_name] ?? "skip"}
                        onValueChange={(v) =>
                          setResolutions((prev) => ({
                            ...prev,
                            [d.rule_name]: v as DuplicateAction,
                          }))
                        }
                      >
                        <SelectTrigger className="h-7 w-[140px]">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="skip">Skip</SelectItem>
                          <SelectItem value="overwrite">Overwrite</SelectItem>
                          <SelectItem value="import_new">Import as new</SelectItem>
                        </SelectContent>
                      </Select>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <ScrollArea className="max-h-[340px] rounded-md border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Rule Name</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Column</TableHead>
                    <TableHead>Severity</TableHead>
                    <TableHead className="w-20">Weight</TableHead>
                    <TableHead>Source</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {previewRules.map((row) => {
                    const d = displayRule(row);
                    return (
                      <TableRow key={row.index}>
                        <TableCell className="font-medium max-w-[200px] truncate">{d.name}</TableCell>
                        <TableCell>{row.category}</TableCell>
                        <TableCell className="text-muted-foreground">{row.column ?? "—"}</TableCell>
                        <TableCell>
                          <Select
                            value={d.severity}
                            onValueChange={(v) => updateOverride(row.index, { severity: v })}
                          >
                            <SelectTrigger className="h-7 w-[110px]">
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {SEVERITIES.map((s) => (
                                <SelectItem key={s} value={s}>
                                  {s}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </TableCell>
                        <TableCell>
                          <Input
                            type="number"
                            min={0}
                            max={100}
                            className="h-7 w-16"
                            value={d.weight}
                            onChange={(e) =>
                              updateOverride(row.index, { weight: Number(e.target.value) })
                            }
                          />
                        </TableCell>
                        <TableCell>
                          <Badge variant="outline">{row.rule_source}</Badge>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </ScrollArea>
          </TabsContent>
        </Tabs>

        <DialogFooter className="gap-2 border-t px-6 py-4">
          {step === "edit" ? (
            <>
              <Button variant="outline" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button
                variant="secondary"
                disabled={!canValidate || previewMut.isPending}
                onClick={() => previewMut.mutate()}
              >
                {previewMut.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="mr-2 h-4 w-4" />
                )}
                Validate only
              </Button>
              <Button disabled={!canValidate || previewMut.isPending} onClick={() => previewMut.mutate()}>
                {previewMut.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <FileUp className="mr-2 h-4 w-4" />
                )}
                Preview rules
              </Button>
            </>
          ) : (
            <>
              <Button variant="outline" onClick={() => setStep("edit")}>
                Back to editor
              </Button>
              <Button disabled={importMut.isPending} onClick={() => importMut.mutate()}>
                {importMut.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <Upload className="mr-2 h-4 w-4" />
                )}
                Import rules
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
