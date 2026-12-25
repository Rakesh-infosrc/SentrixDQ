/**
 * Helpers for dynamic rule SQL metadata (Additional Settings / rule.meta).
 */

export type DynamicSqlMeta = Record<string, unknown>;

export type ColumnMetadata = {
  name: string;
  type: string;
  is_partition?: boolean;
  is_cluster?: boolean;
};

export type SqlParameterBinding = {
  placeholder: string;
  parameterType: string;
  source: "column" | "expression" | "schema" | "default";
  warehouseType?: string;
  matchedColumn?: string;
  configuredValue?: string;
  suggestedValue?: string;
};

const RESERVED_META_KEYS = new Set([
  "sql_engine_version",
  "parameter_schema",
  "column_types",
  "default_parameters",
  "runtime_parameters",
  "execution_timezone",
  "timezone",
  "incremental",
]);

const EXPR_CURRENT_DATE = /^\s*current_date(?:\s*([-+])\s*(\d+))?\s*$/i;
const EXPR_CURRENT_TS = /^\s*current_timestamp(?:\s*([-+])\s*(\d+)\s*([hd]))?\s*$/i;
const EXPR_CURRENT_MONTH = /^\s*current_month\s*$/i;
const EXPR_CURRENT_YEAR = /^\s*current_year\s*$/i;

function normalizeColumnKey(name: string): string {
  return name.replace(/[_\s]+/g, "").toLowerCase();
}

/** Map warehouse ``data_type`` → dynamic SQL parameter type. */
export function warehouseTypeToParameterType(warehouseType: string | undefined): string {
  const t = (warehouseType || "").replace(/\([^)]*\)/g, "").toLowerCase().trim();
  if (!t) return "string";
  if (t.includes("bool")) return "boolean";
  if (t.includes("timestamp") || t.includes("datetime")) return "timestamp";
  if (t === "date" || (t.startsWith("date") && !t.includes("time"))) return "date";
  if (/(int|bigint|smallint|tinyint|long|short|byte)/.test(t) && !t.includes("interval") && !t.includes("point")) {
    return "integer";
  }
  if (/(float|double|decimal|numeric|real|number)/.test(t)) return "float";
  return "string";
}

export function columnMetadataToTypesMap(columns: ColumnMetadata[] | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  if (!columns?.length) return out;
  for (const c of columns) {
    if (c.name && c.type) out[c.name] = c.type;
  }
  return out;
}

function matchColumnForPlaceholder(
  placeholder: string,
  columns: ColumnMetadata[],
): ColumnMetadata | undefined {
  const key = normalizeColumnKey(placeholder);
  return columns.find((c) => normalizeColumnKey(c.name) === key);
}

function inferParameterTypeFromExpression(raw: unknown): string | null {
  if (raw === null || raw === undefined) return null;
  const text = String(raw).trim();
  if (!text) return null;
  if (EXPR_CURRENT_DATE.test(text)) return "date";
  if (EXPR_CURRENT_TS.test(text)) return "timestamp";
  if (EXPR_CURRENT_MONTH.test(text)) return "date";
  if (EXPR_CURRENT_YEAR.test(text)) return "integer";
  return null;
}

function parseParameterSchema(meta: DynamicSqlMeta): Record<string, { type: string; required: boolean }> {
  const raw = meta.parameter_schema;
  if (isRecord(raw)) {
    const schema: Record<string, { type: string; required: boolean }> = {};
    for (const [k, v] of Object.entries(raw)) {
      if (!isRecord(v)) continue;
      schema[k] = { type: String(v.type || "string"), required: v.required !== false };
    }
    return schema;
  }
  if (typeof raw === "string") {
    const parsed = parseMetaStoredValue(raw);
    if (isRecord(parsed)) return parseParameterSchema({ parameter_schema: parsed });
  }
  return {};
}

/** True when SQL uses `{{parameter}}` placeholders. */
export function sqlUsesDynamicParameters(sql: string | undefined): boolean {
  return typeof sql === "string" && sql.includes("{{");
}

/** Placeholder names from SQL, e.g. `{{pay}}` → `pay`. */
export function parseSqlPlaceholders(sql: string): string[] {
  const names: string[] = [];
  const re = /\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(sql)) !== null) {
    names.push(m[1]);
  }
  return [...new Set(names)];
}

