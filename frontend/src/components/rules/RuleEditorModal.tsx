import * as React from "react";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useFormContext } from "react-hook-form";

import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Calendar } from "@/components/ui/calendar";
import { format, subDays, startOfToday } from "date-fns";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { toast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { ChevronDown, GripVertical, Minus, Plus, Calendar as CalendarIcon, X, Layers, Info } from "lucide-react";
import { apiPostJson } from "@/lib/api";
import { SqlAutocompleteEditor } from "./SqlAutocompleteEditor";
import { SqlQueryEditor, type AssertionConfig } from "./SqlQueryEditor";
import { DynamicSqlPreviewPanel } from "./DynamicSqlPreviewPanel";
import { DynamicSqlParameterHints } from "./DynamicSqlParameterHints";
import { missingSqlPlaceholders, sqlUsesDynamicParameters } from "@/lib/dynamicRuleSqlMeta";
import {
  ConfigImportPanel,
  DEFAULT_GE_YAML,
} from "@/features/config-import/ConfigImportPanel";

import {
  GE_CATEGORIES,
  GreatExpectationsCategory,
  GreatExpectationsRuleDef,
  RuleFieldDef,
  SPARK_DATA_TYPES,
  getRuleDef,
  getRulesByCategory,
} from "@/features/rules/geRuleRegistry";
import { getFieldHint, getRuleDescription, type FieldHint } from "@/features/rules/ruleFieldHints";

export type Severity = "Low" | "Medium" | "High";

export interface ColumnMetadata {
  name: string;
  type: string;
  is_partition?: boolean;
  is_cluster?: boolean;
}

export type RuleLifecycleStatus = "DRAFT" | "ACTIVE" | "DISABLED" | "DEPRECATED";

export interface RuleEditorInitial {
  id?: string;
  category?: GreatExpectationsCategory;
  ruleId?: string;
  params?: Record<string, unknown>;
  severity?: Severity;
  weight?: number;
  scan_limit?: number | null;
  enabled?: boolean;
  lifecycle_status?: RuleLifecycleStatus;
  version?: number;
}

export interface RuleEditorResult {
  id: string;
  category: GreatExpectationsCategory;
  ruleId: string;
  params: Record<string, unknown>;
  severity: Severity;
  weight: number;
  scan_limit: number | null;
  enabled: boolean;
  lifecycle_status?: RuleLifecycleStatus;
}

function stableId(prefix = "R") {
  // UI-only unique-ish id
  return `${prefix}-${Math.floor(1000 + Math.random() * 9000)}`;
}

function fieldSchema(field: RuleFieldDef) {
  const minItems = field.minItems ?? 1;
  switch (field.type) {
    case "column":
    case "string":
    case "sql":
    case "dataType":
      return z.string().trim().min(1, "Required").max(4000);
    case "number":
      return z.coerce.number({ invalid_type_error: "Must be a number" });
    case "percent":
      return z.coerce.number().min(0, "Must be ≥ 0").max(1, "Must be ≤ 1");
    case "boolean":
      return z.coerce.boolean().optional();
    case "columns":
      return z.array(z.string().trim().min(1)).min(minItems, `Select at least ${minItems} column${minItems === 1 ? "" : "s"}`);
    case "stringList":
    case "dataTypeList":
      return z.array(z.string().trim().min(1)).min(minItems, `Add at least ${minItems} item${minItems === 1 ? "" : "s"}`);
    case "orderedColumns":
      return z.array(z.string().trim().min(1)).min(minItems, `Add at least ${minItems} column${minItems === 1 ? "" : "s"}`);
    case "datasource":
      return z.string().trim().min(1, "Required");
    case "keyValue":
      return z
        .union([
          z.array(z.object({ key: z.string().trim().min(1), value: z.string() })),
          z.record(z.string(), z.union([z.string(), z.number(), z.boolean()])),
        ])
        .optional();
    case "resultFormat":
      return z.enum(["BASIC", "SUMMARY", "COMPLETE"]).optional();
    default:
      return z.any();
  }
}

function buildSchema(ruleDef: GreatExpectationsRuleDef | undefined) {
  const categoryEnum = z.enum(GE_CATEGORIES as [GreatExpectationsCategory, ...GreatExpectationsCategory[]]);
  const base = z.object({
    category: categoryEnum,
    ruleId: z.string().min(1, "Select a rule"),
    params: z.record(z.any()),
    severity: z.enum(["Low", "Medium", "High"]),
    weight: z.coerce.number().min(0).max(100),
    scan_limit: z.coerce.number().nullable().optional(),
    enabled: z.boolean(),
    lifecycle_status: z.enum(["DRAFT", "ACTIVE", "DISABLED", "DEPRECATED"]).optional(),
    rule_id: z.string().min(1, "Required"),
  });

  if (!ruleDef) return base;

  const isSingleSourceCustomSql = ruleDef.id === "UnexpectedRowsExpectation" || ruleDef.id === "QueryExpectations";
  const requiredFields = isSingleSourceCustomSql ? ruleDef.required.filter((f) => f.name !== "datasource") : ruleDef.required;
  const optionalFields = ruleDef.optional ?? [];
  const paramsShape: Record<string, z.ZodTypeAny> = {};

  for (const f of requiredFields) paramsShape[f.name] = fieldSchema(f);
  for (const f of optionalFields) {
    if (f.name === "condition_parser" || f.name === "row_condition" || f.type === "string") {
      paramsShape[f.name] = z.string().trim().optional();
    } else {
      paramsShape[f.name] = fieldSchema(f).optional();
    }
  }

  return base.extend({
    params: z.object(paramsShape).passthrough(),
  });
}

function normalizeDefaults(ruleDef: GreatExpectationsRuleDef | undefined, params: Record<string, unknown> | undefined) {
  const p = { ...(params ?? {}) };
  const fields = [...(ruleDef?.required ?? []), ...(ruleDef?.optional ?? [])];

  const hasColumnsField = fields.some((f) => f.name === "columns");
  if (hasColumnsField && p.column !== undefined && (p.columns === undefined || !Array.isArray(p.columns))) {
    p.columns = typeof p.column === "string" ? [p.column] : Array.isArray(p.column) ? p.column : [];
    delete p.column;
  }

  const hasColumnField = fields.some((f) => f.name === "column" && f.type === "column");
  if (hasColumnField && p.columns !== undefined && Array.isArray(p.columns) && p.columns.length > 0 && p.column === undefined) {
    p.column = p.columns[0];
    delete p.columns;
  }

  for (const f of fields) {
    if (!f || p[f.name] !== undefined) continue;
    if (f.name === "meta" && f.type === "keyValue") {
      p[f.name] = {};
    } else if (f.type === "columns" || f.type === "stringList" || f.type === "dataTypeList" || f.type === "orderedColumns" || f.type === "keyValue") {
      p[f.name] = [];
    } else if (f.type === "boolean") {
      p[f.name] = false;
    } else if (f.type === "sql" || f.type === "string" || f.type === "column" || f.type === "dataType" || f.type === "datasource") {
      p[f.name] = "";
    }
  }

  return p;
}

function FieldHintIcon({ hint }: { hint: FieldHint }) {
  if (!hint.description && !hint.format && !hint.example) return null;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex h-5 w-5 items-center justify-center rounded-full text-muted-foreground hover:text-foreground hover:bg-muted/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label="Field help"
        >
          <Info className="h-3.5 w-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80 space-y-2 text-sm" align="start">
        {hint.description ? <p className="text-foreground leading-snug">{hint.description}</p> : null}
        {hint.format ? (
          <p className="text-muted-foreground leading-snug">
            <span className="font-medium text-foreground">Format: </span>
            {hint.format}
          </p>
        ) : null}
        {hint.example ? (
          <p className="text-muted-foreground leading-snug">
            <span className="font-medium text-foreground">Example: </span>
            <code className="rounded bg-muted px-1 py-0.5 text-xs">{hint.example}</code>
          </p>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

function FieldLabelWithHint({ label, hint }: { label: string; hint: FieldHint | null }) {
  return (
    <div className="flex items-center gap-1.5">
      <FormLabel className="font-semibold text-sm">{label}</FormLabel>
      {hint ? <FieldHintIcon hint={hint} /> : null}
    </div>
  );
}

function MultiSelect({
  value,
  onChange,
  options,
  placeholder,
}: {
  value: string[];
  onChange: (val: string[]) => void;
  options: string[];
  placeholder: string;
}) {
  const [open, setOpen] = React.useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" role="combobox" aria-expanded={open} className="w-full justify-between h-auto min-h-10 py-1.5 px-3">
          <div className="flex flex-wrap gap-1">
            {value.length > 0 ? (
              value.map((v) => (
                <Badge key={v} variant="secondary" className="mr-1">
                  {v}
                  <span
                    role="button"
                    tabIndex={0}
                    className="ml-1 rounded-full outline-none ring-offset-background focus:ring-2 focus:ring-ring focus:ring-offset-2 cursor-pointer"
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onChange(value.filter((i) => i !== v));
                      }
                    }}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                    }}
                    onClick={(e) => {
                      e.stopPropagation();
                      onChange(value.filter((i) => i !== v));
                    }}
                  >
                    <Minus className="h-3 w-3 text-muted-foreground hover:text-foreground" />
                  </span>
                </Badge>
              ))
            ) : (
              <span className="text-muted-foreground">{placeholder}</span>
            )}
          </div>
          <ChevronDown className="h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[var(--radix-popover-trigger-width)] p-0" align="start">
        <Command>
          <CommandInput placeholder="Search columns..." />
          <CommandList className="max-h-[200px]">
            <CommandEmpty>No column found.</CommandEmpty>
            <CommandGroup>
              {options.map((option) => (
                <CommandItem
                  key={option}
                  value={option}
                  onSelect={() => {
                    const isSelected = value.includes(option);
                    onChange(isSelected ? value.filter((i) => i !== option) : [...value, option]);
                  }}
                >
                  <div className={cn("mr-2 flex h-4 w-4 items-center justify-center rounded-sm border border-primary", value.includes(option) ? "bg-primary text-primary-foreground" : "opacity-50")}>
                    {value.includes(option) && <Plus className="h-4 w-4" />}
                  </div>
                  {option}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

function StringListEditor({ value, onChange, label, placeholder }: any) {
  const [input, setInput] = React.useState("");
  const list = Array.isArray(value) ? value : [];

  const add = () => {
    if (!input.trim()) return;
    onChange([...list, input.trim()]);
    setInput("");
  };

  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <Input placeholder={placeholder} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} />
        <Button type="button" size="icon" onClick={add}>
          <Plus className="h-4 w-4" />
        </Button>
      </div>
      <div className="flex flex-wrap gap-1">
        {list.map((item, idx) => (
          <Badge key={idx} variant="secondary">
            {item}
            <button onClick={() => onChange(list.filter((_, i) => i !== idx))} className="ml-1 hover:text-destructive">
              <Minus className="h-3 w-3" />
            </button>
          </Badge>
        ))}
      </div>
    </div>
  );
}

function KeyValueEditor({ value, onChange }: any) {
  const pairs = Array.isArray(value) ? value : [];
  const [k, setK] = React.useState("");
  const [v, setV] = React.useState("");

  const add = () => {
    if (!k.trim()) return;
    onChange([...pairs, { key: k.trim(), value: v.trim() }]);
    setK("");
    setV("");
  };

  const onKeyDownAdd = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      add();
    }
  };

  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        <Input placeholder="Key" value={k} onChange={(e) => setK(e.target.value)} onKeyDown={onKeyDownAdd} />
        <Input placeholder="Value" value={v} onChange={(e) => setV(e.target.value)} onKeyDown={onKeyDownAdd} />
      </div>
      <Button type="button" variant="outline" className="w-full" onClick={add}>
        <Plus className="h-4 w-4 mr-2" /> Add Pair
      </Button>
      <div className="grid gap-1">
        {pairs.map((p, idx) => (
          <div key={idx} className="flex items-center justify-between text-xs p-2 border rounded-md bg-muted/40">
            <span className="font-mono">
              {p.key}: {p.value}
            </span>
            <button onClick={() => onChange(pairs.filter((_, i) => i !== idx))} className="text-muted-foreground hover:text-destructive">
              <Minus className="h-3 w-3" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function metaValueToObject(value: unknown): Record<string, string> {
  if (Array.isArray(value)) {
    const out: Record<string, string> = {};
    for (const el of value) {
      if (el && typeof el === "object" && "key" in el && (el as { key: string }).key) {
        out[String((el as { key: string }).key)] = String((el as { value?: unknown }).value ?? "");
      }
    }
    return out;
  }
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([k, v]) => [k, String(v ?? "")]));
  }
  return {};
}

