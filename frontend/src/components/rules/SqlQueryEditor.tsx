import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { apiPostJson } from "@/lib/api";
import { useFormContext } from "react-hook-form";
import {
  detectSingleBracePlaceholders,
  resolveSqlTemplateForRun,
  sqlUsesDynamicParameters,
  suggestMustachePlaceholderFix,
} from "@/lib/dynamicRuleSqlMeta";
import { Play, Loader2, X, AlertCircle, CheckCircle, XCircle, FlaskConical, Download } from "lucide-react";
import { SqlAutocompleteEditor } from "./SqlAutocompleteEditor";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

interface SqlQueryEditorProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  availableTables?: string[];
  availableColumns?: string[];
  datasource: string; // "databricks" or "snowflake"
  /** When set, Run Query uses this connection's credentials (latest token/URL from Integrations). */
  connectionId?: string | null;
  className?: string;
  hideAssertion?: boolean;
  hideRun?: boolean;
  /** When true, Run Query resolves `{{param}}` placeholders using Additional Settings (meta). */
  resolveDynamicSql?: boolean;
  columnMetadata?: Array<{ name: string; type: string }>;
  // Assertion settings - expose to parent for saving with rule
  onAssertionChange?: (assertion: AssertionConfig | null) => void;
  initialAssertion?: AssertionConfig | null;
}

export interface AssertionConfig {
  operator: AssertionOperator;
  expectedValue: string;
  assertColumn?: string; // Column to assert on (for multi-column results)
  assertMode: AssertMode; // How to handle multiple rows
  /** Last actual value from Validate (saved with rule for display) */
  lastActual?: string | number | null;
  /** Last expected value used in Validate (saved with rule for display) */
  lastExpected?: string;
}

type AssertionOperator =
  | "equals"
  | "not_equals"
  | "greater_than"
  | "greater_than_or_equal"
  | "less_than"
  | "less_than_or_equal"
  | "in"
  | "not_in"
  | "between"
  | "is_null"
  | "is_not_null"
  | "contains"
  | "starts_with"
  | "ends_with";

type AssertMode =
  | "first_value"      // Assert on first row, first column (or selected column)
  | "row_count"        // Assert on number of rows returned
  | "all_values"       // All values must satisfy condition
  | "any_value"        // At least one value must satisfy condition
  | "no_values";       // No values should satisfy condition (expect 0 rows)

const OPERATORS: { value: AssertionOperator; label: string; description: string }[] = [
  { value: "equals", label: "= (Equals)", description: "Value equals expected" },
  { value: "not_equals", label: "!= (Not Equals)", description: "Value does not equal expected" },
  { value: "greater_than", label: "> (Greater Than)", description: "Value is greater than expected" },
  { value: "greater_than_or_equal", label: ">= (Greater or Equal)", description: "Value is greater than or equal to expected" },
  { value: "less_than", label: "< (Less Than)", description: "Value is less than expected" },
  { value: "less_than_or_equal", label: "<= (Less or Equal)", description: "Value is less than or equal to expected" },
  { value: "in", label: "IN (In Set)", description: "Value is in comma-separated list" },
  { value: "not_in", label: "NOT IN", description: "Value is not in comma-separated list" },
  { value: "between", label: "BETWEEN", description: "Value is between two values (min,max)" },
  { value: "is_null", label: "IS NULL", description: "Value is null" },
  { value: "is_not_null", label: "IS NOT NULL", description: "Value is not null" },
  { value: "contains", label: "CONTAINS", description: "Value contains substring" },
  { value: "starts_with", label: "STARTS WITH", description: "Value starts with prefix" },
  { value: "ends_with", label: "ENDS WITH", description: "Value ends with suffix" },
];