/** Parameter keys with a value in meta (loose keys + ``default_parameters`` JSON). */
export function getConfiguredParameterKeys(meta: DynamicSqlMeta): Set<string> {
  const keys = new Set<string>();
  for (const k of Object.keys(looseParametersFromMeta(meta))) {
    keys.add(k);
  }
  const dp = meta.default_parameters;
  if (isRecord(dp)) {
    for (const k of Object.keys(dp)) keys.add(k);
  } else if (typeof dp === "string") {
    const parsed = parseMetaStoredValue(dp);
    if (isRecord(parsed)) {
      for (const k of Object.keys(parsed)) keys.add(k);
    }
  }
  return keys;
}

export function missingSqlPlaceholders(sql: string, meta: DynamicSqlMeta): string[] {
  return parseSqlPlaceholders(sql).filter((p) => !getConfiguredParameterKeys(meta).has(p));
}

/** Meta keys entered as plain key/value (e.g. pay → CASH) become runtime parameters. */
export function looseParametersFromMeta(meta: DynamicSqlMeta): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(meta)) {
    if (RESERVED_META_KEYS.has(k)) continue;
    if (v === null || v === undefined) continue;
    out[k] = parseMetaStoredValue(v);
  }
  return out;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

/** Parse JSON-looking meta values edited as strings in the key/value UI. */
export function parseMetaStoredValue(val: unknown): unknown {
  if (val === null || val === undefined) return val;
  if (typeof val !== "string") return val;
  const t = val.trim();
  if (!t) return "";
  if ((t.startsWith("{") && t.endsWith("}")) || (t.startsWith("[") && t.endsWith("]"))) {
    try {
      return JSON.parse(t);
    } catch {
      return val;
    }
  }
  if (t === "true") return true;
  if (t === "false") return false;
  if (/^-?\d+$/.test(t)) return Number(t);
  return val;
}

/** Extract meta from rule editor params; removes ``meta`` from params (for kwargs). */
export function extractMetaFromParams(params: Record<string, unknown>): DynamicSqlMeta {
  const out: DynamicSqlMeta = {};
  const m = params["meta"];
  if (Array.isArray(m)) {
    for (const el of m) {
      if (isRecord(el) && typeof el["key"] === "string") {
        const key = String(el["key"]).trim();
        if (!key) continue;
        out[key] = parseMetaStoredValue(el["value"]);
      }
    }
  } else if (isRecord(m)) {
    for (const [k, v] of Object.entries(m)) {
      out[k] = parseMetaStoredValue(v);
    }
  }
  delete params["meta"];
  return out;
}

/** Merge persisted rule.meta (+ legacy kwargs.meta) into editor params for Meta key/value UI. */
export function mergeMetaIntoEditorParams(
  params: Record<string, unknown>,
  meta: DynamicSqlMeta | undefined,
  legacyKwargsMeta?: unknown,
): void {
  const merged: DynamicSqlMeta = {};
  if (isRecord(legacyKwargsMeta)) {
    Object.assign(merged, legacyKwargsMeta);
  }
  if (meta && isRecord(meta)) {
    Object.assign(merged, meta);
  }
  if (!Object.keys(merged).length) return;

  const display: Record<string, string> = {};
  for (const [k, v] of Object.entries(merged)) {
    if (v === null || v === undefined) continue;
    display[k] =
      typeof v === "string" ? v : typeof v === "number" || typeof v === "boolean" ? String(v) : JSON.stringify(v);
  }
  params["meta"] = display;
}

/** Infer parameter bindings for UI hints and auto schema (column name = placeholder name). */
export function inferSqlParameterBindings(
  sql: string | undefined,
  meta: DynamicSqlMeta,
  columnMetadata?: ColumnMetadata[],
): SqlParameterBinding[] {
  const s = (sql || "").trim();
  if (!s.includes("{{")) return [];

  const placeholders = parseSqlPlaceholders(s);
  const enriched = enrichMetaWithSqlPlaceholders(meta, sql, columnMetadata);
  const schema = parseParameterSchema(enriched);
  const defaults: Record<string, unknown> = {};
  const dp = enriched.default_parameters;
  if (isRecord(dp)) Object.assign(defaults, dp);
  else if (typeof dp === "string") {
    const parsed = parseMetaStoredValue(dp);
    if (isRecord(parsed)) Object.assign(defaults, parsed);
  }
  Object.assign(defaults, looseParametersFromMeta(enriched));

  return placeholders.map((placeholder) => {
    const configured = defaults[placeholder];
    const configuredStr =
      configured === undefined || configured === null ? undefined : String(configured);
    const col = columnMetadata?.length ? matchColumnForPlaceholder(placeholder, columnMetadata) : undefined;
    const exprType = configuredStr ? inferParameterTypeFromExpression(configuredStr) : null;
    const colParamType = col ? warehouseTypeToParameterType(col.type) : null;
    const schemaType = schema[placeholder]?.type;

    let parameterType = "string";
    let source: SqlParameterBinding["source"] = "default";
    if (schemaType && schemaType !== "string") {
      parameterType = schemaType;
      source = "schema";
    } else if (colParamType) {
      parameterType = colParamType;
      source = "column";
    } else if (exprType) {
      parameterType = exprType;
      source = "expression";
    }

    const suggestedValue =
      parameterType === "date" && !configuredStr
        ? "current_date"
        : parameterType === "timestamp" && !configuredStr
          ? "current_timestamp"
          : undefined;

    return {
      placeholder,
      parameterType,
      source,
      warehouseType: col?.type,
      matchedColumn: col?.name,
      configuredValue: configuredStr,
      suggestedValue,
    };
  });
}