function MetaEditor({
  value,
  onChange,
  isDynamicSql,
  columnMetadata,
}: {
  value: any;
  onChange: (v: any) => void;
  isDynamicSql?: boolean;
  columnMetadata?: ColumnMetadata[];
}) {
  const form = useFormContext();
  const sql = (form.watch("params.sql") as string | undefined) || "";
  const usesParams = sqlUsesDynamicParameters(sql);
  const metaObj = metaValueToObject(value);
  const pairs = Object.entries(metaObj).map(([key, val]) => ({ key, value: val }));

  const missingParams = React.useMemo(() => {
    if (!isDynamicSql || !usesParams) return [];
    return missingSqlPlaceholders(sql, metaObj);
  }, [isDynamicSql, usesParams, sql, metaObj]);

  if (isDynamicSql && !usesParams) {
    return (
      <p className="text-[11px] text-muted-foreground">
        Optional. Add <code className="font-mono text-[10px]">{`{{name}}`}</code> in SQL to use parameter settings here.
      </p>
    );
  }

  function applyTemplate() {
    onChange({
      ...metaObj,
      sql_engine_version: "1",
      parameter_schema: JSON.stringify(
        {
          run_date: { type: "date", required: true },
          country: { type: "string", required: false },
        },
        null,
        0,
      ),
      default_parameters: JSON.stringify({ run_date: "current_date-1" }),
    });
  }

  return (
    <div className="space-y-2">
      {isDynamicSql && usesParams ? (
        <DynamicSqlParameterHints sql={sql} metaRaw={value} columnMetadata={columnMetadata} />
      ) : null}
      {isDynamicSql && missingParams.length > 0 ? (
        <p className="text-[11px] text-amber-700 dark:text-amber-300">
          Not configured:{" "}
          {missingParams.map((p, i) => (
            <React.Fragment key={p}>
              {i > 0 ? ", " : null}
              <code className="font-mono text-[10px]">{`{{${p}}}`}</code>
            </React.Fragment>
          ))}
        </p>
      ) : null}
      <KeyValueEditor
        value={pairs}
        onChange={(nextPairs: any[]) => {
          const obj: Record<string, string> = {};
          nextPairs.forEach((p) => {
            if (p.key) obj[p.key] = p.value;
          });
          onChange(obj);
        }}
      />
      {isDynamicSql ? (
        <Button type="button" variant="outline" size="sm" className="w-fit" onClick={applyTemplate}>
          Insert dynamic SQL meta template
        </Button>
      ) : null}
    </div>
  );
}

