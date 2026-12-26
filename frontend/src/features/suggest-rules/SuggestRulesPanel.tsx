import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "@/hooks/use-toast";
import { RefreshCw, Trash2 } from "lucide-react";
import { AnalyticsSearchIcon, SendMicroIcon } from "@/components/icons/CustomIcons";
import {
  addSuggestedRulesToTable,
  generateRulesFromPrompt,
  importOdcsContract,
  profileLiveTable,
  suggestRulesGenerate,
} from "./api-suggest-rules";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { SuggestRulesGenerateResp, SuggestedRule } from "./types";
import { SchemaMatchSummary } from "./SchemaMatchSummary";
import { MatchScoreCard } from "./MatchScoreCard";
import { SuggestRulesColumnGrid } from "./SuggestRulesColumnGrid";
import { SuggestRulesRulePreview } from "./SuggestRulesRulePreview";
import { buildColumnMappingRows } from "./schema-utils";

function errMsg(e: unknown): string {
  if (e instanceof Error) return e.message;
  if (typeof e === "object" && e !== null && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

export type SuggestRulesPanelProps = {
  selectedTable: string | null;
  selectedDs: string;
  selectedConnectionId: string | null;
  tableColumns: string[];
  columnsLoading: boolean;
  columnsError?: boolean;
  /** After rules are saved, parent may switch to the Rules tab. */
  onRulesAdded?: (count: number) => void;
};

export function SuggestRulesPanel({
  selectedTable,
  selectedDs,
  selectedConnectionId,
  tableColumns,
  columnsLoading,
  columnsError,
  onRulesAdded,
}: SuggestRulesPanelProps) {
  const [mode, setMode] = React.useState<"live" | "prompt" | "odcs" | "file">("live");
  const [uploadFile, setUploadFile] = React.useState<File | null>(null);
  const [promptText, setPromptText] = React.useState(
    "Ensure keys are never null, timestamps are fresh within 60 minutes and not in the future, no scalar 32767 sentinels, and no SCD2 overlaps.",
  );
  const [odcsText, setOdcsText] = React.useState(
    `version: "3.0.0"\nname: Standard Table Contract\nschema:\n  - name: ${selectedTable || "sensor_table"}\n    properties:\n      - name: id\n        primaryKey: true\nslaProperties:\n  - property: latency\n    value: 60\n    unit: min\n    element: collection_time`,
  );
  const [generateResp, setGenerateResp] = React.useState<SuggestRulesGenerateResp | null>(null);
  const [previewRules, setPreviewRules] = React.useState<SuggestedRule[]>([]);
  const [expandedPreviewId, setExpandedPreviewId] = React.useState<string | null>(null);
  const [editJsonIndex, setEditJsonIndex] = React.useState<number | null>(null);
  const [editJsonText, setEditJsonText] = React.useState("");

  const selectionKey = `${selectedDs}\0${selectedTable}\0${selectedConnectionId ?? ""}`;
  const prevSelectionKey = React.useRef(selectionKey);

  React.useEffect(() => {
    if (prevSelectionKey.current === selectionKey) return;
    prevSelectionKey.current = selectionKey;
    setUploadFile(null);
    setGenerateResp(null);
    setPreviewRules([]);
    setExpandedPreviewId(null);
    setEditJsonIndex(null);
    setEditJsonText("");
  }, [selectionKey]);

  const addToTableMut = useMutation({
    mutationFn: () => {
      if (!selectedTable || previewRules.length === 0) {
        throw new Error("No suggested rules to add.");
      }
      return addSuggestedRulesToTable({
        datasource: selectedDs,
        tableName: selectedTable,
        connectionId: selectedConnectionId,
        rules: previewRules,
      });
    },
    onSuccess: (data) => {
      const count = data.count ?? previewRules.length;
      setPreviewRules([]);
      setGenerateResp(null);
      setExpandedPreviewId(null);
      setEditJsonIndex(null);
      onRulesAdded?.(count);
      toast({
        title: "Rules added to table",
        description: `${count} rule${count !== 1 ? "s" : ""} saved. View them on the Rules tab.`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "Could not add rules", description: errMsg(e), variant: "destructive" }),
  });

  const suggestMut = useMutation({
    mutationFn: () => {
      if (!uploadFile || !selectedTable) throw new Error("Select a file and table first.");
      return suggestRulesGenerate({
        file: uploadFile,
        tableName: selectedTable,
        datasource: selectedDs,
        connectionId: selectedConnectionId,
        tableColumns,
      });
    },
    onSuccess: (resp) => {
      setGenerateResp(resp);
      setPreviewRules(resp.suggested_rules ?? []);
      setExpandedPreviewId(null);
      toast({
        title: "Rules suggested",
        description: resp.schema_match
          ? `${resp.schema_match.matched_columns.length} matched column(s); ${resp.suggested_rules?.length ?? 0} rules.`
          : `${resp.suggested_rules?.length ?? 0} rules from file profiling.`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "Suggest rules failed", description: errMsg(e), variant: "destructive" }),
  });

  const liveProfileMut = useMutation({
    mutationFn: () => {
      if (!selectedTable) throw new Error("Select a table first.");
      return profileLiveTable({
        tableName: selectedTable,
        datasource: selectedDs,
        connectionId: selectedConnectionId,
      });
    },
    onSuccess: (resp) => {
      setGenerateResp(resp);
      setPreviewRules(resp.suggested_rules ?? []);
      setExpandedPreviewId(null);
      toast({
        title: "Live table profiled",
        description: `Generated ${resp.suggested_rules?.length ?? 0} DQX/IoT rule suggestions from live data.`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "Live profiling failed", description: errMsg(e), variant: "destructive" }),
  });

  const promptMut = useMutation({
    mutationFn: () => {
      if (!selectedTable || !promptText.trim()) throw new Error("Enter requirements and select a table.");
      return generateRulesFromPrompt({
        prompt: promptText,
        tableName: selectedTable,
        datasource: selectedDs,
        connectionId: selectedConnectionId,
        columns: tableColumns,
      });
    },
    onSuccess: (resp) => {
      setGenerateResp(resp);
      setPreviewRules(resp.suggested_rules ?? []);
      setExpandedPreviewId(null);
      toast({
        title: "Rules synthesized",
        description: `Compiled ${resp.suggested_rules?.length ?? 0} rules from your prompt.`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "Prompt synthesis failed", description: errMsg(e), variant: "destructive" }),
  });

  const odcsMut = useMutation({
    mutationFn: () =>
      importOdcsContract({
        contractText: odcsText,
        tableName: selectedTable,
        columns: tableColumns,
      }),
    onSuccess: (resp) => {
      setGenerateResp(resp);
      setPreviewRules(resp.suggested_rules ?? []);
      setExpandedPreviewId(null);
      toast({
        title: "ODCS Contract parsed",
        description: `Generated ${resp.suggested_rules?.length ?? 0} schema & SLA rules.`,
      });
    },
    onError: (e: unknown) =>
      toast({ title: "ODCS import failed", description: errMsg(e), variant: "destructive" }),
  });

  const canSuggest =
    !!uploadFile &&
    !!selectedTable &&
    !suggestMut.isPending &&
    !columnsLoading &&
    tableColumns.length > 0 &&
    !columnsError;

  const mappingRows = generateResp?.schema_match ? buildColumnMappingRows(generateResp.schema_match) : [];

  return (
    <div className="grid h-full grid-rows-[auto_1fr] gap-3.5">
      <Card className="bento-card shadow-none overflow-hidden">
        <CardHeader className="pb-2.5 bg-gradient-to-r from-sky-50/70 via-white to-teal-50/60 border-b border-slate-100">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AnalyticsSearchIcon className="h-7 w-7" />
              <CardTitle className="text-sm font-bold text-slate-900">AI Rule Copilot &amp; Contract Studio</CardTitle>
            </div>
            <span className="rounded-full bg-sky-100/80 text-sky-700 border border-sky-200/70 px-2.5 py-0.5 text-[10px] font-semibold">
              4 Synthesis Modes
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Profile the live warehouse table without CSV exports, synthesize rules from English, import an ODCS contract, or upload CSV/Excel.
          </p>
        </CardHeader>
        <CardContent className="space-y-3 pt-4">
          <Tabs value={mode} onValueChange={(v) => setMode(v as typeof mode)}>
            <TabsList className="grid w-full grid-cols-4 h-9">
              <TabsTrigger value="live" className="text-xs">Live Table Profile</TabsTrigger>
              <TabsTrigger value="prompt" className="text-xs">Natural Language</TabsTrigger>
              <TabsTrigger value="odcs" className="text-xs">ODCS Contract</TabsTrigger>
              <TabsTrigger value="file" className="text-xs">CSV / Excel</TabsTrigger>
            </TabsList>

            <TabsContent value="live" className="pt-2">
              <div className="flex items-center justify-between gap-3 rounded-2xl bento-aura-cyan p-4 border border-sky-200/60">
                <p className="text-xs text-slate-700 leading-relaxed">
                  Queries bounded live statistics directly on <strong>{selectedTable || "selected table"}</strong> to auto-detect keys, SCD2 intervals, timestamps, arrays, sentinels, and bounds.
                </p>
                <Button onClick={() => liveProfileMut.mutate()} disabled={!selectedTable || liveProfileMut.isPending} className="shrink-0">
                  {liveProfileMut.isPending ? (
                    <>
                      <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
                      Profiling Table…
                    </>
                  ) : (
                    "Profile Live Table"
                  )}
                </Button>
              </div>
            </TabsContent>

            <TabsContent value="prompt" className="pt-2 space-y-2.5">
              <div className="flex flex-wrap gap-1.5">
                {[
                  "Primary keys never null",
                  "Freshness within 60m",
                  "No negative amounts",
                  "No 32767 sentinels",
                ].map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => setPromptText((prev) => (prev.trim() ? `${prev.trim()}, ${chip.toLowerCase()}` : chip))}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-sky-50 hover:text-sky-700 hover:border-sky-200 transition-colors"
                  >
                    + {chip}
                  </button>
                ))}
              </div>
              <Textarea
                rows={3}
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                placeholder="Describe rules in plain English (e.g. Ensure hardware_id is never null, collection_time fresh within 30 minutes, no gaps per hardware_id)..."
                className="text-xs"
              />
              <div className="flex justify-end">
                <Button onClick={() => promptMut.mutate()} disabled={!selectedTable || !promptText.trim() || promptMut.isPending} size="sm">
                  <SendMicroIcon className="h-3.5 w-3.5 mr-1.5" />
                  {promptMut.isPending ? "Compiling…" : "Generate from Prompt"}
                </Button>
              </div>
            </TabsContent>

            <TabsContent value="odcs" className="pt-2 space-y-2">
              <Textarea
                rows={5}
                value={odcsText}
                onChange={(e) => setOdcsText(e.target.value)}
                className="font-mono text-xs"
                placeholder="Paste Open Data Contract Standard (ODCS v3 YAML/JSON)..."
              />
              <div className="flex justify-end">
                <Button onClick={() => odcsMut.mutate()} disabled={!odcsText.trim() || odcsMut.isPending} size="sm">
                  {odcsMut.isPending ? "Parsing…" : "Generate Contract & SLA Rules"}
                </Button>
              </div>
            </TabsContent>

            <TabsContent value="file" className="pt-2 grid grid-cols-1 gap-3 lg:grid-cols-[1fr_auto]">
              <Input
                type="file"
                accept=".csv,.xlsx,.xls"
                onChange={(e) => {
                  setUploadFile(e.target.files?.[0] ?? null);
                  setGenerateResp(null);
                  setPreviewRules([]);
                }}
              />
              <Button onClick={() => suggestMut.mutate()} disabled={!canSuggest}>
                {suggestMut.isPending ? (
                  <>
                    <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
                    Profiling…
                  </>
                ) : (
                  "Suggest rules"
                )}
              </Button>
            </TabsContent>
          </Tabs>
        </CardContent>
        {columnsLoading && mode === "file" && (
          <CardContent className="pt-0 text-xs text-muted-foreground">Loading table columns…</CardContent>
        )}
        {!columnsLoading && tableColumns.length === 0 && mode === "file" && (
          <CardContent className="pt-0 text-xs text-amber-700 dark:text-amber-300">
            Column metadata is not available for file matching. Use Live Table Profile or Prompt mode instead.
          </CardContent>
        )}
      </Card>

      <Card className="min-h-0 shadow-none flex flex-col">
        <CardHeader className="pb-2 shrink-0">
          <CardTitle className="text-sm">Suggested rules (preview)</CardTitle>
          <p className="text-xs text-muted-foreground">Add suggestions directly to this table&apos;s rule list</p>
        </CardHeader>
        <CardContent className="min-h-0 flex-1 flex flex-col gap-4 overflow-y-auto">
          {!generateResp && (
            <div className="text-sm text-muted-foreground">
              Upload a sample file and run profiling to see suggested rules.
            </div>
          )}

          {generateResp?.schema_match && (
            <>
              <SchemaMatchSummary schema={generateResp.schema_match} />
              <MatchScoreCard schema={generateResp.schema_match} />
              <SuggestRulesColumnGrid rows={mappingRows} />
            </>
          )}

          {generateResp && (
            <div className="flex items-center justify-between gap-2 flex-wrap shrink-0">
              <div className="text-xs text-muted-foreground">
                {generateResp.profile_summary ? `${generateResp.profile_summary} · ` : ""}
                {previewRules.length} rule{previewRules.length !== 1 ? "s" : ""}
              </div>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  onClick={() => addToTableMut.mutate()}
                  disabled={previewRules.length === 0 || addToTableMut.isPending}
                >
                  {addToTableMut.isPending ? (
                    <>
                      <RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" />
                      Adding…
                    </>
                  ) : (
                    "Add to table rules"
                  )}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  className="text-destructive hover:text-destructive hover:bg-destructive/10"
                  onClick={() => {
                    setPreviewRules([]);
                    setGenerateResp(null);
                    setExpandedPreviewId(null);
                    setEditJsonIndex(null);
                    toast({ title: "Cleared", description: "Preview rules removed." });
                  }}
                  disabled={previewRules.length === 0}
                >
                  <Trash2 className="h-3.5 w-3.5 mr-1.5" />
                  Delete all
                </Button>
              </div>
            </div>
          )}

          {generateResp && (
            <SuggestRulesRulePreview
              rules={previewRules}
              expandedId={expandedPreviewId}
              editIndex={editJsonIndex}
              editText={editJsonText}
              onExpand={setExpandedPreviewId}
              onStartEdit={(idx, rule) => {
                setExpandedPreviewId(String(rule.rule_id ?? `Suggested-${idx + 1}`));
                setEditJsonIndex(idx);
                setEditJsonText(JSON.stringify(rule, null, 2));
              }}
              onEditTextChange={setEditJsonText}
              onSaveEdit={() => {
                if (editJsonIndex === null) return;
                try {
                  const parsed = JSON.parse(editJsonText) as SuggestedRule;
                  setPreviewRules((prev) => {
                    const next = [...prev];
                    if (editJsonIndex < next.length) next[editJsonIndex] = parsed;
                    return next;
                  });
                  setEditJsonIndex(null);
                  setExpandedPreviewId(null);
                  toast({ title: "Rule updated" });
                } catch (e) {
                  toast({
                    title: "Invalid JSON",
                    description: e instanceof Error ? e.message : "Parse error",
                    variant: "destructive",
                  });
                }
              }}
              onCancelEdit={() => {
                setEditJsonIndex(null);
                setExpandedPreviewId(null);
                setEditJsonText("");
              }}
              onDelete={(idx) => {
                setPreviewRules((prev) => prev.filter((_, i) => i !== idx));
                setEditJsonIndex(null);
              }}
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