/** Default dynamic SQL meta keys when user saves a templated QueryExpectations rule. */
/** Merge SQL placeholders into ``default_parameters`` using loose meta keys (e.g. pay → CASH). */
export function enrichMetaWithSqlPlaceholders(
  meta: DynamicSqlMeta,
  sql: string | undefined,
  columnMetadata?: ColumnMetadata[],
): DynamicSqlMeta {
  const s = (sql || "").trim();
  if (!s.includes("{{")) return { ...meta };

  const placeholders = parseSqlPlaceholders(s);
  if (!placeholders.length) return { ...meta };

  const out: DynamicSqlMeta = { ...meta };
  const mergedDefaults: Record<string, unknown> = {};
  const dp = out.default_parameters;
  if (isRecord(dp)) {
    Object.assign(mergedDefaults, dp);
  } else if (typeof dp === "string") {
    const parsed = parseMetaStoredValue(dp);
    if (isRecord(parsed)) Object.assign(mergedDefaults, parsed);
  }
  Object.assign(mergedDefaults, looseParametersFromMeta(out));

  for (const name of placeholders) {
    if (mergedDefaults[name] !== undefined) continue;
    const top = out[name];
    if (top !== undefined && top !== null && !RESERVED_META_KEYS.has(name)) {
      mergedDefaults[name] = parseMetaStoredValue(top);
    }
  }

  if (Object.keys(mergedDefaults).length) {
    out.default_parameters = mergedDefaults;
  }

  if (columnMetadata?.length) {
    out.column_types = columnMetadataToTypesMap(columnMetadata);
  }

  const schema = parseParameterSchema(out);
  for (const name of placeholders) {
    const existing = schema[name];
    if (existing && existing.type !== "string") continue;

    const col = columnMetadata?.length ? matchColumnForPlaceholder(name, columnMetadata) : undefined;
    const colType = col ? warehouseTypeToParameterType(col.type) : null;
    const val = mergedDefaults[name];
    const exprType = inferParameterTypeFromExpression(val);

    const inferred = colType || exprType;
    if (!inferred) continue;
    schema[name] = { type: inferred, required: true };
  }
  if (Object.keys(schema).length) {
    out.parameter_schema = schema;
  }

  return out;
}

export function ensureDynamicSqlMetaDefaults(
  meta: DynamicSqlMeta,
  expectation: string,
  sql: string | undefined,
  columnMetadata?: ColumnMetadata[],
): DynamicSqlMeta {
  let out = { ...meta };
  if (expectation !== "QueryExpectations") return out;
  const s = (sql || "").trim();
  if (!s.includes("{{")) return out;
  if (out.sql_engine_version === undefined || out.sql_engine_version === null || out.sql_engine_version === "") {
    out.sql_engine_version = 1;
  }
  out = enrichMetaWithSqlPlaceholders(out, sql, columnMetadata);
  return out;
}

