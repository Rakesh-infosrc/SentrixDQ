import type { ColumnMappingRow, SchemaMatchPayload, SuggestedRule } from "./types";

const norm = (s: string) => s.trim().toLowerCase();

export function buildColumnMappingRows(schema: SchemaMatchPayload): ColumnMappingRow[] {
  const matchedSet = new Set(schema.matched_columns.map(norm));
  const fileSet = new Set(
    [...schema.matched_columns, ...schema.missing_columns].map(norm),
  );
  const rows: ColumnMappingRow[] = [];

  for (const fileCol of [...schema.matched_columns, ...schema.missing_columns]) {
    const isMatched = matchedSet.has(norm(fileCol));
    rows.push({
      fileColumn: fileCol,
      tableColumn: isMatched ? fileCol : null,
      status: isMatched ? "matched" : "missing",
    });
  }

  for (const tableCol of schema.extra_table_columns ?? []) {
    if (!fileSet.has(norm(tableCol))) {
      rows.push({
        fileColumn: "—",
        tableColumn: tableCol,
        status: "table_only",
      });
    }
  }

  return rows;
}

export function formatMatchScore(score: number): string {
  return `${Math.round(score * 100)}%`;
}

export function ruleDisplayName(rule: { rule_name?: string; rule_id?: string; expectation?: string }): string {
  return (
    rule.rule_name ||
    rule.rule_id ||
    rule.expectation ||
    "Suggested rule"
  );
}

export function rulePrimaryColumn(rule: {
  column?: string;
  columns?: string[];
}): string {
  if (rule.column) return rule.column;
  if (rule.columns?.length) return rule.columns.join(", ");
  return "—";
}

/** Map suggest-rules preview payload to POST /tables/.../rules/batch body items. */
export function suggestedRuleToBatchPayload(rule: SuggestedRule): Record<string, unknown> {
  const expectation = String(
    rule.expectation ?? (rule as { expectation_type?: string }).expectation_type ?? "",
  ).trim();
  const ruleId = String(rule.rule_id ?? "").trim();
  if (!ruleId || !expectation) {
    throw new Error("Each rule must have rule_id and expectation.");
  }
  const payload: Record<string, unknown> = {
    rule_id: ruleId,
    rule_name: rule.rule_name ?? ruleDisplayName(rule),
    rule_source: "suggest",
    expectation,
    category: rule.category ?? undefined,
    kwargs: rule.kwargs ?? {},
    severity: String(rule.severity ?? "MEDIUM").toUpperCase(),
    weight: typeof rule.weight === "number" ? rule.weight : 1,
    enabled: rule.enabled !== false,
    meta: rule.meta ?? {},
  };
  const cols = Array.isArray(rule.columns)
    ? rule.columns.map((c) => String(c).trim()).filter(Boolean)
    : [];
  if (cols.length > 1) {
    payload.columns = cols;
  } else if (cols.length === 1) {
    payload.column = cols[0];
  } else if (rule.column) {
    payload.column = rule.column;
  }
  return payload;
}
