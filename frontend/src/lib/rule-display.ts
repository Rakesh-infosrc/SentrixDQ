/**
 * Display helpers for DQ rules — never show technical ``rule_id`` to end users.
 */

export type RuleNameFields = {
  rule_name?: string | null;
  rule_id?: string | null;
  expectation?: string | null;
  column?: string | null;
  columns?: string[] | null;
};

function humanizeColumn(col: string | null | undefined): string {
  const raw = (col || "").trim();
  if (!raw) return "Record";
  return raw
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1).toLowerCase())
    .join(" ");
}

function primaryColumn(rule: RuleNameFields): string | null {
  if (rule.column?.trim()) return rule.column.trim();
  if (Array.isArray(rule.columns) && rule.columns[0]) return String(rule.columns[0]);
  return null;
}

/** Client-side fallback when API has not yet backfilled rule_name (still not rule_id). */
export function fallbackRuleName(rule: RuleNameFields): string {
  const exp = (rule.expectation || "").replace(/^expect_/, "").replace(/_/g, " ").trim();
  const col = primaryColumn(rule);
  const label = humanizeColumn(col);
  const expL = exp.toLowerCase();

  if (expL.includes("not_be_null") || expL.includes("not be null")) {
    return `${label} Completeness Check`;
  }
  if (expL.includes("unique")) {
    return `${label} Uniqueness Check`;
  }
  if (expL.includes("of_type") || expL.includes("be of type")) {
    return `${label} Data Type Validation`;
  }
  if (expL.includes("match_regex") || expL.includes("like_pattern")) {
    return `${label} Format Validation`;
  }
  if (expL.includes("between")) {
    return `${label} Range Validation`;
  }
  if (expL.includes("sql") || expL.includes("row_count")) {
    return "Table Row Count Validation";
  }
  if (col && exp) {
    return `${label} — ${exp.replace(/\b\w/g, (c) => c.toUpperCase())}`;
  }
  return exp ? exp.replace(/\b\w/g, (c) => c.toUpperCase()) : "Data Quality Rule";
}

/** Primary label for UI, history, alerts, and search. */
export function displayRuleName(rule: RuleNameFields): string {
  const name = (rule.rule_name || "").trim();
  if (name) return name;
  return fallbackRuleName(rule);
}

/** Search haystack for rule list filtering (excludes rule_id). */
export function ruleSearchHaystack(rule: RuleNameFields): string {
  const parts = [
    displayRuleName(rule),
    rule.expectation || "",
    rule.column || "",
    ...(rule.columns || []),
  ];
  return parts.join(" ").toLowerCase();
}