export function metaToPreviewPayload(
  meta: DynamicSqlMeta,
  sql?: string,
  columnMetadata?: ColumnMetadata[],
): {
  parameter_schema?: Record<string, { type: string; required: boolean }>;
  default_parameters?: Record<string, unknown>;
  column_types?: Record<string, string>;
  timezone?: string;
} {
  const enriched = sql ? enrichMetaWithSqlPlaceholders(meta, sql, columnMetadata) : meta;
  const parameter_schema = enriched.parameter_schema;
  const default_parameters = enriched.default_parameters;
  const timezone =
    typeof enriched.execution_timezone === "string"
      ? enriched.execution_timezone
      : typeof enriched.timezone === "string"
        ? enriched.timezone
        : undefined;

  const column_types = enriched.column_types;
  const out: {
    parameter_schema?: Record<string, { type: string; required: boolean }>;
    default_parameters?: Record<string, unknown>;
    column_types?: Record<string, string>;
    timezone?: string;
  } = {};

  if (isRecord(parameter_schema)) {
    const schema: Record<string, { type: string; required: boolean }> = {};
    for (const [k, v] of Object.entries(parameter_schema)) {
      if (!isRecord(v)) continue;
      schema[k] = {
        type: String(v.type || "string"),
        required: v.required !== false,
      };
    }
    if (Object.keys(schema).length) out.parameter_schema = schema;
  }

  const mergedDefaults: Record<string, unknown> = {};
  if (isRecord(default_parameters)) {
    Object.assign(mergedDefaults, default_parameters);
  } else if (typeof default_parameters === "string") {
    const parsed = parseMetaStoredValue(default_parameters);
    if (isRecord(parsed)) Object.assign(mergedDefaults, parsed);
  }
  Object.assign(mergedDefaults, looseParametersFromMeta(enriched));
  if (Object.keys(mergedDefaults).length) {
    out.default_parameters = mergedDefaults;
  }

  if (isRecord(column_types) && Object.keys(column_types).length) {
    out.column_types = column_types as Record<string, string>;
  }

  if (timezone) out.timezone = timezone;
  return out;
}

export function formatMissingParameterHelp(sql: string, meta: DynamicSqlMeta): string {
  const missing = missingSqlPlaceholders(sql, meta);
  if (!missing.length) return "";
  const hints = missing.map(
    (p) =>
      `add key "${p}" with value (e.g. CASH) and click Add Pair, or put "${p}" inside default_parameters JSON`,
  );
  return ` Missing: ${missing.join(", ")}. To fix: ${hints.join("; ")}.`;
}

/** Detect `{param}` that is not `{{param}}` (common typo). */
export function detectSingleBracePlaceholders(sql: string): string[] {
  const bad: string[] = [];
  const re = /\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(sql)) !== null) {
    const start = m.index;
    const before = start > 0 ? sql[start - 1] : "";
    const after = sql[start + 1] ?? "";
    if (before === "{" || after === "{") continue;
    bad.push(m[1]);
  }
  return [...new Set(bad)];
}

export function suggestMustachePlaceholderFix(sql: string): string {
  return sql.replace(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g, (match, name, offset) => {
    const before = offset > 0 ? sql[offset - 1] : "";
    if (before === "{") return match;
    return `{{${name}}}`;
  });
}

export type SqlPreviewResult = {
  valid: boolean;
  resolved_sql?: string | null;
  errors?: Array<{ code: string; message: string }>;
  warnings?: string[];
};

/** Resolve templated SQL via preview API (used by Run Query in rule editor). */
export async function resolveSqlTemplateForRun(
  apiPostJson: <T>(path: string, body: unknown) => Promise<T>,
  opts: {
    sqlTemplate: string;
    dialect: string;
    metaRaw?: Record<string, string> | Record<string, unknown>;
    timezone?: string;
    columnMetadata?: ColumnMetadata[];
  },
): Promise<{ sql: string; previewWarnings: string[] }> {
  const paramsCopy: Record<string, unknown> = { meta: opts.metaRaw ?? {} };
  let meta = extractMetaFromParams(paramsCopy);
  meta = enrichMetaWithSqlPlaceholders(meta, opts.sqlTemplate, opts.columnMetadata);
  const payloadMeta = metaToPreviewPayload(meta, opts.sqlTemplate, opts.columnMetadata);
  const body = {
    sql_template: opts.sqlTemplate.trim(),
    parameters: {},
    dialect: opts.dialect || "generic",
    timezone: opts.timezone || payloadMeta.timezone || "UTC",
    ...payloadMeta,
  };
  const res = await apiPostJson<SqlPreviewResult>("/dq/rules/sql/preview", body);
  const previewWarnings = (res.warnings ?? []).filter(
    (w) => !/placeholders found|SQL is static/i.test(w),
  );
  if (!res.valid) {
    let msg = res.errors?.map((e) => e.message).join("; ") || "SQL template could not be resolved";
    if (msg.includes("Missing required parameter")) {
      msg += formatMissingParameterHelp(opts.sqlTemplate, meta);
    }
    throw new Error(msg);
  }
  if (!res.resolved_sql?.trim()) {
    throw new Error("Preview did not return resolved SQL");
  }
  return { sql: res.resolved_sql, previewWarnings };
}
