export type ImportFormat = "yaml" | "json";

export type ImportValidationError = {
  code?: string;
  line?: number;
  column?: number;
  rule_index?: number;
  field?: string;
  message: string;
  details?: Record<string, string>;
};

/** Non-destructive notifications (user guidance, not "hard errors"). */
export const IMPORT_SCOPE_NOTIFICATION_CODES = new Set([
  "TABLE_MISMATCH",
  "DATASOURCE_MISMATCH",
  "COLUMN_NOT_IN_TABLE",
]);

export type ImportPreviewRule = {
  index: number;
  rule_name: string;
  category: string;
  expectation: string;
  column: string | null;
  severity: string;
  weight: number;
  rule_source: string;
};

export type ImportDuplicate = {
  import_index: number;
  rule_name: string;
  existing_rule_id?: string;
  message: string;
};

export type ImportPreviewResponse = {
  valid: boolean;
  errors: ImportValidationError[];
  rules: ImportPreviewRule[];
  summary: {
    rules_detected?: number;
    by_category?: Record<string, number>;
  };
  duplicates: ImportDuplicate[];
};

export type DuplicateAction = "skip" | "overwrite" | "import_new";

export type RuleOverride = {
  rule_index: number;
  severity?: string;
  weight?: number;
  rule_name?: string;
};

export type ImportCommitResponse = {
  status: string;
  message: string;
  stats?: {
    imported: number;
    skipped: number;
    overwritten: number;
    total_rules: number;
  };
};
