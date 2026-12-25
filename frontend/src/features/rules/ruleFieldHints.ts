import type { RuleFieldDef, RuleFieldType } from "./geRuleRegistry";

export type FieldHint = {
  description: string;
  format?: string;
  example?: string;
};

const TYPE_HINTS: Partial<Record<RuleFieldType, FieldHint>> = {
  column: {
    description: "Choose a column from this table. On Databricks, column names are case-sensitive.",
    format: "Exact column name as shown in the catalog (e.g. TYPE, not type).",
    example: "customer_id",
  },
  columns: {
    description: "Select one or more columns to apply this rule to.",
    format: "Multi-select from the table schema.",
    example: "customer_id, email",
  },
  number: {
    description: "Enter a numeric value.",
    format: "Integer or decimal (no quotes).",
    example: "120",
  },
  percent: {
    description: "Pass threshold as a fraction of rows that must satisfy the rule.",
    format: "Decimal between 0 and 1 (e.g. 0.95 means 95% of rows must pass).",
    example: "0.95",
  },
  boolean: {
    description: "Toggle on or off.",
    format: "true / false",
  },
  string: {
    description: "Enter a text value.",
    format: "Plain text unless a pattern is specified below.",
  },
  stringList: {
    description: "Add each allowed or required value as a separate item.",
    format: "One value per entry. Use Add to append more items.",
    example: "credit_card, upi, cash",
  },
  dataType: {
    description: "Expected Spark / Databricks SQL type for the column.",
    format: "Uppercase type name from the dropdown.",
    example: "STRING",
  },
  dataTypeList: {
    description: "Select one or more allowed data types for the column.",
    format: "Uppercase Spark type names.",
    example: "STRING, BIGINT",
  },
  orderedColumns: {
    description: "Define the exact column order expected in the table.",
    format: "Drag to reorder or add columns in sequence.",
    example: "customer_id, email, age",
  },
  sql: {
    description: "SQL query used to validate data. The result determines pass or fail.",
    format: "Valid SQL for the selected datasource. Use the preview panel to test.",
    example: "SELECT COUNT(*) AS cnt FROM {table} WHERE age < 0",
  },
  datasource: {
    description: "Warehouse platform that will run the SQL query.",
    format: "databricks | snowflake | bigquery",
  },
  keyValue: {
    description: "Optional metadata or dynamic SQL parameters as key/value pairs.",
    format: "Key: parameter name, Value: default or binding.",
  },
  resultFormat: {
    description: "How much detail Great Expectations returns in the result payload.",
    format: "BASIC | SUMMARY | COMPLETE",
  },
};

const NAME_HINTS: Record<string, FieldHint> = {
  min_value: {
    description: "Lower bound (inclusive unless Strict Min is enabled).",
    format: "Number; must be less than or equal to Max when both are set.",
    example: "0",
  },
  max_value: {
    description: "Upper bound (inclusive unless Strict Max is enabled).",
    format: "Number; must be greater than or equal to Min when both are set.",
    example: "120",
  },
  value: {
    description: "Exact value the rule must match.",
    format: "Number matching the rule context (row count, column count, length, etc.).",
    example: "1500",
  },
  value_set: {
    description: "List of allowed or required distinct values.",
    format: "One entry per value. Matching is case-sensitive unless configured otherwise.",
    example: "credit_card, debit_card, upi",
  },
  type_: {
    description: "Expected data type for every non-null value in the column.",
    format: "Spark type name (STRING, BIGINT, DOUBLE, etc.).",
    example: "STRING",
  },
  type_list: {
    description: "Allowed data types for the column (not value lists).",
    format: "One or more Spark type names.",
    example: "STRING, BIGINT",
  },
  like_pattern: {
    description: "SQL LIKE pattern the column values must match.",
    format: "Use % for any characters, _ for a single character.",
    example: "%@example.com",
  },
  like_pattern_list: {
    description: "One or more SQL LIKE patterns; value must match at least one.",
    format: "Each pattern uses % and _ wildcards.",
    example: "%@gmail.com, %@yahoo.com",
  },
  regex: {
    description: "Regular expression the column values must match.",
    format: "Python-style regex (anchors ^ $ optional).",
    example: "^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$",
  },
  regex_list: {
    description: "One or more regex patterns; value must match at least one.",
    format: "Python-style regex per entry.",
  },
  column_list: {
    description: "Columns in the exact order they must appear in the table.",
    format: "Ordered list; extra or missing columns cause failure.",
  },
  column_set: {
    description: "Set of columns that must exist (order does not matter).",
    format: "Unordered list of column names.",
  },
  column_A: {
    description: "First column in the pair comparison.",
    format: "Must exist in the table schema.",
  },
  column_B: {
    description: "Second column; each row is checked that Column A > Column B.",
    format: "Must exist in the table schema.",
  },
  threshold: {
    description: "Maximum allowed threshold for statistical checks.",
    format: "Positive number (e.g. z-score limit of 3).",
    example: "3",
  },
  sum_total: {
    description: "Expected sum across the selected columns for each row.",
    format: "Numeric total all selected columns should equal per row.",
  },
  mostly: {
    description: "Fraction of rows that must pass for the rule to succeed.",
    format: "Decimal 0–1 (e.g. 0.95 = 95% of rows).",
    example: "0.95",
  },
  row_condition: {
    description: "Optional filter applied before the rule runs on matching rows only.",
    format: "SQL-like on Databricks (e.g. status = 'active' and amount > 0).",
    example: "country = 'US' and created_at >= current_date() - 1",
  },
  column_index: {
    description: "Optional zero-based position if the column name alone is ambiguous.",
    format: "Non-negative integer.",
    example: "0",
  },
  strict_min: {
    description: "When enabled, values equal to Min fail the rule.",
    format: "boolean",
  },
  strict_max: {
    description: "When enabled, values equal to Max fail the rule.",
    format: "boolean",
  },
};