const ASSERT_MODES: { value: AssertMode; label: string; description: string }[] = [
  { value: "first_value", label: "First Value", description: "Assert on first row's value" },
  { value: "row_count", label: "Row Count", description: "Assert on number of rows returned" },
  { value: "all_values", label: "All Values", description: "All rows must satisfy condition" },
  { value: "any_value", label: "Any Value", description: "At least one row must satisfy" },
  { value: "no_values", label: "No Rows", description: "Query should return 0 rows" },
];

interface QueryResult {
  success: boolean;
  columns: string[];
  rows: (string | number | null)[][];
  row_count: number;
  truncated: boolean;
  executed_sql?: string;
  error?: string;
}

/** Escape a cell for CSV (quote if contains comma, newline, or quote). */
function csvEscape(cell: string | number | null): string {
  if (cell === null || cell === undefined) return "";
  const s = String(cell);
  if (/[",\r\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

/** Build CSV string from columns and rows and trigger download. */
function downloadResultAsCsv(columns: string[], rows: (string | number | null)[][], filename = "query_results.csv") {
  const header = columns.map(c => csvEscape(c)).join(",");
  const body = rows.map(row => row.map(cell => csvEscape(cell)).join(",")).join("\r\n");
  const csv = [header, body].filter(Boolean).join("\r\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

interface AssertionResult {
  passed: boolean;
  message: string;
  actualValue: string | number | null;
  expectedValue: string;
  operator: string;
}

export function SqlQueryEditor({
  value,
  onChange,
  placeholder,
  availableTables = [],
  availableColumns = [],
  datasource,
  connectionId,
  className,
  hideAssertion = false,
  hideRun = false,
  resolveDynamicSql = false,
  columnMetadata,
  onAssertionChange,
  initialAssertion,
}: SqlQueryEditorProps) {
  const form = useFormContext();
  const ruleMetaRaw = resolveDynamicSql
    ? (form.watch("params.meta") as Record<string, string> | undefined)
    : undefined;

  const [isRunning, setIsRunning] = React.useState(false);
  const [runWarnings, setRunWarnings] = React.useState<string[]>([]);
  const [result, setResult] = React.useState<QueryResult | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [showResults, setShowResults] = React.useState(false);
  const [executedSql, setExecutedSql] = React.useState<string | null>(null);

  // Assertion state
  const [operator, setOperator] = React.useState<AssertionOperator>(initialAssertion?.operator || "equals");
  const [expectedValue, setExpectedValue] = React.useState(initialAssertion?.expectedValue || "");
  const [assertColumn, setAssertColumn] = React.useState(initialAssertion?.assertColumn || "");
  const [assertMode, setAssertMode] = React.useState<AssertMode>(initialAssertion?.assertMode || "first_value");
  const [assertionResult, setAssertionResult] = React.useState<AssertionResult | null>(null);

  // Notify parent of assertion changes (so Save includes assertion in rule)
  React.useEffect(() => {
    if (onAssertionChange) {
      if (expectedValue || operator !== "equals" || assertMode !== "first_value" || assertionResult) {
        onAssertionChange({
          operator,
          expectedValue,
          assertColumn: assertColumn || undefined,
          assertMode,
          lastActual: assertionResult?.actualValue,
          lastExpected: assertionResult?.expectedValue,
        });
      } else {
        onAssertionChange(null);
      }
    }
  }, [operator, expectedValue, assertColumn, assertMode, assertionResult, onAssertionChange]);

  const singleBraceTypos = React.useMemo(() => detectSingleBracePlaceholders(value), [value]);
  const doubleQuotedStringLiteral = React.useMemo(
    () => /=\s*"[^"]+"/.test(value) && !/=\s*'[^']+'/.test(value.replace(/=\s*"[^"]+"/g, "")),
    [value],
  );

  const runQuery = async () => {
    if (!value.trim()) {
      setError("Please enter a SQL query");
      return;
    }

    setIsRunning(true);
    setError(null);
    setResult(null);
    setAssertionResult(null);
    setRunWarnings([]);
    setShowResults(true);
    setExecutedSql(null);

    try {
      if (!connectionId) {
        console.warn("No connectionId provided to SqlQueryEditor. Running query without explicit connection_id (backend fallback).");
      }

      let sqlToRun = value.trim();
      const warnings: string[] = [];

      const badBraces = detectSingleBracePlaceholders(sqlToRun);
      if (badBraces.length) {
        sqlToRun = suggestMustachePlaceholderFix(sqlToRun);
        warnings.push(
          `Use {{name}} for parameters (not {name}). Auto-corrected: ${badBraces.map((p) => `{${p}} → {{${p}}}`).join(", ")}.`,
        );
      }

      const usesDynamicParams = sqlUsesDynamicParameters(sqlToRun);
      const shouldResolve = resolveDynamicSql && usesDynamicParams;

      if (shouldResolve) {
        const { sql, previewWarnings } = await resolveSqlTemplateForRun(apiPostJson, {
          sqlTemplate: sqlToRun,
          dialect: datasource,
          metaRaw: ruleMetaRaw,
          columnMetadata,
        });
        sqlToRun = sql;
        warnings.push(...previewWarnings);
      }

      if (warnings.length) {
        setRunWarnings(warnings);
      }

      setExecutedSql(sqlToRun);

      const response = await apiPostJson<QueryResult>(
        `/tables/${datasource}/query/run`,
        { sql: sqlToRun, limit: 50, connection_id: connectionId || undefined }
      );

      if (response.success) {
        if (response.executed_sql) setExecutedSql(response.executed_sql);
        setResult(response);
      } else {
        setError(response.error || "Query execution failed");
      }
    } catch (err: any) {
      console.error("Query run failed:", err);

      // Handle ApiError with potential details (validation errors)
      if (err.details && Array.isArray(err.details)) {
        const detailMsgs = err.details.map((d: any) => {
          const loc = Array.isArray(d.loc) ? d.loc.filter((l: any) => l !== "body").join(".") : String(d.loc);
          return `${loc}: ${d.msg}`;
        }).join("; ");
        setError(`${err.message} (${detailMsgs})`);
      } else if (err.details && typeof err.details === "object") {
        setError(`${err.message}: ${JSON.stringify(err.details)}`);
      } else {
        setError(err.message || String(err));
      }
    } finally {
      setIsRunning(false);
    }
  };

  const validateAssertion = () => {
    if (!result) return;

    const assertResult = performAssertion(result, {
      operator,
      expectedValue,
      assertColumn: assertColumn || undefined,
      assertMode,
    });

    setAssertionResult(assertResult);

    // Persist actual/expected in assertion config so Save stores them with the rule
    const config: AssertionConfig = {
      operator,
      expectedValue,
      assertColumn: assertColumn || undefined,
      assertMode,
      lastActual: assertResult.actualValue,
      lastExpected: assertResult.expectedValue,
    };
    if (onAssertionChange) onAssertionChange(config);
  };

  const closeResults = () => {
    setShowResults(false);
    setResult(null);
    setError(null);
    setAssertionResult(null);
  };

  // Check if operator needs expected value input
  const needsExpectedValue = !["is_null", "is_not_null"].includes(operator) && assertMode !== "no_values";

  return (
    <div className={cn("space-y-3", className)}>
      {/* 1. SQL Editor + Run Query */}
      <div className="relative">
        <SqlAutocompleteEditor
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          availableTables={availableTables}
          availableColumns={availableColumns}
          minHeight="100px"
        />
        <div className="mt-2 flex flex-col gap-1.5">
          {doubleQuotedStringLiteral && (
            <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1.5 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
              <span>
                Use single quotes for string values (e.g. <code className="font-mono text-[10px]">'CASH'</code>, not{" "}
                <code className="font-mono text-[10px]">"CASH"</code>) on Databricks.
              </span>
            </div>
          )}
          {singleBraceTypos.length > 0 && (
            <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1.5 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
              <span>
                Invalid placeholder syntax: use{" "}
                <code className="font-mono text-[10px]">{`{{${singleBraceTypos[0]}}}`}</code> not{" "}
                <code className="font-mono text-[10px]">{`{${singleBraceTypos[0]}}`}</code>
                {singleBraceTypos.length > 1 ? ` (and ${singleBraceTypos.length - 1} more)` : ""}.
              </span>
            </div>
          )}
          {runWarnings.length > 0 && (
            <ul className="text-[11px] text-amber-800 dark:text-amber-300 list-disc pl-4 space-y-0.5">
              {runWarnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
          <div className="flex items-center justify-between">
            <span className="text-xs text-muted-foreground">
              {resolveDynamicSql && sqlUsesDynamicParameters(value)
                ? "Only SELECT queries. Run Query resolves {{parameters}} from Additional Settings."
                : "Only SELECT queries allowed for testing"}
            </span>
            {!hideRun && (
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={runQuery}
                disabled={isRunning || !value.trim()}
                className="gap-1 h-8"
              >
                {isRunning ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Running...
                  </>
                ) : (
                  <>
                    <Play className="h-3 w-3" />
                    Run Query
                  </>
                )}
              </Button>
            )}
          </div>
        </div>
      </div>

      {/* 2. Query Results (shown after Run Query) */}
      {showResults && (
        <Card className="border-2">
          <CardHeader className="py-2 px-3 flex flex-row items-center justify-between">
            <CardTitle className="text-sm font-medium flex items-center gap-2">
              {isRunning && <Loader2 className="h-4 w-4 animate-spin" />}
              {!isRunning && result && <CheckCircle className="h-4 w-4 text-green-500" />}
              {!isRunning && error && <AlertCircle className="h-4 w-4 text-red-500" />}
              Query Results
              {result && (
                <span className="text-xs font-normal text-muted-foreground">
                  {result.row_count <= 1
                    ? `${result.row_count} row returned`
                    : `Up to 50 rows — ${result.row_count} rows`}
                  {result.truncated && " (truncated)"}
                </span>
              )}
            </CardTitle>
            <div className="flex items-center gap-1">
              {result && result.columns.length > 0 && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1.5 text-xs"
                  onClick={() => downloadResultAsCsv(result!.columns, result!.rows)}
                >
                  <Download className="h-3.5 w-3.5" />
                  Download CSV
                </Button>
              )}
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-6 w-6"
                onClick={closeResults}
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {executedSql && !isRunning && !error ? (
              <div className="px-3 py-2 border-b bg-muted/30 text-[10px] font-mono text-muted-foreground whitespace-pre-wrap break-all">
                <span className="font-sans font-medium text-foreground">Executed SQL: </span>
                {executedSql}
              </div>
            ) : null}
            {/* Loading State */}
            {isRunning && (
              <div className="flex items-center justify-center py-8 text-muted-foreground">
                <Loader2 className="h-6 w-6 animate-spin mr-2" />
                Executing query...
              </div>
            )}

            {/* Error State */}
            {!isRunning && error && (
              <div className="p-3 bg-red-50 dark:bg-red-950 border-t">
                <div className="flex items-start gap-2 text-red-600 dark:text-red-400">
                  <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
                  <div className="text-sm">
                    <p className="font-medium">Query Error</p>
                    <p className="mt-1 text-xs">{error}</p>
                  </div>
                </div>
              </div>
            )}

            {/* Results Table: sticky header, scroll only row data (first 50 rows), horizontal scroll */}
            {!isRunning && result && result.columns.length > 0 && (
              <div className="border-t overflow-auto max-h-[280px] min-h-0">
                <Table>
                  <TableHeader>
                    <TableRow className="sticky top-0 z-10 bg-muted/95 backdrop-blur supports-[backdrop-filter]:bg-muted/80 border-b shadow-sm">
                      <TableHead className="w-10 min-w-10 text-center text-xs font-medium shrink-0">#</TableHead>
                      {result.columns.map((col, i) => (
                        <TableHead key={i} className="text-xs font-medium min-w-[120px] whitespace-nowrap">
                          {col}
                        </TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {result.rows.length === 0 ? (
                      <TableRow>
                        <TableCell
                          colSpan={result.columns.length + 1}
                          className="text-center text-muted-foreground py-4"
                        >
                          No rows returned
                        </TableCell>
                      </TableRow>
                    ) : (
                      result.rows.map((row, rowIndex) => (
                        <TableRow key={rowIndex}>
                          <TableCell className="text-center text-xs text-muted-foreground w-10 min-w-10 shrink-0">
                            {rowIndex + 1}
                          </TableCell>
                          {row.map((cell, cellIndex) => (
                            <TableCell key={cellIndex} className="text-xs min-w-[120px] max-w-[240px] truncate">
                              {cell === null ? (
                                <span className="text-muted-foreground italic">NULL</span>
                              ) : (
                                String(cell)
                              )}
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
            )}

            {/* Empty Results */}
            {!isRunning && result && result.columns.length === 0 && (
              <div className="p-4 text-center text-muted-foreground text-sm">
                Query executed successfully but returned no columns.
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* 3. Assertion Settings (after query result — configure based on result above) */}
      {!hideAssertion && (
        <Card className="border bg-muted/30">
          <CardHeader className="py-2 px-3">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <FlaskConical className="h-4 w-4" />
            Assertion Settings
            {result && (
              <span className="text-xs font-normal text-muted-foreground">
                — configure based on query result above
              </span>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent className="p-3 pt-0 space-y-3">
          <div className="grid grid-cols-2 gap-3">
            {/* Assert Mode */}
            <div className="space-y-1.5">
              <Label className="text-xs">Assert On</Label>
              <Select value={assertMode} onValueChange={(v) => setAssertMode(v as AssertMode)}>
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ASSERT_MODES.map((mode) => (
                    <SelectItem key={mode.value} value={mode.value} className="text-xs">
                      <div>
                        <div>{mode.label}</div>
                        <div className="text-muted-foreground text-[10px]">{mode.description}</div>
                      </div>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Operator */}
            <div className="space-y-1.5">
              <Label className="text-xs">Operator</Label>
              <Select
                value={operator}
                onValueChange={(v) => setOperator(v as AssertionOperator)}
                disabled={assertMode === "no_values"}
              >
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {OPERATORS.map((op) => (
                    <SelectItem key={op.value} value={op.value} className="text-xs">
                      <div>
                        <div>{op.label}</div>
                        <div className="text-muted-foreground text-[10px]">{op.description}</div>
                      </div>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            {/* Expected Value */}
            {needsExpectedValue && (
              <div className="space-y-1.5">
                <Label className="text-xs">
                  Expected Value
                  {operator === "in" || operator === "not_in" ? (
                    <span className="text-muted-foreground ml-1">(comma-separated)</span>
                  ) : operator === "between" ? (
                    <span className="text-muted-foreground ml-1">(min,max)</span>
                  ) : null}
                </Label>
                <Input
                  value={expectedValue}
                  onChange={(e) => setExpectedValue(e.target.value)}
                  placeholder={
                    operator === "in" || operator === "not_in"
                      ? "value1, value2, value3"
                      : operator === "between"
                        ? "10, 100"
                        : "Expected value"
                  }
                  className="h-8 text-xs"
                />
              </div>
            )}

            {/* Column selector (shown when result has multiple columns) */}
            {result && result.columns.length > 1 && assertMode !== "row_count" && assertMode !== "no_values" && (
              <div className="space-y-1.5">
                <Label className="text-xs">Column to Assert</Label>
                <Select value={assertColumn || result.columns[0]} onValueChange={setAssertColumn}>
                  <SelectTrigger className="h-8 text-xs">
                    <SelectValue placeholder="Select column" />
                  </SelectTrigger>
                  <SelectContent>
                    {result.columns.map((col) => (
                      <SelectItem key={col} value={col} className="text-xs">
                        {col}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 pt-1">
            {result && (
              <Button
                type="button"
                size="sm"
                variant="default"
                onClick={validateAssertion}
                disabled={needsExpectedValue && !expectedValue.trim()}
                className="gap-1 h-8"
              >
                <FlaskConical className="h-3 w-3" />
                Validate
              </Button>
            )}
            {!result && (
              <span className="text-xs text-muted-foreground">
                Run the query above to see results, then set expected value and validate.
              </span>
            )}
          </div>

          {/* Assertion Result */}
          {assertionResult && (
            <div className={cn(
              "p-3 rounded-md border",
              assertionResult.passed
                ? "bg-green-50 dark:bg-green-950 border-green-200 dark:border-green-800"
                : "bg-red-50 dark:bg-red-950 border-red-200 dark:border-red-800"
            )}>
              <div className="flex items-start gap-2">
                {assertionResult.passed ? (
                  <CheckCircle className="h-5 w-5 text-green-600 dark:text-green-400 shrink-0" />
                ) : (
                  <XCircle className="h-5 w-5 text-red-600 dark:text-red-400 shrink-0" />
                )}
                <div className="flex-1 min-w-0">
                  <div className={cn(
                    "font-medium text-sm",
                    assertionResult.passed ? "text-green-700 dark:text-green-300" : "text-red-700 dark:text-red-300"
                  )}>
                    {assertionResult.passed ? "PASS" : "FAIL"}
                  </div>
                  <div className="text-xs mt-1 text-muted-foreground">
                    {assertionResult.message}
                  </div>
                  <div className="flex flex-wrap gap-2 mt-2">
                    <Badge variant="outline" className="text-xs">
                      Actual: {assertionResult.actualValue === null ? "NULL" : String(assertionResult.actualValue)}
                    </Badge>
                    {assertionResult.expectedValue && (
                      <Badge variant="outline" className="text-xs">
                        Expected: {assertionResult.expectedValue}
                      </Badge>
                    )}
                    <Badge variant="secondary" className="text-xs">
                      {assertionResult.operator}
                    </Badge>
                  </div>
                </div>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
      )}
    </div>
  );
}

/**
 * Perform the assertion check against query results
 */
function performAssertion(
  result: QueryResult,
  config: AssertionConfig
): AssertionResult {
  const { operator, expectedValue, assertColumn, assertMode } = config;

  // Handle "no_values" mode - expect 0 rows
  if (assertMode === "no_values") {
    const passed = result.row_count === 0;
    return {
      passed,
      message: passed
        ? "Query returned 0 rows as expected"
        : `Query returned ${result.row_count} row(s), expected 0`,
      actualValue: result.row_count,
      expectedValue: "0",
      operator: "row_count = 0",
    };
  }

  // Handle "row_count" mode
  if (assertMode === "row_count") {
    const actualCount = result.row_count;
    const { passed, message } = compareValues(actualCount, expectedValue, operator);
    return {
      passed,
      message: `Row count ${message}`,
      actualValue: actualCount,
      expectedValue,
      operator: getOperatorDisplay(operator),
    };
  }

  // Get column index
  const colIndex = assertColumn
    ? result.columns.indexOf(assertColumn)
    : 0;

  if (colIndex === -1) {
    return {
      passed: false,
      message: `Column "${assertColumn}" not found in results`,
      actualValue: null,
      expectedValue,
      operator: getOperatorDisplay(operator),
    };
  }

  // Extract values from the selected column
  const columnValues = result.rows.map(row => row[colIndex]);

  // Handle "first_value" mode
  if (assertMode === "first_value") {
    if (result.rows.length === 0) {
      return {
        passed: false,
        message: "No rows returned to assert on",
        actualValue: null,
        expectedValue,
        operator: getOperatorDisplay(operator),
      };
    }
    const actualValue = columnValues[0];
    const { passed, message } = compareValues(actualValue, expectedValue, operator);
    return {
      passed,
      message,
      actualValue,
      expectedValue,
      operator: getOperatorDisplay(operator),
    };
  }

  // Handle "all_values" mode - all values must pass
  if (assertMode === "all_values") {
    if (result.rows.length === 0) {
      return {
        passed: true,
        message: "No rows to check (vacuously true)",
        actualValue: "N/A",
        expectedValue,
        operator: `ALL ${getOperatorDisplay(operator)}`,
      };
    }
    const failedValues: (string | number | null)[] = [];
    for (const val of columnValues) {
      const { passed } = compareValues(val, expectedValue, operator);
      if (!passed) failedValues.push(val);
    }
    const allPassed = failedValues.length === 0;
    return {
      passed: allPassed,
      message: allPassed
        ? `All ${columnValues.length} value(s) satisfy the condition`
        : `${failedValues.length} of ${columnValues.length} value(s) failed: ${failedValues.slice(0, 3).join(", ")}${failedValues.length > 3 ? "..." : ""}`,
      actualValue: allPassed ? "All passed" : `${failedValues.length} failed`,
      expectedValue,
      operator: `ALL ${getOperatorDisplay(operator)}`,
    };
  }

  // Handle "any_value" mode - at least one value must pass
  if (assertMode === "any_value") {
    if (result.rows.length === 0) {
      return {
        passed: false,
        message: "No rows returned, need at least one matching value",
        actualValue: null,
        expectedValue,
        operator: `ANY ${getOperatorDisplay(operator)}`,
      };
    }
    let passedValue: string | number | null = null;
    for (const val of columnValues) {
      const { passed } = compareValues(val, expectedValue, operator);
      if (passed) {
        passedValue = val;
        break;
      }
    }
    const anyPassed = passedValue !== null;
    return {
      passed: anyPassed,
      message: anyPassed
        ? `Found matching value: ${passedValue}`
        : `None of ${columnValues.length} value(s) satisfy the condition`,
      actualValue: anyPassed ? passedValue : `0 of ${columnValues.length}`,
      expectedValue,
      operator: `ANY ${getOperatorDisplay(operator)}`,
    };
  }

  return {
    passed: false,
    message: "Unknown assert mode",
    actualValue: null,
    expectedValue,
    operator,
  };
}

/**
 * Compare a single value against expected using the given operator
 */
function compareValues(
  actual: string | number | null,
  expected: string,
  operator: AssertionOperator
): { passed: boolean; message: string } {
  // Handle null checks first
  if (operator === "is_null") {
    const passed = actual === null;
    return { passed, message: passed ? "Value is NULL" : `Value is not NULL (got: ${actual})` };
  }
  if (operator === "is_not_null") {
    const passed = actual !== null;
    return { passed, message: passed ? "Value is not NULL" : "Value is NULL" };
  }

  // For other operators, null actual value is a failure
  if (actual === null) {
    return { passed: false, message: "Actual value is NULL" };
  }

  const actualStr = String(actual);
  const actualNum = typeof actual === "number" ? actual : parseFloat(actualStr);
  const expectedNum = parseFloat(expected);
  const isNumericComparison = !isNaN(actualNum) && !isNaN(expectedNum);

  switch (operator) {
    case "equals":
      if (isNumericComparison) {
        const passed = actualNum === expectedNum;
        return { passed, message: passed ? `${actual} = ${expected}` : `${actual} != ${expected}` };
      }
      const eqPassed = actualStr === expected;
      return { passed: eqPassed, message: eqPassed ? `"${actual}" = "${expected}"` : `"${actual}" != "${expected}"` };

    case "not_equals":
      if (isNumericComparison) {
        const passed = actualNum !== expectedNum;
        return { passed, message: passed ? `${actual} != ${expected}` : `${actual} = ${expected}` };
      }
      const neqPassed = actualStr !== expected;
      return { passed: neqPassed, message: neqPassed ? `"${actual}" != "${expected}"` : `"${actual}" = "${expected}"` };

    case "greater_than":
      if (!isNumericComparison) return { passed: false, message: "Cannot compare non-numeric values with >" };
      const gtPassed = actualNum > expectedNum;
      return { passed: gtPassed, message: gtPassed ? `${actual} > ${expected}` : `${actual} <= ${expected}` };

    case "greater_than_or_equal":
      if (!isNumericComparison) return { passed: false, message: "Cannot compare non-numeric values with >=" };
      const gtePassed = actualNum >= expectedNum;
      return { passed: gtePassed, message: gtePassed ? `${actual} >= ${expected}` : `${actual} < ${expected}` };

    case "less_than":
      if (!isNumericComparison) return { passed: false, message: "Cannot compare non-numeric values with <" };
      const ltPassed = actualNum < expectedNum;
      return { passed: ltPassed, message: ltPassed ? `${actual} < ${expected}` : `${actual} >= ${expected}` };

    case "less_than_or_equal":
      if (!isNumericComparison) return { passed: false, message: "Cannot compare non-numeric values with <=" };
      const ltePassed = actualNum <= expectedNum;
      return { passed: ltePassed, message: ltePassed ? `${actual} <= ${expected}` : `${actual} > ${expected}` };

    case "in": {
      const values = expected.split(",").map(v => v.trim());
      const inPassed = values.includes(actualStr) || (isNumericComparison && values.some(v => parseFloat(v) === actualNum));
      return { passed: inPassed, message: inPassed ? `${actual} IN (${expected})` : `${actual} NOT IN (${expected})` };
    }

    case "not_in": {
      const values = expected.split(",").map(v => v.trim());
      const notInPassed = !values.includes(actualStr) && (!isNumericComparison || !values.some(v => parseFloat(v) === actualNum));
      return { passed: notInPassed, message: notInPassed ? `${actual} NOT IN (${expected})` : `${actual} IN (${expected})` };
    }

    case "between": {
      const [minStr, maxStr] = expected.split(",").map(v => v.trim());
      const min = parseFloat(minStr);
      const max = parseFloat(maxStr);
      if (isNaN(min) || isNaN(max) || !isNumericComparison) {
        return { passed: false, message: "BETWEEN requires numeric values in format: min,max" };
      }
      const betweenPassed = actualNum >= min && actualNum <= max;
      return { passed: betweenPassed, message: betweenPassed ? `${actual} BETWEEN ${min} AND ${max}` : `${actual} NOT BETWEEN ${min} AND ${max}` };
    }

    case "contains":
      const containsPassed = actualStr.toLowerCase().includes(expected.toLowerCase());
      return { passed: containsPassed, message: containsPassed ? `"${actual}" contains "${expected}"` : `"${actual}" does not contain "${expected}"` };

    case "starts_with":
      const startsPassed = actualStr.toLowerCase().startsWith(expected.toLowerCase());
      return { passed: startsPassed, message: startsPassed ? `"${actual}" starts with "${expected}"` : `"${actual}" does not start with "${expected}"` };

    case "ends_with":
      const endsPassed = actualStr.toLowerCase().endsWith(expected.toLowerCase());
      return { passed: endsPassed, message: endsPassed ? `"${actual}" ends with "${expected}"` : `"${actual}" does not end with "${expected}"` };

    default:
      return { passed: false, message: `Unknown operator: ${operator}` };
  }
}

function getOperatorDisplay(op: AssertionOperator): string {
  const found = OPERATORS.find(o => o.value === op);
  return found ? found.label : op;
}