// --- Partition Filter Feature ---

type PartitionOperator = "eq" | "neq" | "in" | "not_in" | "gt" | "lt" | "between";
type QuickOption = "latest" | "today" | "yesterday" | "last7" | "last30" | "custom_date" | "custom_range";

const PARTITION_OPERATORS = [
  { label: "Is equal to", value: "eq" as PartitionOperator },
  { label: "Is not equal to", value: "neq" as PartitionOperator },
  { label: "Is one of", value: "in" as PartitionOperator },
  { label: "Is not one of", value: "not_in" as PartitionOperator },
  { label: "After", value: "gt" as PartitionOperator },
  { label: "Before", value: "lt" as PartitionOperator },
  { label: "Between", value: "between" as PartitionOperator },
];

const QUICK_OPTIONS = [
  { label: "Latest Partition", value: "latest" as QuickOption },
  { label: "Today", value: "today" as QuickOption },
  { label: "Yesterday", value: "yesterday" as QuickOption },
  { label: "Last 7 Days", value: "last7" as QuickOption },
  { label: "Last 30 Days", value: "last30" as QuickOption },
  { label: "Custom Date", value: "custom_date" as QuickOption },
  { label: "Custom Range", value: "custom_range" as QuickOption },
];

function quoteSqlLiteral(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return "''";
  if (
    (trimmed.startsWith("'") && trimmed.endsWith("'")) ||
    (trimmed.startsWith('"') && trimmed.endsWith('"'))
  ) {
    return trimmed;
  }
  return `'${trimmed.replace(/'/g, "''")}'`;
}

function generatePartitionSql(col: string, op: PartitionOperator, quick: QuickOption, dates: Date[], manualValue: string, isDateType: boolean) {
  if (!col) return "";

  // String/number partitions: typed Values win over "Latest Partition" preset.
  if (!isDateType && manualValue.trim()) {
    const v = manualValue.trim();
    if (op === "eq") return `${col} = ${quoteSqlLiteral(v)}`;
    if (op === "neq") return `${col} != ${quoteSqlLiteral(v)}`;
    if (op === "gt") return `${col} > ${quoteSqlLiteral(v)}`;
    if (op === "lt") return `${col} < ${quoteSqlLiteral(v)}`;
    if (op === "in") {
      const parts = v.split(",").map((s) => quoteSqlLiteral(s)).join(", ");
      return `${col} IN (${parts})`;
    }
    if (op === "not_in") {
      const parts = v.split(",").map((s) => quoteSqlLiteral(s)).join(", ");
      return `${col} NOT IN (${parts})`;
    }
    if (op === "between") {
      const [v1, v2] = v.split(",").map((s) => s.trim());
      if (v1 && v2) return `${col} BETWEEN ${quoteSqlLiteral(v1)} AND ${quoteSqlLiteral(v2)}`;
    }
    return "";
  }

  const wrap = isDateType ? `DATE(${col})` : col;
  const fmt = (d: Date) => format(d, "yyyy-MM-dd");

  if (quick === "latest") {
    // For latest, we usually want equality, but let's support GT/LT if they really want it
    if (op === "between") return `${wrap} = '{{ LATEST_PARTITION:${col} }}'`; // Between doesn't make sense for latest
    const sqlOp = op === "eq" ? "=" : op === "neq" ? "!=" : op === "gt" ? ">" : op === "lt" ? "<" : op === "in" ? "IN" : op === "not_in" ? "NOT IN" : "=";
    return `${wrap} ${sqlOp} ${op === "in" || op === "not_in" ? "('" : "'"}{{ LATEST_PARTITION:${col} }}${op === "in" || op === "not_in" ? "')" : "'"}`;
  }

  if (quick === "today") {
    const d = fmt(startOfToday());
    if (op === "between") return `${wrap} BETWEEN '${d}' AND '${d}'`;
    const sqlOp = op === "eq" ? "=" : op === "neq" ? "!=" : op === "gt" ? ">" : op === "lt" ? "<" : "=";
    return `${wrap} ${sqlOp} '${d}'`;
  }

  if (quick === "yesterday") {
    const d = fmt(subDays(startOfToday(), 1));
    if (op === "between") return `${wrap} BETWEEN '${d}' AND '${d}'`;
    const sqlOp = op === "eq" ? "=" : op === "neq" ? "!=" : op === "gt" ? ">" : op === "lt" ? "<" : "=";
    return `${wrap} ${sqlOp} '${d}'`;
  }
  if (quick === "last7") return `${wrap} BETWEEN '${fmt(subDays(startOfToday(), 7))}' AND '${fmt(startOfToday())}'`;
  if (quick === "last30") return `${wrap} BETWEEN '${fmt(subDays(startOfToday(), 30))}' AND '${fmt(startOfToday())}'`;

  if (!isDateType) {
    return "";
  }

  // Date/Timestamp custom
  if (op === "eq") return `${wrap} = '${fmt(dates[0] || startOfToday())}'`;
  if (op === "neq") return `${wrap} != '${fmt(dates[0] || startOfToday())}'`;
  if (op === "gt") return `${wrap} > '${fmt(dates[0] || startOfToday())}'`;
  if (op === "lt") return `${wrap} < '${fmt(dates[0] || startOfToday())}'`;
  if (op === "between") {
    const d1 = dates[0] || startOfToday();
    const d2 = dates[1] || d1;
    return `${wrap} BETWEEN '${fmt(d1)}' AND '${fmt(d2)}'`;
  }
  if (op === "in" || op === "not_in") {
    const list = dates.map(d => `'${fmt(d)}'`).join(", ");
    return `${wrap} ${op === "in" ? "IN" : "NOT IN"} (${list})`;
  }

  return "";
}