/** Short explanation shown when a rule type is selected. */
export const RULE_DESCRIPTIONS: Record<string, string> = {
  expect_column_values_to_not_be_null:
    "Fails when any row has a null or missing value in the selected column(s).",
  expect_column_values_to_be_null:
    "Fails when any row has a non-null value in the selected column(s).",
  expect_column_proportion_of_non_null_values_to_be_between:
    "Checks that the share of non-null values in a column falls within a min–max proportion range (0–1).",
  expect_column_to_exist:
    "Verifies the table schema contains the named column (optionally at a specific index).",
  expect_table_column_count_to_be_between:
    "Ensures the table has between min and max columns.",
  expect_table_column_count_to_equal:
    "Ensures the table has exactly the specified number of columns.",
  expect_table_columns_to_match_ordered_list:
    "Ensures columns appear in the exact order listed (names and sequence must match).",
  expect_table_columns_to_match_set:
    "Ensures the table contains exactly the listed columns (order ignored).",
  expect_column_values_to_be_unique:
    "Fails when duplicate values exist in the selected column(s).",
  expect_select_column_values_to_be_unique_within_record:
    "Fails when any row has duplicate values across the selected columns within that row. Requires at least two columns. For single-column duplicate detection across rows, use Column values unique instead.",
  expect_column_distinct_values_to_be_in_set:
    "Ensures every distinct value in the column is contained in the allowed set.",
  expect_column_distinct_values_to_contain_set:
    "Ensures all values in the required set appear at least once in the column.",
  expect_column_distinct_values_to_equal_set:
    "Ensures distinct values in the column exactly match the provided set.",
  expect_column_unique_value_count_to_be_between:
    "Checks that the number of unique values in a column is within the min–max range.",
  expect_column_values_to_be_between:
    "Fails when any value is outside the min–max numeric range.",
  expect_column_min_to_be_between:
    "Checks that the column minimum falls within the specified range.",
  expect_column_max_to_be_between:
    "Checks that the column maximum falls within the specified range.",
  expect_column_mean_to_be_between:
    "Checks that the column average falls within the specified range.",
  expect_column_median_to_be_between:
    "Checks that the column median falls within the specified range.",
  expect_column_stdev_to_be_between:
    "Checks that the column standard deviation falls within the specified range.",
  expect_column_sum_to_be_between:
    "Checks that the column sum falls within the specified range.",
  expect_column_pair_values_A_to_be_greater_than_B:
    "Fails when any row has Column A less than or equal to Column B.",
  expect_column_z_scores_to_be_less_than:
    "Flags outliers whose z-score exceeds the threshold.",
  expect_column_kl_divergence_to_be_less_than:
    "Compares value distribution against a reference partition; fails if KL divergence exceeds threshold.",
  expect_multicolumn_sum_to_equal:
    "Fails when the sum of selected columns in a row does not equal the target total.",
  expect_column_values_to_be_in_set:
    "Validates that each row value is one of the allowed entries in the value set.",
  expect_column_values_to_be_in_type_list:
    "Checks that the column's data type is one of the selected Spark types (not row values).",
  expect_column_values_to_be_of_type:
    "Ensures non-null values in the column match the expected Spark data type.",
  expect_column_value_lengths_to_be_between:
    "Fails when string length is outside the min–max character count.",
  expect_column_value_lengths_to_equal:
    "Fails when string length does not equal the exact length specified.",
  expect_column_values_to_match_like_pattern:
    "Fails when any value does not match the SQL LIKE pattern.",
  expect_column_values_to_match_like_pattern_list:
    "Fails when any value does not match at least one LIKE pattern in the list.",
  expect_column_values_to_match_regex:
    "Fails when any value does not match the regular expression.",
  expect_column_values_to_match_regex_list:
    "Fails when any value does not match at least one regex in the list.",
  expect_column_values_to_not_match_like_pattern:
    "Fails when any value matches the forbidden LIKE pattern.",
  expect_column_values_to_not_match_like_pattern_list:
    "Fails when any value matches any forbidden LIKE pattern.",
  expect_column_values_to_not_match_regex:
    "Fails when any value matches the forbidden regex.",
  expect_column_values_to_not_match_regex_list:
    "Fails when any value matches any forbidden regex.",
  expect_table_row_count_to_be_between:
    "Ensures total row count is within the min–max range.",
  expect_table_row_count_to_equal:
    "Ensures the table has exactly the specified number of rows.",
  QueryExpectations:
    "Runs custom SQL against the warehouse and evaluates the result with an assertion (count, empty, etc.).",
  expect_data_freshness:
    "Checks that timestamps are no older than max_age_minutes (incremental row-level or full_table latest).",
  expect_data_fresh_per_time_window:
    "Buckets records into fixed window_minutes intervals and ensures each window has at least min_records_per_window rows.",
  expect_no_time_series_gaps:
    "Detects missing time windows between earliest and latest timestamps (optionally grouped by asset/hardware_id).",
  expect_column_values_not_in_future:
    "Fails if timestamps exceed current time + tolerance_minutes (guards against clock drift).",
  expect_no_rolling_aggr_outliers:
    "Flags time-bucket aggregates exceeding rolling mean ± sigma * stddev.",
  expect_foreign_key_values_to_exist:
    "Verifies foreign key values exist in the reference dimension/table.",
  expect_aggr_to_match_reference_table:
    "Compares table aggregate (COUNT/SUM/AVG) against an upstream reference table within tolerance.",
  expect_dataset_to_match_reference:
    "Compares keyed rows and column values against an upstream reference dataset.",
  expect_scd2_no_overlaps:
    "Detects overlapping SCD Type 2 effective intervals or multiple active rows per natural key.",
  expect_array_elements_valid:
    "Validates waveform/array column lengths (min/max) and disallows NULL array elements.",
  expect_scalar_sentinel_absent:
    "Flags IoT unset/overflow sentinel readings (e.g., SCALAR_UNSET = 32767).",
  expect_column_values_to_be_valid_uuid:
    "Validates column values match standard UUID format.",
  expect_column_values_to_be_valid_ipv4:
    "Validates column values match dotted-quad IPv4 addresses.",
  expect_column_values_to_be_valid_json:
    "Validates strings parse cleanly as JSON objects or arrays.",
  expect_json_to_have_keys:
    "Verifies JSON payloads contain all required keys.",
  expect_table_schema_to_match:
    "Checks that all required columns exist in the table schema.",
};

export function getRuleDescription(ruleId: string, fallback?: string): string | undefined {
  return RULE_DESCRIPTIONS[ruleId] ?? fallback;
}

export function getFieldHint(field: RuleFieldDef): FieldHint | null {
  if (field.description || field.format || field.example) {
    return {
      description: field.description ?? "",
      format: field.format,
      example: field.example,
    };
  }

  const byName = NAME_HINTS[field.name];
  if (byName) return byName;

  const byType = TYPE_HINTS[field.type];
  if (byType) return byType;

  return null;
}
