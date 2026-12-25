/**
 * Shared display for rule execution metrics (row scans vs proportions vs aggregates).
 */

export type RuleResultMetric = {
  key: string;
  label: string;
  value: string;
  raw_value?: unknown;
};

export type RuleResultPresentation = {
  display_mode?: string;
  metrics?: RuleResultMetric[];
  explanation?: string;
  show_row_counts?: boolean;
  rows_checked?: number | null;
  rows_failed?: number | null;
  rows_passed?: number | null;
};

export function getResultPresentation(details?: Record<string, unknown> | null): RuleResultPresentation | null {
  const pres = details?.result_presentation;
  if (!pres || typeof pres !== "object") return null;
  return pres as RuleResultPresentation;
}

export function shouldShowRowCountGrid(details?: Record<string, unknown> | null): boolean {
  const pres = getResultPresentation(details);
  if (pres) return Boolean(pres.show_row_counts);
  return true;
}

export function getMetricsForDisplay(
  details?: Record<string, unknown> | null,
  fallback?: {
    rows_checked?: number | null;
    rows_failed?: number | null;
    rows_passed?: number | null;
  },
): RuleResultMetric[] {
  const pres = getResultPresentation(details);
  if (pres?.metrics?.length) return pres.metrics;

  if (!fallback) return [];
  const metrics: RuleResultMetric[] = [];
  if (fallback.rows_checked != null) {
    metrics.push({ key: "rows_checked", label: "Rows checked", value: String(fallback.rows_checked) });
  }
  if (fallback.rows_failed != null) {
    metrics.push({ key: "rows_failed", label: "Rows failed", value: String(fallback.rows_failed) });
  }
  if (fallback.rows_passed != null) {
    metrics.push({ key: "rows_passed", label: "Rows passed", value: String(fallback.rows_passed) });
  }
  return metrics;
}

export function isSchemaDisplayMode(
  expectation?: string | null,
  details?: Record<string, unknown> | null,
  explanation?: string | null,
): boolean {
  const pres = getResultPresentation(details);
  const mode = pres?.display_mode;
  if (mode === "schema" || mode === "column_type_schema") return true;

  const result = details?.result;
  const inner =
    result && typeof result === "object" && !Array.isArray(result)
      ? (result as Record<string, unknown>).details
      : undefined;
  if (
    inner &&
    typeof inner === "object" &&
    !Array.isArray(inner) &&
    (inner as Record<string, unknown>).validation_mode === "warehouse_schema"
  ) {
    return true;
  }

  const SCHEMA = new Set([
    "expect_column_to_exist",
    "expect_table_column_count_to_be_between",
    "expect_table_column_count_to_equal",
    "expect_table_columns_to_match_ordered_list",
    "expect_table_columns_to_match_set",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_be_in_type_list",
  ]);
  if (expectation && SCHEMA.has(expectation)) return true;
  const text = String(explanation || "").toLowerCase();
  return (
    text.includes("structural check") ||
    text.includes("no data rows were scanned") ||
    text.includes("schema metadata") ||
    (text.includes("schema") && text.includes("metadata"))
  );
}
