export type SuggestedRule = {
  rule_id?: string;
  rule_name?: string;
  expectation?: string;
  column?: string;
  columns?: string[];
  kwargs?: Record<string, unknown>;
  severity?: string;
  schema_status?: string;
  meta?: Record<string, unknown>;
  [key: string]: unknown;
};

export type SchemaMatchPayload = {
  table_column_count: number;
  file_column_count: number;
  matched_columns: string[];
  missing_columns: string[];
  extra_table_columns?: string[];
  match_score: number;
  low_match_warning: boolean;
};

export type SuggestRulesGenerateResp = {
  profile_summary?: string | null;
  suggested_rules: SuggestedRule[];
  config_text_json: string;
  profiling_summary: Record<string, unknown>;
  schema_match?: SchemaMatchPayload;
  column_discovery_note?: string | null;
  validation_rejections?: string[];
  datasource?: string;
  connection_id?: string | null;
};

export type ColumnMappingRow = {
  fileColumn: string;
  tableColumn: string | null;
  status: "matched" | "missing" | "table_only";
};
