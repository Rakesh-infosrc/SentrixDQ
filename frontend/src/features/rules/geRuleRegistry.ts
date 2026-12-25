export type GreatExpectationsCategory =
  | "Completeness & Structure"
  | "Uniqueness & Distinctness"
  | "Numeric & Distribution"
  | "Validity / Type / Pattern"
  | "Table / Volume"
  | "Time-Series & Freshness"
  | "Cross-Table & Referential"
  | "SCD Type 2 & IoT Signal"
  | "Custom SQL / Query-Based";

export type RuleFieldType =
  | "column"
  | "columns"
  | "number"
  | "string"
  | "percent"
  | "boolean"
  | "stringList"
  | "dataType"
  | "dataTypeList"
  | "orderedColumns"
  | "sql"
  | "datasource"
  | "keyValue"
  | "resultFormat";

/** Spark / Databricks SQL types supported by type-validation expectations. */
export const SPARK_DATA_TYPES = [
  "STRING",
  "INT",
  "INTEGER",
  "BIGINT",
  "SMALLINT",
  "TINYINT",
  "FLOAT",
  "DOUBLE",
  "DECIMAL",
  "BOOLEAN",
  "DATE",
  "TIMESTAMP",
  "BINARY",
  "ARRAY",
  "MAP",
  "STRUCT",
] as const;

export type SparkDataType = (typeof SPARK_DATA_TYPES)[number];

export type RuleFieldDef = {
  /** unique within a rule */
  name: string;
  label: string;
  type: RuleFieldType;
  placeholder?: string;
  description?: string;
  /** Minimum items for list/columns fields. */
  minItems?: number;
  /** Input format guidance shown in the info tooltip. */
  format?: string;
  /** Example value shown in the info tooltip. */
  example?: string;
};

export type GreatExpectationsRuleDef = {
  id: string;
  category: GreatExpectationsCategory;
  displayName: string;
  description?: string;
  required: RuleFieldDef[];
  optional?: RuleFieldDef[];
};

/** Base defaults for all expectations (Table, Aggregate, etc.) */
const baseDefaults: RuleFieldDef[] = [
  { name: "meta", label: "Meta", type: "keyValue", description: "Key/value metadata for lineage and ownership." },
];

/** Advanced defaults for Column Map expectations (row-by-row checks) */
const columnMapDefaults: RuleFieldDef[] = [
  { name: "mostly", label: "Mostly", type: "percent", placeholder: "e.g. 0.95", description: "Pass threshold (0–1). Only valid for row-by-row checks." },
  {
    name: "row_condition",
    label: "Row condition (filter)",
    type: "string",
    placeholder: "e.g. status == 'active' and amount > 0",
    description: "Optional filter applied before validation. On Databricks, use SQL-like syntax (e.g. col > 0).",
  },
  ...baseDefaults,
];

/** Optional fields for Table expectations (Row count, etc.) */
const tableDefaults: RuleFieldDef[] = [
  {
    name: "row_condition",
    label: "Row condition (filter)",
    type: "string",
    placeholder: "e.g. status == 'active'",
    description: "Optional filter applied before validation. On Databricks, use SQL-like syntax.",
  },
  ...baseDefaults,
];

/** Optional fields for Custom SQL / Query-Based rules. Row condition, condition parser, and result format are not used for custom query checks. */
const optionalForCustomQuery: RuleFieldDef[] = [
  { name: "mostly", label: "Mostly", type: "percent", placeholder: "e.g. 0.95", description: "Pass threshold (0–1)." },
  {
    name: "meta",
    label: "Additional settings (dynamic SQL)",
    type: "keyValue",
  },
];