function PartitionFilterEditor({
  columnMetadata,
  onConditionChange
}: {
  columnMetadata?: ColumnMetadata[],
  onConditionChange: (cond: string) => void
}) {
  const [selectedCol, setSelectedCol] = React.useState<string>("");
  const [operator, setOperator] = React.useState<PartitionOperator>("eq");
  const [quickOption, setQuickOption] = React.useState<QuickOption>("latest");
  const [selectedDates, setSelectedDates] = React.useState<Date[]>([startOfToday()]);
  const [manualValue, setManualValue] = React.useState("");

  const partitions = React.useMemo(() => columnMetadata?.filter(m => m.is_partition) ?? [], [columnMetadata]);
  const colInfo = React.useMemo(() => partitions.find(p => p.name === selectedCol), [selectedCol, partitions]);
  const isDateType = colInfo?.type?.toUpperCase().includes("DATE") || colInfo?.type?.toUpperCase().includes("TIMESTAMP");

  // Reset operator/dates when quick option changes to something that pre-defines them
  React.useEffect(() => {
    if (quickOption === "latest") setOperator("eq");
    if (quickOption === "today") {
      setOperator("eq");
      setSelectedDates([startOfToday()]);
    }
    if (quickOption === "yesterday") {
      setOperator("eq");
      setSelectedDates([subDays(startOfToday(), 1)]);
    }
    if (quickOption === "last7") {
      setOperator("between");
      setSelectedDates([subDays(startOfToday(), 7), startOfToday()]);
    }
    if (quickOption === "last30") {
      setOperator("between");
      setSelectedDates([subDays(startOfToday(), 30), startOfToday()]);
    }
  }, [quickOption]);

  React.useEffect(() => {
    if (selectedCol) {
      const sql = generatePartitionSql(selectedCol, operator, quickOption, selectedDates, manualValue, !!isDateType);
      onConditionChange(sql);
    }
  }, [selectedCol, operator, quickOption, selectedDates, manualValue, isDateType]);

  if (partitions.length === 0) return null;

  return (
    <div className="space-y-4 p-4 rounded-xl border bg-slate-50/50 dark:bg-slate-900/20 border-blue-100/50">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Badge variant="outline" className="bg-blue-500 text-white border-none h-5 px-1.5"><Layers className="h-3 w-3 mr-1" /> Partition</Badge>
          <h4 className="text-sm font-bold text-slate-900 dark:text-slate-100 uppercase tracking-tight">Smart Filter</h4>
        </div>
        {selectedCol && (
          <Button variant="ghost" size="sm" className="h-7 text-[10px] text-muted-foreground hover:text-destructive" onClick={() => {
            setSelectedCol("");
            onConditionChange("");
          }}>
            <X className="h-3 w-3 mr-1" /> Reset
          </Button>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="space-y-1.5">
          <Label className="text-[11px] font-bold text-slate-500 uppercase">Column</Label>
          <Select value={selectedCol} onValueChange={setSelectedCol}>
            <SelectTrigger className="bg-white dark:bg-slate-950">
              <SelectValue placeholder="Select column" />
            </SelectTrigger>
            <SelectContent>
              {partitions.map(p => (
                <SelectItem key={p.name} value={p.name}>{p.name} <span className="text-[10px] text-muted-foreground ml-1">({p.type})</span></SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5">
          <Label className="text-[11px] font-bold text-slate-500 uppercase">Operator</Label>
          <Select
            value={operator}
            onValueChange={(v) => {
              setOperator(v as PartitionOperator);
              if (quickOption !== "custom_date" && quickOption !== "custom_range" && quickOption !== "latest") {
                setQuickOption("custom_date");
              }
            }}
          >
            <SelectTrigger className="bg-white dark:bg-slate-950">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PARTITION_OPERATORS.map(op => (
                <SelectItem key={op.value} value={op.value}>{op.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {selectedCol && (
        <div className="pt-2 border-t border-slate-200 dark:border-slate-800 space-y-4">
          {isDateType ? (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {QUICK_OPTIONS.map(opt => (
                  <Badge
                    key={opt.value}
                    variant={quickOption === opt.value ? "default" : "outline"}
                    className={cn("cursor-pointer px-3 py-1 text-[11px] transition-all", quickOption === opt.value ? "bg-blue-600" : "hover:bg-blue-50")}
                    onClick={() => setQuickOption(opt.value)}
                  >
                    {opt.label}
                  </Badge>
                ))}
              </div>

              {(quickOption === "custom_date" || quickOption === "custom_range" || operator === "in" || operator === "not_in") && (
                <div className="flex flex-col gap-3">
                  <Label className="text-[11px] font-bold text-slate-500 uppercase">Date Selection</Label>
                  <div className="flex flex-wrap gap-3 items-center">
                    {operator === "between" || quickOption === "custom_range" ? (
                      <>
                        <DatePicker value={selectedDates[0]} onChange={(d) => setSelectedDates([d!, selectedDates[1] || d!])} />
                        <span className="text-sm font-medium text-slate-400">to</span>
                        <DatePicker value={selectedDates[1]} onChange={(d) => setSelectedDates([selectedDates[0] || d!, d!])} />
                      </>
                    ) : (operator === "in" || operator === "not_in") ? (
                      <MultiDatePicker values={selectedDates} onChange={setSelectedDates} />
                    ) : (
                      <DatePicker value={selectedDates[0]} onChange={(d) => setSelectedDates([d!])} />
                    )}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-1.5">
              <Label className="text-[11px] font-bold text-slate-500 uppercase">Values {operator === "between" ? "(comma separated)" : ""}</Label>
              <SqlAutocompleteEditor
                value={manualValue}
                onChange={setManualValue}
                placeholder="e.g. beam or 'value1', 'value2' for IN"
                availableColumns={partitions.map(p => p.name)}
                mode="filter"
                className="bg-white dark:bg-slate-950"
                hideHint
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function DatePicker({ value, onChange }: { value?: Date, onChange: (d: Date | undefined) => void }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" className={cn("w-[160px] justify-start text-left font-normal h-9 bg-white dark:bg-slate-950", !value && "text-muted-foreground")}>
          <CalendarIcon className="mr-2 h-4 w-4" />
          {value ? format(value, "yyyy-MM-dd") : <span>Pick date</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <Calendar mode="single" selected={value} onSelect={onChange} initialFocus />
      </PopoverContent>
    </Popover>
  );
}

function MultiDatePicker({ values, onChange }: { values: Date[], onChange: (d: Date[]) => void }) {
  return (
    <div className="flex flex-wrap gap-2 items-center">
      {values.map((v, i) => (
        <Badge key={i} variant="secondary" className="gap-1 px-2 py-1">
          {format(v, "yyyy-MM-dd")}
          <X className="h-3 w-3 cursor-pointer" onClick={() => onChange(values.filter((_, idx) => idx !== i))} />
        </Badge>
      ))}
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="outline" size="sm" className="h-8 rounded-full border-dashed bg-white dark:bg-slate-950">
            <Plus className="h-3 w-3 mr-1" /> Add Date
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-auto p-0" align="start">
          <Calendar mode="single" onSelect={(d) => d && onChange([...values, d])} initialFocus />
        </PopoverContent>
      </Popover>
    </div>
  );
}

function FieldRenderer({
  field,
  columns,
  columnMetadata,
  datasources,
  availableTables,
  tableDatasource,
  connectionIdForQuery,
  onAssertionChange,
  initialAssertion,
  ruleId,
}: {
  field: RuleFieldDef;
  columns: string[];
  columnMetadata?: ColumnMetadata[];
  datasources: string[];
  availableTables: string[];
  tableDatasource: string;
  connectionIdForQuery?: string | null;
  onAssertionChange?: (config: AssertionConfig | null) => void;
  initialAssertion?: AssertionConfig | null;
  ruleId?: string;
}) {
  const metaMap = React.useMemo(() => {
    const m = new Map<string, ColumnMetadata>();
    columnMetadata?.forEach((c) => m.set(c.name, c));
    return m;
  }, [columnMetadata]);

  const { getValues, setValue } = useFormContext();
  const fieldHint = getFieldHint(field);

  return (
    <div className="h-full">
      <FormField
        name={`params.${field.name}` as any}
        render={({ field: rhf }) => {
          const v = rhf.value;

          return (
            <FormItem className="flex-1">
              <FieldLabelWithHint label={field.label} hint={fieldHint} />
              <FormControl>
                {(() => {
                  switch (field.type) {
                    case "column":
                      return (
                        <div className="space-y-2">
                          <Select value={(v as string) ?? ""} onValueChange={(nv) => rhf.onChange(nv)}>
                            <SelectTrigger className="h-10 shadow-sm border-muted-foreground/20">
                              <SelectValue placeholder="Select column" />
                            </SelectTrigger>
                            <SelectContent className="max-h-[300px]">
                              {(columns || []).length > 0 ? (
                                (columns || []).map((c) => {
                                  const meta = metaMap.get(c);
                                  return (
                                    <SelectItem key={c} value={c}>
                                      <div className="flex items-center gap-2">
                                        <span className="font-medium">{c}</span>
                                        {meta?.is_partition && (
                                          <Badge
                                            variant="secondary"
                                            className="text-[9px] h-4 bg-blue-50 text-blue-600 hover:bg-blue-50 border-blue-100 uppercase tracking-tighter"
                                          >
                                            Partition
                                          </Badge>
                                        )}
                                      </div>
                                    </SelectItem>
                                  );
                                })
                              ) : (
                                <div className="px-2 py-1.5 text-sm text-muted-foreground">No columns available</div>
                              )}
                            </SelectContent>
                          </Select>
                        </div>
                      );
                    case "columns":
                      return (
                        <div className="space-y-2">
                          <MultiSelect
                            value={Array.isArray(v) ? (v as string[]) : []}
                            onChange={(next) => rhf.onChange(next)}
                            options={columns || []}
                            placeholder={(columns || []).length > 0 ? "Select columns" : "No columns available"}
                          />
                        </div>
                      );
                    case "dataType": {
                      const selectedColumn = getValues("params.column") as string | undefined;
                      const columnTypeHint = selectedColumn ? metaMap.get(selectedColumn)?.type : undefined;
                      const currentType = (v as string) ?? "";
                      const typeOptions =
                        currentType && !SPARK_DATA_TYPES.includes(currentType as (typeof SPARK_DATA_TYPES)[number])
                          ? [currentType, ...SPARK_DATA_TYPES]
                          : [...SPARK_DATA_TYPES];
                      return (
                        <div className="space-y-2">
                          <Select value={currentType} onValueChange={(nv) => rhf.onChange(nv)}>
                            <SelectTrigger className="h-10 shadow-sm border-muted-foreground/20">
                              <SelectValue placeholder="Select data type" />
                            </SelectTrigger>
                            <SelectContent className="max-h-[300px]">
                              {typeOptions.map((t) => (
                                <SelectItem key={t} value={t}>
                                  {t}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                          {columnTypeHint && (
                            <p className="text-xs text-muted-foreground">
                              Column <span className="font-medium">{selectedColumn}</span> is currently{" "}
                              <span className="font-medium uppercase">{columnTypeHint}</span> in the catalog.
                            </p>
                          )}
                        </div>
                      );
                    }
                    case "dataTypeList":
                      return (
                        <div className="space-y-2">
                          <MultiSelect
                            value={Array.isArray(v) ? (v as string[]) : []}
                            onChange={(next) => rhf.onChange(next)}
                            options={[...SPARK_DATA_TYPES]}
                            placeholder="Select data types"
                          />
                        </div>
                      );
                    case "datasource":
                      return (
                        <Select value={(v as string) ?? ""} onValueChange={(nv) => rhf.onChange(nv)}>
                          <SelectTrigger className="h-10 shadow-sm border-muted-foreground/20">
                            <SelectValue placeholder="Select datasource" />
                          </SelectTrigger>
                          <SelectContent>
                            {(datasources || []).map((ds) => (
                              <SelectItem key={ds} value={ds}>
                                {ds}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      );
                    case "number":
                    case "percent":
                      return (
                        <Input
                          inputMode="decimal"
                          placeholder={field.placeholder}
                          value={v ?? ""}
                          onChange={(e) => rhf.onChange(e.target.value === "" ? undefined : e.target.value)}
                        />
                      );
                    case "boolean":
                      return (
                        <div className="flex h-10 items-center justify-between rounded-md border bg-muted/20 px-3">
                          <span className="text-sm text-muted-foreground">{v ? "True" : "False"}</span>
                          <Switch checked={!!v} onCheckedChange={rhf.onChange} />
                        </div>
                      );
                    case "sql":
                      return (
                        <div className="min-h-[200px] border rounded-md overflow-hidden focus-within:ring-1 focus-within:ring-primary transition-all">
                          <SqlQueryEditor
                            value={v ?? ""}
                            onChange={rhf.onChange}
                            availableColumns={columns || []}
                            availableTables={availableTables || []}
                            placeholder={field.placeholder || "Enter SQL query..."}
                            datasource={tableDatasource}
                            connectionId={connectionIdForQuery}
                            hideAssertion={ruleId !== "QueryExpectations"}
                            resolveDynamicSql={ruleId === "QueryExpectations"}
                            columnMetadata={columnMetadata}
                            onAssertionChange={onAssertionChange || (() => { })}
                            initialAssertion={initialAssertion || undefined}
                          />
                        </div>
                      );
                    case "stringList":
                    case "orderedColumns":
                      return <StringListEditor value={v} onChange={rhf.onChange} placeholder={field.placeholder} />;
                    case "keyValue":
                      if (field.name === "meta")
                        return (
                          <MetaEditor
                            value={v}
                            onChange={rhf.onChange}
                            isDynamicSql={ruleId === "QueryExpectations"}
                            columnMetadata={columnMetadata}
                          />
                        );
                      return <KeyValueEditor value={v} onChange={rhf.onChange} />;
                    case "resultFormat":
                      return (
                        <Select value={v ?? "BASIC"} onValueChange={rhf.onChange}>
                          <SelectTrigger>
                            <SelectValue placeholder="Result format" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="BASIC">Basic</SelectItem>
                            <SelectItem value="SUMMARY">Summary</SelectItem>
                            <SelectItem value="COMPLETE">Complete</SelectItem>
                          </SelectContent>
                        </Select>
                      );
                    default:
                      return <Input {...rhf} placeholder={field.placeholder} />;
                  }
                })()}
              </FormControl>
              <FormMessage />
            </FormItem>
          );
        }}
      />


    </div>
  );
}

export function RuleEditorModal({
  open,
  onOpenChange,
  mode,
  selectedTable,
  tableDatasource,
  tableConnectionId,
  availableColumns,
  columnMetadata,
  availableDatasources,
  availableTables,
  initial,
  initialTab = "form",
  initialImportText,
  initialImportFormat = "yaml",
  onSave,
  onSaveBatch,
  onImportComplete,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "create" | "edit";
  selectedTable: string;
  tableDatasource: string;
  tableConnectionId?: string | null;
  availableColumns: string[];
  columnMetadata?: ColumnMetadata[];
  availableDatasources: string[];
  availableTables: string[];
  initial?: RuleEditorInitial;
  initialTab?: "form" | "import";
  initialImportText?: string;
  initialImportFormat?: "yaml" | "json";
  onSave: (result: RuleEditorResult) => void;
  onSaveBatch?: (results: RuleEditorResult[]) => void;
  onImportComplete?: () => void;
}) {
  const { activeConnectionId } = useConnectionContext();
  const globalConnectionId =
    tableDatasource === "databricks"
      ? activeConnectionId?.databricks?.[0]
      : tableDatasource === "snowflake"
        ? activeConnectionId?.snowflake?.[0]
        : activeConnectionId?.bigquery?.[0];
  const connectionIdForQuery = tableConnectionId || globalConnectionId;

  const [advancedOpen, setAdvancedOpen] = React.useState(true);
  const [tab, setTab] = React.useState<"form" | "import">(initialTab);
  const [importSeedKey, setImportSeedKey] = React.useState(0);

  const [category, setCategory] = React.useState<GreatExpectationsCategory>(initial?.category ?? "Completeness & Structure");
  const [ruleId, setRuleId] = React.useState<string>(initial?.ruleId ?? "");
  const [assertionConfig, setAssertionConfig] = React.useState<AssertionConfig | null>(
    (initial?.params as Record<string, unknown> | undefined)?.assertion as AssertionConfig | null ?? null
  );

  const ruleDef = React.useMemo(() => getRuleDef(ruleId), [ruleId]);

  const partitionTargetField = React.useMemo(() => {
    if (!columnMetadata?.some((m) => m.is_partition)) return null;
    const reqColumn = ruleDef?.required?.find((f) => f.name === "column" || f.name === "columns")?.name;
    if (reqColumn) return reqColumn;
    const optRowCond = ruleDef?.optional?.find((f) => f.name === "row_condition")?.name;
    if (optRowCond) return optRowCond;
    return null;
  }, [ruleDef, columnMetadata]);

  const schema = React.useMemo(() => buildSchema(ruleDef), [ruleDef]);

  const form = useForm<z.infer<ReturnType<typeof buildSchema>>>({
    resolver: zodResolver(schema),
    mode: "onSubmit",
    defaultValues: {
      category: category as any,
      ruleId: ruleId as any,
      rule_id: (initial?.id ?? stableId("R")) as any,
      params: normalizeDefaults(ruleDef, initial?.params),
      severity: (initial?.severity ?? "Medium") as any,
      weight: initial?.weight ?? 1,
      scan_limit: initial?.scan_limit ?? null,
      enabled: initial?.enabled ?? true,
      lifecycle_status: (initial?.lifecycle_status ?? "ACTIVE") as any,
    } as any,
  });

  React.useEffect(() => {
    if (!open) return;
    form.setValue("ruleId", ruleId, { shouldDirty: true });
    const currentParams = form.getValues("params") as any;
    const nextParams = normalizeDefaults(ruleDef, currentParams || initial?.params);
    form.setValue("params", nextParams as any, { shouldDirty: true });

    const isPartitionTargetOptional = ruleDef?.optional?.some((f) => f.name === partitionTargetField);
    if (isPartitionTargetOptional) {
      setAdvancedOpen(true);
    }
  }, [ruleId, partitionTargetField, open]);

  React.useEffect(() => {
    if (!open) return;
    const nextCategory = (initial?.category ?? "Completeness & Structure") as GreatExpectationsCategory;
    const nextRuleId = initial?.ruleId ?? "";
    const params = initial?.params as Record<string, unknown> | undefined;
    setCategory(nextCategory);
    setRuleId(nextRuleId);
    setAssertionConfig((params?.assertion as AssertionConfig) ?? null);
    setTab(initialTab);
    setImportSeedKey((k) => k + 1);
    form.reset({
      category: nextCategory as any,
      ruleId: nextRuleId as any,
      rule_id: (initial?.id ?? stableId("R")) as any,
      params: normalizeDefaults(getRuleDef(nextRuleId), params),
      severity: (initial?.severity ?? "Medium") as any,
      weight: initial?.weight ?? 1,
      scan_limit: initial?.scan_limit ?? null,
      enabled: initial?.enabled ?? true,
      lifecycle_status: (initial?.lifecycle_status ?? "ACTIVE") as any,
    } as any);
    setAdvancedOpen(false);
  }, [open, mode, initial?.id, initial?.ruleId, initial?.category, initialTab]);

  const rulesInCategory = React.useMemo(() => getRulesByCategory(category), [category]);
  const title = mode === "create" ? "Add Rule" : "Edit Rule";
  const description = `Table: ${selectedTable}`;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-5xl max-h-[90vh] overflow-hidden flex flex-col">
        <DialogHeader className="pb-2">
          <div className="flex items-center gap-2">
            <DialogTitle>{title}</DialogTitle>
            {mode === "edit" && initial?.version ? (
              <Badge variant="outline" className="font-mono text-[10px]">
                v{initial.version}
              </Badge>
            ) : null}
          </div>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <Tabs value={tab} onValueChange={(v) => setTab(v as any)} className="flex flex-col flex-1 min-h-0 gap-3">
          <TabsList className={cn("grid w-full", mode === "edit" ? "grid-cols-1" : "grid-cols-2")}>
            <TabsTrigger value="form">Dynamic Form</TabsTrigger>
            {mode === "create" ? <TabsTrigger value="import">Import Config</TabsTrigger> : null}
          </TabsList>

          <TabsContent value="form" className="m-0 flex-1 overflow-y-auto pr-2">
            <Form {...form}>
              <form
                className="grid gap-3"
                onSubmit={form.handleSubmit(
                  (values) => {
                    const id = initial?.id ?? stableId("R");
                    const params = { ...(values.params as Record<string, unknown>) };
                    if (assertionConfig) params.assertion = assertionConfig;

                    if (ruleDef) {
                      const allowedKeys = new Set([
                        ...ruleDef.required.map((f: any) => f.name),
                        ...(ruleDef.optional?.map((f: any) => f.name) ?? []),
                      ]);
                      allowedKeys.add("meta");
                      allowedKeys.add("assertion");
                      // Set automatically when partition filter or row_condition is used
                      allowedKeys.add("condition_parser");

                      Object.keys(params).forEach((key) => {
                        if (!allowedKeys.has(key)) delete params[key];
                      });
                    }

                    onSave({
                      id,
                      category: values.category as GreatExpectationsCategory,
                      ruleId: values.ruleId,
                      params,
                      severity: values.severity as Severity,
                      weight: values.weight,
                      scan_limit: values.scan_limit ?? null,
                      enabled: values.enabled,
                      lifecycle_status: (values.lifecycle_status ?? "ACTIVE") as RuleLifecycleStatus,
                    });
                    onOpenChange(false);
                  },
                  (errors) => {
                    const flatten = (obj: object, prefix = ""): string[] => {
                      const out: string[] = [];
                      for (const [k, v] of Object.entries(obj)) {
                        const key = prefix ? `${prefix}.${k}` : k;
                        if (v && typeof v === "object" && "message" in v && typeof (v as { message: unknown }).message === "string") {
                          out.push(`${key}: ${(v as { message: string }).message}`);
                        } else if (v && typeof v === "object" && !Array.isArray(v)) {
                          out.push(...flatten(v as object, key));
                        }
                      }
                      return out;
                    };
                    const messages = flatten(errors);
                    toast({
                      title: "Cannot save rule",
                      description: messages.length > 0 ? messages.join("; ") : "Please fill required fields (e.g. SQL query).",
                      variant: "destructive",
                    });
                  }
                )}
              >
                <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                  <div className="flex flex-col gap-3">
                    <div className="grid gap-2">
                      <Label>Rule Category</Label>
                      <Select
                        value={category}
                        onValueChange={(v) => {
                          const next = v as GreatExpectationsCategory;
                          setCategory(next);
                          form.setValue("category", next as any);
                          setRuleId("");
                          form.setValue("ruleId", "");
                          form.setValue("params", {} as any);
                        }}
                      >
                        <SelectTrigger>
                          <SelectValue placeholder="Select category" />
                        </SelectTrigger>
                        <SelectContent>
                          {GE_CATEGORIES.map((c) => (
                            <SelectItem key={c} value={c}>
                              {c}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="grid gap-2">
                      <div className="flex items-center gap-1.5">
                        <Label>Rule Logic</Label>
                        {ruleId ? (
                          <FieldHintIcon
                            hint={{
                              description: getRuleDescription(ruleId, ruleDef?.description) ?? "Select parameters below to configure this rule.",
                            }}
                          />
                        ) : null}
                      </div>
                      <Select value={ruleId} onValueChange={setRuleId}>
                        <SelectTrigger>
                          <SelectValue placeholder="Select rule" />
                        </SelectTrigger>
                        <SelectContent>
                          {rulesInCategory.map((r) => (
                            <SelectItem key={r.id} value={r.id}>
                              {r.displayName}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {(getRuleDescription(ruleId, ruleDef?.description) ?? ruleDef?.description) && (
                        <p className="text-xs text-muted-foreground leading-snug">
                          {getRuleDescription(ruleId, ruleDef?.description) ?? ruleDef?.description}
                        </p>
                      )}
                    </div>

                    <div className="grid gap-2">
                      <Label htmlFor="rule_id_field" className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                        Rule ID <span className="text-[10px] font-normal lowercase">(permanent identifier)</span>
                      </Label>
                      <FormField
                        name="rule_id"
                        render={({ field }) => (
                          <FormControl>
                            <Input
                              {...field}
                              id="rule_id_field"
                              placeholder="e.g. R-1024"
                              disabled={mode === "edit"}
                              className={cn("font-mono text-sm h-10 bg-background shadow-sm border-muted-foreground/20", mode === "edit" ? "bg-muted cursor-not-allowed opacity-70" : "")}
                            />
                          </FormControl>
                        )}
                      />
                    </div>
                  </div>

                  <div className="flex flex-col gap-3">
                    {/* New Partition Filter Feature Integration */}
                    {columnMetadata?.some(m => m.is_partition) && (ruleDef?.optional?.some(f => f.name === "row_condition") || ruleDef?.required?.some(f => f.name === "row_condition")) ? (
                      <PartitionFilterEditor
                        columnMetadata={columnMetadata}
                        onConditionChange={(sql) => {
                          form.setValue("params.row_condition", sql, { shouldDirty: true });
                          if (sql) {
                            form.setValue("params.condition_parser", "great_expectations__experimental__", { shouldDirty: true });
                          }
                        }}
                      />
                    ) : (
                      <div className="h-full flex flex-col items-center justify-center p-6 border-2 border-dashed rounded-xl bg-slate-50/50 dark:bg-slate-900/10">
                        <Layers className="h-10 w-10 text-slate-200 mb-2" />
                        <p className="text-xs text-slate-400 text-center">Partition columns not detected or <br /> filters not supported for this rule.</p>
                      </div>
                    )}
                  </div>
                </div>

                {ruleDef ? (
                  <div className="grid gap-3">
                    <Separator />
                    {(ruleDef.id === "UnexpectedRowsExpectation" || ruleDef.id === "QueryExpectations") && (
                      <div className="rounded-md border bg-muted/50 px-3 py-2 text-sm">
                        <span className="text-muted-foreground">Datasource: </span>
                        <span className="font-medium capitalize">{tableDatasource}</span>
                      </div>
                    )}
                    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                      {ruleDef.required
                        .filter((f) => !(f.name === "datasource" && (ruleDef.id === "UnexpectedRowsExpectation" || ruleDef.id === "QueryExpectations")))
                        .map((f) => (
                          <div key={f.name} className={cn((f?.type === "sql" || (partitionTargetField && f?.name === partitionTargetField)) ? "lg:col-span-2" : "")}>
                            <FieldRenderer
                              field={f}
                              columns={availableColumns || []}
                              columnMetadata={columnMetadata}
                              datasources={availableDatasources || []}
                              availableTables={availableTables || []}
                              tableDatasource={tableDatasource}
                              connectionIdForQuery={connectionIdForQuery}
                              onAssertionChange={setAssertionConfig}
                              initialAssertion={(initial?.params as Record<string, unknown> | undefined)?.assertion as AssertionConfig | undefined}
                              ruleId={ruleDef.id}
                            />
                          </div>
                        ))}
                    </div>

                    {(ruleDef.optional?.length ?? 0) > 0 ? (
                      <Collapsible open={advancedOpen} onOpenChange={setAdvancedOpen}>
                        <CollapsibleTrigger asChild>
                          <Button type="button" variant="secondary" className="w-fit">
                            Advanced Settings
                            <ChevronDown className={cn("ml-2 h-4 w-4 transition-transform", advancedOpen && "rotate-180")} />
                          </Button>
                        </CollapsibleTrigger>
                        <CollapsibleContent>
                          <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
                            {ruleDef.id === "QueryExpectations" &&
                            sqlUsesDynamicParameters(form.watch("params.sql") as string | undefined) ? (
                              <DynamicSqlPreviewPanel
                                dialect={tableDatasource || "generic"}
                                columnMetadata={columnMetadata}
                              />
                            ) : null}
                            {ruleDef.optional!.map((f) => (
                              <div key={f.name} className={cn((f?.type === "sql" || (partitionTargetField && f?.name === partitionTargetField)) ? "lg:col-span-2" : "")}>
                                <FieldRenderer
                                  field={f}
                                  columns={availableColumns || []}
                                  columnMetadata={columnMetadata}
                                  datasources={availableDatasources || []}
                                  availableTables={availableTables || []}
                                  tableDatasource={tableDatasource}
                                  connectionIdForQuery={connectionIdForQuery}
                                  onAssertionChange={setAssertionConfig}
                                  initialAssertion={(initial?.params as Record<string, unknown> | undefined)?.assertion as AssertionConfig | undefined}
                                  ruleId={ruleDef.id}
                                />
                              </div>
                            ))}
                          </div>
                        </CollapsibleContent>
                      </Collapsible>
                    ) : null}
                  </div>
                ) : (
                  <div className="rounded-md border bg-card px-3 py-3 text-sm text-muted-foreground">
                    Select a rule to configure required parameters.
                  </div>
                )}

                <div className="mt-1 rounded-md border bg-card p-3">
                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-4">
                    <FormField
                      name="severity"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Severity</FormLabel>
                          <FormControl>
                            <Select value={field.value} onValueChange={field.onChange}>
                              <SelectTrigger>
                                <SelectValue placeholder="Severity" />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="Low">Low</SelectItem>
                                <SelectItem value="Medium">Medium</SelectItem>
                                <SelectItem value="High">High</SelectItem>
                              </SelectContent>
                            </Select>
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      name="weight"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Rule Weight</FormLabel>
                          <FormControl>
                            <Input inputMode="decimal" value={field.value ?? ""} onChange={field.onChange} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      name="lifecycle_status"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Lifecycle</FormLabel>
                          <FormControl>
                            <Select value={field.value ?? "ACTIVE"} onValueChange={field.onChange}>
                              <SelectTrigger>
                                <SelectValue placeholder="Lifecycle" />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="ACTIVE">Active</SelectItem>
                                <SelectItem value="DRAFT">Draft</SelectItem>
                                <SelectItem value="DISABLED">Disabled</SelectItem>
                                <SelectItem value="DEPRECATED">Deprecated</SelectItem>
                              </SelectContent>
                            </Select>
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      name="enabled"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Status</FormLabel>
                          <FormControl>
                            <div className="flex h-10 items-center justify-between rounded-md border bg-background px-3">
                              <div className="text-sm text-muted-foreground">{field.value ? "Enabled" : "Disabled"}</div>
                              <Switch checked={!!field.value} onCheckedChange={field.onChange} />
                            </div>
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      name="scan_limit"
                      render={({ field }) => (
                        <FormItem className="lg:col-span-4 pb-1">
                          <FormLabel className="flex items-center justify-between">
                            <span>Scan Limit (Max Rows)</span>
                            <span className="text-[10px] text-muted-foreground font-normal normal-case">Optional: Use for large tables to avoid timeouts</span>
                          </FormLabel>
                          <FormControl>
                            <Input
                              type="number"
                              placeholder="e.g. 100000 (Empty for full scan)"
                              value={field.value ?? ""}
                              onChange={(e) => field.onChange(e.target.value ? parseInt(e.target.value) : null)}
                              className="bg-orange-50/20 border-orange-200/50 focus-visible:ring-orange-200"
                            />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  </div>
                </div>

                <DialogFooter className="mt-1">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={async () => {
                      const formValid = await form.trigger();
                      if (!formValid) {
                        toast({ title: "Form validation failed", description: "Fix the highlighted fields before validating.", variant: "destructive" });
                        return;
                      }
                      const values = form.getValues();
                      const ruleId = values.ruleId;
                      const params = (values.params as Record<string, unknown>) || {};
                      const column = params.column as string | undefined;
                      const columns = params.columns as string[] | undefined;
                      const kwargs = { ...params };
                      if (column) delete (kwargs as any).column;
                      if (columns) delete (kwargs as any).columns;

                      try {
                        const res = await apiPostJson<any>("/tables/validate-rule", { expectation: ruleId, column, columns, kwargs });
                        if (res.valid) {
                          toast({ title: "✓ Rule validated successfully", description: (res.warnings || []).length > 0 ? `Warnings: ${res.warnings.join("; ")}` : "Rule is valid." });
                        } else {
                          toast({ title: "✗ Rule validation failed", description: (res.errors || []).join("; "), variant: "destructive" });
                        }
                      } catch (e: any) {
                        toast({ title: "Validation error", description: e.message, variant: "destructive" });
                      }
                    }}
                  >
                    Validate Rule
                  </Button>
                  <Button type="submit">Save Rule</Button>
                </DialogFooter>
              </form>
            </Form>
          </TabsContent>

          {mode === "create" ? (
            <TabsContent value="import" className="m-0 flex-1 overflow-y-auto pr-1 min-h-0">
              <ConfigImportPanel
                key={importSeedKey}
                datasource={tableDatasource}
                tableName={selectedTable}
                connectionId={connectionIdForQuery}
                tableColumns={availableColumns}
                initialText={initialImportText ?? ""}
                initialFormat={initialImportFormat}
                compact
                onCancel={() => setTab("form")}
                onImported={() => {
                  onImportComplete?.();
                  onOpenChange(false);
                }}
              />
            </TabsContent>
          ) : null}
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}