// NOTE: This is a UI-focused registry. We keep it explicit so the form can render only relevant inputs.
export const GE_RULES: GreatExpectationsRuleDef[] = [
  // -------------------------
  // Completeness & Structure
  // -------------------------
  {
    id: "expect_column_values_to_not_be_null",
    category: "Completeness & Structure",
    displayName: "Column values not null",
    required: [{ name: "columns", label: "Column(s)", type: "columns" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_be_null",
    category: "Completeness & Structure",
    displayName: "Column values null",
    required: [{ name: "columns", label: "Column(s)", type: "columns" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_proportion_of_non_null_values_to_be_between",
    category: "Completeness & Structure",
    displayName: "Non-null proportion between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min Proportion", type: "percent", placeholder: "e.g. 0.90" },
      { name: "max_value", label: "Max Proportion", type: "percent", placeholder: "e.g. 1.00" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_to_exist",
    category: "Completeness & Structure",
    displayName: "Column exists",
    required: [{ name: "column", label: "Column", type: "string", placeholder: "e.g. order_id" }],
    optional: [{ name: "column_index", label: "Column Index", type: "number", placeholder: "Optional position" }, ...columnMapDefaults],
  },
  {
    id: "expect_table_column_count_to_be_between",
    category: "Completeness & Structure",
    displayName: "Table column count between",
    required: [
      { name: "min_value", label: "Min Columns", type: "number" },
      { name: "max_value", label: "Max Columns", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_table_column_count_to_equal",
    category: "Completeness & Structure",
    displayName: "Table column count equals",
    required: [{ name: "value", label: "Column Count", type: "number" }],
    optional: baseDefaults,
  },
  {
    id: "expect_table_columns_to_match_ordered_list",
    category: "Completeness & Structure",
    displayName: "Columns match ordered list",
    required: [{ name: "column_list", label: "Column List", type: "orderedColumns" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_table_columns_to_match_set",
    category: "Completeness & Structure",
    displayName: "Columns match set",
    required: [{ name: "column_set", label: "Column Set", type: "stringList" }],
    optional: columnMapDefaults,
  },

  // -------------------------
  // Uniqueness & Distinctness
  // -------------------------
  {
    id: "expect_column_values_to_be_unique",
    category: "Uniqueness & Distinctness",
    displayName: "Column values unique",
    required: [{ name: "columns", label: "Column(s)", type: "columns" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_select_column_values_to_be_unique_within_record",
    category: "Uniqueness & Distinctness",
    displayName: "Selected columns unique within record",
    required: [
      {
        name: "columns",
        label: "Columns (select at least 2)",
        type: "columns",
        minItems: 2,
        description: "Checks that the selected columns have distinct values within each row.",
      },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_distinct_values_to_be_in_set",
    category: "Uniqueness & Distinctness",
    displayName: "Distinct values in set",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "value_set", label: "Allowed Values", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_distinct_values_to_contain_set",
    category: "Uniqueness & Distinctness",
    displayName: "Distinct values contain set",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "value_set", label: "Required Values", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_distinct_values_to_equal_set",
    category: "Uniqueness & Distinctness",
    displayName: "Distinct values equal set",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "value_set", label: "Exact Values", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_unique_value_count_to_be_between",
    category: "Uniqueness & Distinctness",
    displayName: "Unique value count between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min Count", type: "number" },
      { name: "max_value", label: "Max Count", type: "number" },
    ],
    optional: columnMapDefaults,
  },

  // -------------------------
  // Numeric & Distribution
  // -------------------------
  {
    id: "expect_column_values_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column values between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min Value", type: "number" },
      { name: "max_value", label: "Max Value", type: "number" },
    ],
    optional: [{ name: "strict_min", label: "Strict Min", type: "boolean" }, { name: "strict_max", label: "Strict Max", type: "boolean" }, ...columnMapDefaults],
  },
  {
    id: "expect_column_min_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column min between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_column_max_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column max between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_column_mean_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column mean between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_column_median_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column median between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_column_stdev_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column stdev between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_column_sum_to_be_between",
    category: "Numeric & Distribution",
    displayName: "Column sum between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min", type: "number" },
      { name: "max_value", label: "Max", type: "number" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_pair_values_A_to_be_greater_than_B",
    category: "Numeric & Distribution",
    displayName: "Column A > Column B",
    required: [
      { name: "column_A", label: "Column A", type: "column" },
      { name: "column_B", label: "Column B", type: "column" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_z_scores_to_be_less_than",
    category: "Numeric & Distribution",
    displayName: "Z-scores < threshold",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "threshold", label: "Threshold", type: "number", placeholder: "e.g. 3" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_kl_divergence_to_be_less_than",
    category: "Numeric & Distribution",
    displayName: "KL divergence < threshold",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "threshold", label: "Threshold", type: "number" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_multicolumn_sum_to_equal",
    category: "Numeric & Distribution",
    displayName: "Multi-column sum equals",
    required: [
      { name: "columns", label: "Columns", type: "columns" },
      { name: "sum_total", label: "Sum Total", type: "number" },
    ],
    optional: columnMapDefaults,
  },

  // -------------------------
  // Validity / Type / Pattern
  // -------------------------
  {
    id: "expect_column_values_to_be_in_set",
    category: "Validity / Type / Pattern",
    displayName: "Values in set",
    description: "Validates that column values are present in a specific list of strings or numbers (e.g. ['Pending', 'Active']).",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "value_set", label: "Allowed Values", type: "stringList", description: "The list of specific data values to allow (e.g. Red, Blue, Green)." },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_be_in_type_list",
    category: "Validity / Type / Pattern",
    displayName: "Values in type list",
    description: "Checks if the column data type is one of the types in the list (e.g. ['INTEGER', 'FLOAT']). Note: This checks data types, not specific values.",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "type_list", label: "Type List", type: "dataTypeList", description: "Select one or more valid data types (e.g. STRING, INTEGER, BOOLEAN)." },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_be_of_type",
    category: "Validity / Type / Pattern",
    displayName: "Values of type",
    description: "Ensures all values in a column are of a specific target data type (e.g. 'INTEGER').",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "type_", label: "Type", type: "dataType", description: "The expected data type for this column (e.g. STRING, BIGINT)." },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_value_lengths_to_be_between",
    category: "Validity / Type / Pattern",
    displayName: "Value lengths between",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "min_value", label: "Min Length", type: "number" },
      { name: "max_value", label: "Max Length", type: "number" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_value_lengths_to_equal",
    category: "Validity / Type / Pattern",
    displayName: "Value lengths equal",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "value", label: "Length", type: "number" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_match_like_pattern",
    category: "Validity / Type / Pattern",
    displayName: "Values match LIKE pattern",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "like_pattern", label: "LIKE Pattern", type: "string", placeholder: "e.g. %@example.com" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_match_like_pattern_list",
    category: "Validity / Type / Pattern",
    displayName: "Values match LIKE pattern list",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "like_pattern_list", label: "LIKE Patterns", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_match_regex",
    category: "Validity / Type / Pattern",
    displayName: "Values match regex",
    required: [
      { name: "columns", label: "Column(s)", type: "columns" },
      { name: "regex", label: "Regex", type: "string", placeholder: "e.g. ^[A-Za-z0-9._%+-]+@...$" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_match_regex_list",
    category: "Validity / Type / Pattern",
    displayName: "Values match regex list",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "regex_list", label: "Regex List", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_not_match_like_pattern",
    category: "Validity / Type / Pattern",
    displayName: "Values do NOT match LIKE pattern",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "like_pattern", label: "LIKE Pattern", type: "string" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_not_match_like_pattern_list",
    category: "Validity / Type / Pattern",
    displayName: "Values do NOT match LIKE patterns",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "like_pattern_list", label: "LIKE Patterns", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_not_match_regex",
    category: "Validity / Type / Pattern",
    displayName: "Values do NOT match regex",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "regex", label: "Regex", type: "string" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_not_match_regex_list",
    category: "Validity / Type / Pattern",
    displayName: "Values do NOT match regex list",
    required: [
      { name: "column", label: "Column", type: "column" },
      { name: "regex_list", label: "Regex List", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },

  // -------------------------
  // Table / Volume
  // -------------------------
  {
    id: "expect_table_row_count_to_be_between",
    category: "Table / Volume",
    displayName: "Row count between",
    required: [
      { name: "min_value", label: "Min Rows", type: "number" },
      { name: "max_value", label: "Max Rows", type: "number" },
    ],
    optional: tableDefaults,
  },
  {
    id: "expect_table_row_count_to_equal",
    category: "Table / Volume",
    displayName: "Row count equals",
    required: [{ name: "value", label: "Row Count", type: "number" }],
    optional: tableDefaults,
  },

  // -------------------------
  // Custom SQL / Query-Based
  // -------------------------
  {
    id: "QueryExpectations",
    category: "Custom SQL / Query-Based",
    displayName: "Query Expectations",
    required: [
      { name: "datasource", label: "Datasource", type: "datasource" },
      { name: "sql", label: "SQL", type: "sql", placeholder: "Write a query-based expectation" },
    ],
    optional: optionalForCustomQuery,
  },
  // -------------------------
  // Time-Series & Freshness
  // -------------------------
  {
    id: "expect_data_freshness",
    category: "Time-Series & Freshness",
    displayName: "Data freshness (max age minutes)",
    required: [
      { name: "column", label: "Timestamp Column", type: "column" },
      { name: "max_age_minutes", label: "Max Age (Minutes)", type: "number", placeholder: "e.g. 60" },
    ],
    optional: [
      { name: "mode", label: "Mode (incremental | full_table)", type: "string", placeholder: "full_table" },
      ...columnMapDefaults,
    ],
  },
  {
    id: "expect_data_fresh_per_time_window",
    category: "Time-Series & Freshness",
    displayName: "Fresh records per time window",
    required: [
      { name: "column", label: "Timestamp Column", type: "column" },
      { name: "window_minutes", label: "Window (Minutes)", type: "number", placeholder: "e.g. 60" },
      { name: "min_records_per_window", label: "Min Records / Window", type: "number", placeholder: "e.g. 1" },
    ],
    optional: [
      { name: "lookback_windows", label: "Lookback Windows", type: "number", placeholder: "e.g. 24" },
      ...columnMapDefaults,
    ],
  },
  {
    id: "expect_no_time_series_gaps",
    category: "Time-Series & Freshness",
    displayName: "No time-series gaps",
    required: [
      { name: "column", label: "Timestamp Column", type: "column" },
      { name: "window_minutes", label: "Window (Minutes)", type: "number", placeholder: "e.g. 60" },
    ],
    optional: [
      { name: "group_by", label: "Group By Columns (e.g. hardware_id)", type: "columns" },
      ...columnMapDefaults,
    ],
  },
  {
    id: "expect_column_values_not_in_future",
    category: "Time-Series & Freshness",
    displayName: "Timestamps not in future",
    required: [{ name: "column", label: "Timestamp Column", type: "column" }],
    optional: [
      { name: "tolerance_minutes", label: "Tolerance (Minutes)", type: "number", placeholder: "60" },
      ...columnMapDefaults,
    ],
  },
  {
    id: "expect_no_rolling_aggr_outliers",
    category: "Time-Series & Freshness",
    displayName: "No rolling aggregate outliers (Z-score)",
    required: [
      { name: "column", label: "Metric Column", type: "column" },
      { name: "time_column", label: "Time Column", type: "column" },
    ],
    optional: [
      { name: "aggr_type", label: "Aggregation (avg|sum|min|max|count)", type: "string", placeholder: "avg" },
      { name: "sigma", label: "Sigma Threshold", type: "number", placeholder: "3.0" },
      { name: "lookback_num_intervals", label: "Lookback Intervals", type: "number", placeholder: "14" },
      { name: "window_minutes", label: "Bucket (Minutes)", type: "number", placeholder: "1440" },
      { name: "group_by", label: "Group By Columns", type: "columns" },
      ...columnMapDefaults,
    ],
  },
  // -------------------------
  // Cross-Table & Referential
  // -------------------------
  {
    id: "expect_foreign_key_values_to_exist",
    category: "Cross-Table & Referential",
    displayName: "Foreign key exists in reference table",
    required: [
      { name: "column", label: "Foreign Key Column", type: "column" },
      { name: "ref_table", label: "Reference Table (FQN)", type: "string", placeholder: "catalog.schema.hardware_dimension" },
      { name: "ref_column", label: "Reference Column", type: "string", placeholder: "hardware_id" },
    ],
    optional: [{ name: "null_safe", label: "Null Safe Match", type: "boolean" }, ...columnMapDefaults],
  },
  {
    id: "expect_aggr_to_match_reference_table",
    category: "Cross-Table & Referential",
    displayName: "Aggregate matches reference table",
    required: [
      { name: "ref_table", label: "Reference Table (FQN)", type: "string", placeholder: "catalog.schema.upstream_table" },
      { name: "aggr_type", label: "Aggregation (count|sum|avg|min|max)", type: "string", placeholder: "count" },
    ],
    optional: [
      { name: "column", label: "Source Column (* for count)", type: "string", placeholder: "*" },
      { name: "ref_column", label: "Reference Column", type: "string", placeholder: "*" },
      { name: "rel_tolerance", label: "Relative Tolerance (0-1)", type: "percent", placeholder: "0.01" },
      { name: "abs_tolerance", label: "Absolute Tolerance", type: "number", placeholder: "0" },
      ...baseDefaults,
    ],
  },
  {
    id: "expect_dataset_to_match_reference",
    category: "Cross-Table & Referential",
    displayName: "Dataset rows match reference table",
    required: [
      { name: "key_columns", label: "Key Columns", type: "columns" },
      { name: "ref_table", label: "Reference Table (FQN)", type: "string", placeholder: "catalog.schema.ref_table" },
    ],
    optional: [{ name: "compare_columns", label: "Value Columns to Compare", type: "columns" }, ...baseDefaults],
  },
  // -------------------------
  // SCD Type 2 & IoT Signal
  // -------------------------
  {
    id: "expect_scd2_no_overlaps",
    category: "SCD Type 2 & IoT Signal",
    displayName: "SCD Type 2 no overlapping intervals",
    required: [
      { name: "key_columns", label: "Natural Key Columns", type: "columns" },
      { name: "start_column", label: "Start Time Column", type: "string", placeholder: "scd_start_time" },
      { name: "end_column", label: "End Time Column", type: "string", placeholder: "scd_end_time" },
    ],
    optional: baseDefaults,
  },
  {
    id: "expect_array_elements_valid",
    category: "SCD Type 2 & IoT Signal",
    displayName: "Array / waveform elements valid",
    required: [
      { name: "column", label: "Array / Waveform Column", type: "column" },
      { name: "min_length", label: "Min Array Length", type: "number", placeholder: "4" },
      { name: "max_length", label: "Max Array Length", type: "number", placeholder: "262144" },
    ],
    optional: [{ name: "disallow_null_elements", label: "Disallow Null Elements", type: "boolean" }, ...columnMapDefaults],
  },
  {
    id: "expect_scalar_sentinel_absent",
    category: "SCD Type 2 & IoT Signal",
    displayName: "No IoT sentinel / unset value (e.g. 32767)",
    required: [
      { name: "column", label: "Scalar Column", type: "column" },
      { name: "sentinel_value", label: "Sentinel Value", type: "number", placeholder: "32767" },
    ],
    optional: columnMapDefaults,
  },
  // -------------------------
  // Extended Semantic & Schema Formats
  // -------------------------
  {
    id: "expect_column_values_to_be_valid_uuid",
    category: "Validity / Type / Pattern",
    displayName: "Values are valid UUID",
    required: [{ name: "column", label: "Column", type: "column" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_be_valid_ipv4",
    category: "Validity / Type / Pattern",
    displayName: "Values are valid IPv4",
    required: [{ name: "column", label: "Column", type: "column" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_column_values_to_be_valid_json",
    category: "Validity / Type / Pattern",
    displayName: "Values are valid JSON",
    required: [{ name: "column", label: "Column", type: "column" }],
    optional: columnMapDefaults,
  },
  {
    id: "expect_json_to_have_keys",
    category: "Validity / Type / Pattern",
    displayName: "JSON contains required keys",
    required: [
      { name: "column", label: "JSON Column", type: "column" },
      { name: "required_keys", label: "Required Keys", type: "stringList" },
    ],
    optional: columnMapDefaults,
  },
  {
    id: "expect_table_schema_to_match",
    category: "Completeness & Structure",
    displayName: "Table contains required schema columns",
    required: [{ name: "expected_columns", label: "Required Columns", type: "columns" }],
    optional: baseDefaults,
  },
];

export const GE_CATEGORIES: GreatExpectationsCategory[] = [
  "Completeness & Structure",
  "Uniqueness & Distinctness",
  "Numeric & Distribution",
  "Validity / Type / Pattern",
  "Table / Volume",
  "Time-Series & Freshness",
  "Cross-Table & Referential",
  "SCD Type 2 & IoT Signal",
  "Custom SQL / Query-Based",
];

export function getRulesByCategory(category: GreatExpectationsCategory) {
  return GE_RULES.filter((r) => r.category === category);
}

export function getRuleDef(ruleId: string | undefined) {
  if (!ruleId) return undefined;
  return GE_RULES.find((r) => r.id === ruleId);
}
