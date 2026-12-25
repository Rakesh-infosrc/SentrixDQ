from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal, Optional


UiFieldType = Literal["string", "number", "boolean", "list", "sql_editor", "multiselect"]


@dataclass(frozen=True)
class RuleField:
    name: str
    # Frontend uses its own types; we map them to UiFieldType.
    ui_type: UiFieldType
    label: str | None = None
    placeholder: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class RuleDef:
    id: str
    category: str
    display_name: str
    required: tuple[RuleField, ...]
    optional: tuple[RuleField, ...] = ()


_ADVANCED_DEFAULTS: tuple[RuleField, ...] = (
    RuleField(
        name="mostly",
        ui_type="number",  # percent (0-1)
        label="Mostly",
        placeholder="e.g. 0.95",
        description="Pass threshold (0–1).",
    ),
    RuleField(
        name="row_condition",
        ui_type="string",
        label="Row condition (filter)",
        placeholder="e.g. status = 'active' and amount > 0",
        description="Optional filter applied before validation. On Databricks/SQL engines use SQL-like syntax.",
    ),
    RuleField(
        name="meta",
        ui_type="list",
        label="Meta",
        description="Key/value metadata for lineage and ownership.",
    ),
)

# Optional fields for Custom SQL / Query-Based rules only (row condition, condition parser, result format not used).
_OPTIONAL_FOR_CUSTOM_QUERY: tuple[RuleField, ...] = (
    RuleField(
        name="mostly",
        ui_type="number",
        label="Mostly",
        placeholder="e.g. 0.95",
        description="Pass threshold (0–1).",
    ),
    RuleField(
        name="meta",
        ui_type="list",
        label="Meta",
        description="Key/value metadata for lineage and ownership.",
    ),
)


# This is a direct backend mirror of the frontend UI whitelist in `src/features/rules/geRuleRegistry.ts`.
_SUPPORTED_RULES: tuple[RuleDef, ...] = (
    # -------------------------
    # Completeness & Structure
    # -------------------------
    RuleDef(
        id="expect_column_values_to_not_be_null",
        category="Completeness & Structure",
        display_name="Column values not null",
        required=(RuleField("columns", "multiselect", label="Column(s)"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_be_null",
        category="Completeness & Structure",
        display_name="Column values null",
        required=(RuleField("columns", "multiselect", label="Column(s)"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_proportion_of_non_null_values_to_be_between",
        category="Completeness & Structure",
        display_name="Non-null proportion between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min Proportion", placeholder="e.g. 0.90"),
            RuleField("max_value", "number", label="Max Proportion", placeholder="e.g. 1.00"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_to_exist",
        category="Completeness & Structure",
        display_name="Column exists",
        required=(RuleField("column", "string", label="Column", placeholder="e.g. order_id"),),
        optional=(
            RuleField(
                "column_index",
                "number",
                label="Column Index",
                placeholder="Optional position",
            ),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_table_column_count_to_be_between",
        category="Completeness & Structure",
        display_name="Table column count between",
        required=(
            RuleField("min_value", "number", label="Min Columns"),
            RuleField("max_value", "number", label="Max Columns"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_table_column_count_to_equal",
        category="Completeness & Structure",
        display_name="Table column count equals",
        required=(RuleField("value", "number", label="Column Count"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_table_columns_to_match_ordered_list",
        category="Completeness & Structure",
        display_name="Columns match ordered list",
        required=(RuleField("column_list", "list", label="Column List"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_table_columns_to_match_set",
        category="Completeness & Structure",
        display_name="Columns match set",
        required=(RuleField("column_set", "list", label="Column Set"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Uniqueness & Distinctness
    # -------------------------
    RuleDef(
        id="expect_column_values_to_be_unique",
        category="Uniqueness & Distinctness",
        display_name="Column values unique",
        required=(RuleField("columns", "multiselect", label="Column(s)"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_select_column_values_to_be_unique_within_record",
        category="Uniqueness & Distinctness",
        display_name="Selected columns unique within record",
        required=(RuleField("columns", "multiselect", label="Columns"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_distinct_values_to_be_in_set",
        category="Uniqueness & Distinctness",
        display_name="Distinct values in set",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("value_set", "list", label="Allowed Values"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_distinct_values_to_contain_set",
        category="Uniqueness & Distinctness",
        display_name="Distinct values contain set",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("value_set", "list", label="Required Values"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_distinct_values_to_equal_set",
        category="Uniqueness & Distinctness",
        display_name="Distinct values equal set",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("value_set", "list", label="Exact Values"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_unique_value_count_to_be_between",
        category="Uniqueness & Distinctness",
        display_name="Unique value count between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min Count"),
            RuleField("max_value", "number", label="Max Count"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Numeric & Distribution
    # -------------------------
    RuleDef(
        id="expect_column_values_to_be_between",
        category="Numeric & Distribution",
        display_name="Column values between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min Value"),
            RuleField("max_value", "number", label="Max Value"),
        ),
        optional=(
            RuleField("strict_min", "boolean", label="Strict Min"),
            RuleField("strict_max", "boolean", label="Strict Max"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_column_min_to_be_between",
        category="Numeric & Distribution",
        display_name="Column min between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_max_to_be_between",
        category="Numeric & Distribution",
        display_name="Column max between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_mean_to_be_between",
        category="Numeric & Distribution",
        display_name="Column mean between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_median_to_be_between",
        category="Numeric & Distribution",
        display_name="Column median between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_stdev_to_be_between",
        category="Numeric & Distribution",
        display_name="Column stdev between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_sum_to_be_between",
        category="Numeric & Distribution",
        display_name="Column sum between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min"),
            RuleField("max_value", "number", label="Max"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_pair_values_A_to_be_greater_than_B",
        category="Numeric & Distribution",
        display_name="Column A > Column B",
        required=(
            RuleField("column_A", "string", label="Column A"),
            RuleField("column_B", "string", label="Column B"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_z_scores_to_be_less_than",
        category="Numeric & Distribution",
        display_name="Z-scores < threshold",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("threshold", "number", label="Threshold", placeholder="e.g. 3"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_kl_divergence_to_be_less_than",
        category="Numeric & Distribution",
        display_name="KL divergence < threshold",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("threshold", "number", label="Threshold"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_multicolumn_sum_to_equal",
        category="Numeric & Distribution",
        display_name="Multi-column sum equals",
        required=(
            RuleField("columns", "multiselect", label="Columns"),
            RuleField("sum_total", "number", label="Sum Total"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Validity / Type / Pattern
    # -------------------------
    RuleDef(
        id="expect_column_values_to_be_in_set",
        category="Validity / Type / Pattern",
        display_name="Values in set",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("value_set", "list", label="Allowed Values"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_be_in_type_list",
        category="Validity / Type / Pattern",
        display_name="Values in type list",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("type_list", "list", label="Type List", placeholder="e.g. INTEGER, FLOAT"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_be_of_type",
        category="Validity / Type / Pattern",
        display_name="Values of type",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("type_", "string", label="Type", placeholder="e.g. INTEGER"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_value_lengths_to_be_between",
        category="Validity / Type / Pattern",
        display_name="Value lengths between",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("min_value", "number", label="Min Length"),
            RuleField("max_value", "number", label="Max Length"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_value_lengths_to_equal",
        category="Validity / Type / Pattern",
        display_name="Value lengths equal",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("value", "number", label="Length"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_match_like_pattern",
        category="Validity / Type / Pattern",
        display_name="Values match LIKE pattern",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("like_pattern", "string", label="LIKE Pattern", placeholder="e.g. %@example.com"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_match_like_pattern_list",
        category="Validity / Type / Pattern",
        display_name="Values match LIKE pattern list",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("like_pattern_list", "list", label="LIKE Patterns"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_match_regex",
        category="Validity / Type / Pattern",
        display_name="Values match regex",
        required=(
            RuleField("columns", "multiselect", label="Column(s)"),
            RuleField("regex", "string", label="Regex", placeholder="e.g. ^[A-Za-z0-9._%+-]+@...$"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_match_regex_list",
        category="Validity / Type / Pattern",
        display_name="Values match regex list",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("regex_list", "list", label="Regex List"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_not_match_like_pattern",
        category="Validity / Type / Pattern",
        display_name="Values do NOT match LIKE pattern",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("like_pattern", "string", label="LIKE Pattern"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_not_match_like_pattern_list",
        category="Validity / Type / Pattern",
        display_name="Values do NOT match LIKE patterns",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("like_pattern_list", "list", label="LIKE Patterns"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_not_match_regex",
        category="Validity / Type / Pattern",
        display_name="Values do NOT match regex",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("regex", "string", label="Regex"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_not_match_regex_list",
        category="Validity / Type / Pattern",
        display_name="Values do NOT match regex list",
        required=(
            RuleField("column", "string", label="Column"),
            RuleField("regex_list", "list", label="Regex List"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Table / Volume
    # -------------------------
    RuleDef(
        id="expect_table_row_count_to_be_between",
        category="Table / Volume",
        display_name="Row count between",
        required=(
            RuleField("min_value", "number", label="Min Rows"),
            RuleField("max_value", "number", label="Max Rows"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_table_row_count_to_equal",
        category="Table / Volume",
        display_name="Row count equals",
        required=(RuleField("value", "number", label="Row Count"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Custom SQL / Query-Based
    # -------------------------
    RuleDef(
        id="QueryExpectations",
        category="Custom SQL / Query-Based",
        display_name="Query Expectations",
        required=(
            RuleField("datasource", "string", label="Datasource"),
            RuleField("sql", "sql_editor", label="SQL", placeholder="Write a query-based expectation"),
        ),
        optional=_OPTIONAL_FOR_CUSTOM_QUERY,
    ),
    # -------------------------
    # Time-Series & Freshness (DQX)
    # -------------------------
    RuleDef(
        id="expect_data_freshness",
        category="Time-Series & Freshness",
        display_name="Data freshness (max age minutes)",
        required=(
            RuleField("column", "string", label="Timestamp Column", placeholder="e.g. collection_time"),
            RuleField("max_age_minutes", "number", label="Max Age (Minutes)", placeholder="e.g. 60"),
        ),
        optional=(
            RuleField("mode", "string", label="Mode (incremental|full_table)", placeholder="incremental"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_data_fresh_per_time_window",
        category="Time-Series & Freshness",
        display_name="Fresh records per time window",
        required=(
            RuleField("column", "string", label="Timestamp Column", placeholder="e.g. collection_time"),
            RuleField("window_minutes", "number", label="Window (Minutes)", placeholder="e.g. 60"),
            RuleField("min_records_per_window", "number", label="Min Records / Window", placeholder="e.g. 1"),
        ),
        optional=(
            RuleField("lookback_windows", "number", label="Lookback Windows", placeholder="e.g. 24"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_no_time_series_gaps",
        category="Time-Series & Freshness",
        display_name="No time-series gaps",
        required=(
            RuleField("column", "string", label="Timestamp Column", placeholder="e.g. collection_time"),
            RuleField("window_minutes", "number", label="Window (Minutes)", placeholder="e.g. 60"),
        ),
        optional=(
            RuleField("group_by", "multiselect", label="Group By Columns", description="e.g. hardware_id"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_column_values_not_in_future",
        category="Time-Series & Freshness",
        display_name="Timestamps not in future",
        required=(
            RuleField("column", "string", label="Timestamp Column", placeholder="e.g. collection_time"),
        ),
        optional=(
            RuleField("tolerance_minutes", "number", label="Tolerance (Minutes)", placeholder="e.g. 60"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_no_rolling_aggr_outliers",
        category="Time-Series & Freshness",
        display_name="No rolling aggregate outliers (Z-score)",
        required=(
            RuleField("column", "string", label="Metric Column", placeholder="e.g. temperature"),
            RuleField("time_column", "string", label="Time Column", placeholder="e.g. collection_time"),
        ),
        optional=(
            RuleField("aggr_type", "string", label="Aggregation (avg|sum|min|max|count)", placeholder="avg"),
            RuleField("sigma", "number", label="Sigma Threshold", placeholder="e.g. 3.0"),
            RuleField("lookback_num_intervals", "number", label="Lookback Intervals", placeholder="e.g. 14"),
            RuleField("window_minutes", "number", label="Bucket (Minutes)", placeholder="e.g. 1440"),
            RuleField("group_by", "multiselect", label="Group By Columns"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    # -------------------------
    # Cross-Table & Referential (DQX)
    # -------------------------
    RuleDef(
        id="expect_foreign_key_values_to_exist",
        category="Cross-Table & Referential",
        display_name="Foreign key exists in reference table",
        required=(
            RuleField("column", "string", label="Foreign Key Column", placeholder="e.g. hardware_id"),
            RuleField("ref_table", "string", label="Reference Table (FQN)", placeholder="e.g. catalog.schema.hardware_dimension"),
            RuleField("ref_column", "string", label="Reference Column", placeholder="e.g. hardware_id"),
        ),
        optional=(
            RuleField("null_safe", "boolean", label="Null Safe Match"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_aggr_to_match_reference_table",
        category="Cross-Table & Referential",
        display_name="Aggregate matches reference table",
        required=(
            RuleField("ref_table", "string", label="Reference Table (FQN)", placeholder="e.g. catalog.schema.upstream_table"),
            RuleField("aggr_type", "string", label="Aggregation (count|sum|avg|min|max)", placeholder="count"),
        ),
        optional=(
            RuleField("column", "string", label="Source Column (* for count)"),
            RuleField("ref_column", "string", label="Reference Column"),
            RuleField("rel_tolerance", "number", label="Relative Tolerance (0-1)", placeholder="e.g. 0.01"),
            RuleField("abs_tolerance", "number", label="Absolute Tolerance", placeholder="e.g. 0"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_dataset_to_match_reference",
        category="Cross-Table & Referential",
        display_name="Dataset rows match reference table",
        required=(
            RuleField("key_columns", "multiselect", label="Key Columns", placeholder="e.g. id"),
            RuleField("ref_table", "string", label="Reference Table (FQN)", placeholder="e.g. catalog.schema.ref_table"),
        ),
        optional=(
            RuleField("compare_columns", "multiselect", label="Value Columns to Compare"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    # -------------------------
    # SCD Type 2 & IoT Signal (DQX)
    # -------------------------
    RuleDef(
        id="expect_scd2_no_overlaps",
        category="SCD Type 2 & IoT Signal",
        display_name="SCD Type 2 no overlapping intervals",
        required=(
            RuleField("key_columns", "multiselect", label="Natural Key Columns", placeholder="e.g. hardware_id"),
            RuleField("start_column", "string", label="Start Time Column", placeholder="scd_start_time"),
            RuleField("end_column", "string", label="End Time Column", placeholder="scd_end_time"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_array_elements_valid",
        category="SCD Type 2 & IoT Signal",
        display_name="Array / waveform elements valid",
        required=(
            RuleField("column", "string", label="Array / Waveform Column", placeholder="e.g. waveform_data"),
            RuleField("min_length", "number", label="Min Array Length", placeholder="e.g. 4"),
            RuleField("max_length", "number", label="Max Array Length", placeholder="e.g. 262144"),
        ),
        optional=(
            RuleField("disallow_null_elements", "boolean", label="Disallow Null Elements"),
            *_ADVANCED_DEFAULTS,
        ),
    ),
    RuleDef(
        id="expect_scalar_sentinel_absent",
        category="SCD Type 2 & IoT Signal",
        display_name="No IoT sentinel / unset value (e.g. 32767)",
        required=(
            RuleField("column", "string", label="Scalar Column", placeholder="e.g. scalar_value"),
            RuleField("sentinel_value", "number", label="Sentinel Value", placeholder="32767"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    # -------------------------
    # Validity / Format & Schema Extensions (DQX)
    # -------------------------
    RuleDef(
        id="expect_column_values_to_be_valid_uuid",
        category="Validity / Type / Pattern",
        display_name="Values are valid UUID",
        required=(RuleField("column", "string", label="Column"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_be_valid_ipv4",
        category="Validity / Type / Pattern",
        display_name="Values are valid IPv4",
        required=(RuleField("column", "string", label="Column"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_column_values_to_be_valid_json",
        category="Validity / Type / Pattern",
        display_name="Values are valid JSON",
        required=(RuleField("column", "string", label="Column"),),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_json_to_have_keys",
        category="Validity / Type / Pattern",
        display_name="JSON contains required keys",
        required=(
            RuleField("column", "string", label="JSON Column"),
            RuleField("required_keys", "list", label="Required Keys"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
    RuleDef(
        id="expect_table_schema_to_match",
        category="Completeness & Structure",
        display_name="Table contains required schema columns",
        required=(
            RuleField("expected_columns", "multiselect", label="Required Columns"),
        ),
        optional=_ADVANCED_DEFAULTS,
    ),
)

_CATEGORY_ORDER: tuple[str, ...] = (
    "Completeness & Structure",
    "Uniqueness & Distinctness",
    "Numeric & Distribution",
    "Validity / Type / Pattern",
    "Table / Volume",
    "Time-Series & Freshness",
    "Cross-Table & Referential",
    "SCD Type 2 & IoT Signal",
    "Custom SQL / Query-Based",
)

_RULES_BY_ID: dict[str, RuleDef] = {r.id: r for r in _SUPPORTED_RULES}


def list_supported_expectations() -> list[dict[str, Any]]:
    """
    Return the exact UI whitelist of supported expectations, grouped by category.

    Shape:
    [
      {"category": "...", "expectations": [{"id": "...", "display_name": "..."}, ...]},
      ...
    ]
    """

    by_cat: dict[str, list[RuleDef]] = {c: [] for c in _CATEGORY_ORDER}
    for r in _SUPPORTED_RULES:
        by_cat.setdefault(r.category, []).append(r)

    out: list[dict[str, Any]] = []
    for cat in _CATEGORY_ORDER:
        rules = by_cat.get(cat, [])
        out.append(
            {
                "category": cat,
                "expectations": [{"id": r.id, "display_name": r.display_name} for r in rules],
            }
        )
    return out


def _safe_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [str(value)]


def _introspect_gx(expectation_name: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """
    Try to introspect Great Expectations' expectation implementation.

    Returns:
      (data, error)
    """

    try:
        from great_expectations.expectations.registry import get_expectation_impl  # type: ignore
    except Exception as e:  # pragma: no cover
        return None, {
            "code": "GX_NOT_AVAILABLE",
            "message": "Great Expectations is not installed/available in this environment.",
            "details": repr(e),
        }

    try:
        impl = get_expectation_impl(expectation_name)
    except Exception as e:
        return None, {
            "code": "GX_EXPECTATION_NOT_FOUND",
            "message": f"Great Expectations could not find expectation '{expectation_name}'.",
            "details": repr(e),
        }

    # `impl` may be a class; handle either.
    domain_keys = getattr(impl, "domain_keys", None)
    success_keys = getattr(impl, "success_keys", None)
    runtime_keys = getattr(impl, "runtime_keys", None)
    defaults = getattr(impl, "default_kwarg_values", None)

    data: dict[str, Any] = {
        "domain_keys": _safe_list(domain_keys),
        "success_keys": _safe_list(success_keys),
        "runtime_keys": _safe_list(runtime_keys),
        "defaults": defaults if isinstance(defaults, dict) else (defaults or {}),
        "impl": getattr(impl, "__name__", str(impl)),
    }
    return data, None


def _ui_schema_from_rule(rule: RuleDef) -> dict[str, str]:
    # ui_schema is a mapping: field -> input_type
    schema: dict[str, str] = {}
    for f in (*rule.required, *rule.optional):
        schema[f.name] = f.ui_type
    return schema


def _defaults_from_ui(rule: RuleDef) -> dict[str, Any]:
    """
    Lightweight defaults mirroring frontend normalizeDefaults behavior.
    This is used as a fallback when GX introspection doesn't provide defaults.
    """

    defaults: dict[str, Any] = {}
    for f in (*rule.required, *rule.optional):
        if f.ui_type in ("list", "multiselect"):
            defaults[f.name] = []
        elif f.ui_type == "boolean":
            defaults[f.name] = False
    return defaults


def get_expectation_schema(expectation_name: str) -> dict[str, Any]:
    """
    Given an expectation name, return:
      - domain_keys
      - success_keys (mandatory business parameters)
      - runtime_keys (optional)
      - defaults (default_kwarg_values)
      - ui_schema (input types for fields)

    Does not crash if Great Expectations cannot resolve the expectation.
    """

    rule = _RULES_BY_ID.get(expectation_name)
    if not rule:
        return {
            "ok": False,
            "expectation_name": expectation_name,
            "error": {
                "code": "EXPECTATION_NOT_SUPPORTED",
                "message": f"Expectation '{expectation_name}' is not in the supported UI whitelist.",
                "hint": "Use list_supported_expectations() to see supported ids.",
            },
            "domain_keys": [],
            "success_keys": [],
            "runtime_keys": [],
            "defaults": {},
            "ui_schema": {},
        }

    gx_data, gx_error = _introspect_gx(expectation_name)

    from app.services.execution.extended_sql_checks import EXTENDED_NATIVE_SQL_EXPECTATIONS

    # Handcrafted domain/success/runtime for custom expectations (GX may not know them).
    handcrafted = expectation_name in {
        "UnexpectedRowsExpectation",
        "QueryExpectations",
        "expect_multi_source_query_results_to_match_comparison",
        *EXTENDED_NATIVE_SQL_EXPECTATIONS,
    }

    if handcrafted:
        # Keep these conservative and UI-driven until real implementations land.
        domain_keys = ["table_name"]
        success_keys = [f.name for f in rule.required]
        runtime_keys = [f.name for f in rule.optional]
        defaults = _defaults_from_ui(rule)
    else:
        domain_keys = (gx_data or {}).get("domain_keys", [])
        success_keys = (gx_data or {}).get("success_keys", [])
        runtime_keys = (gx_data or {}).get("runtime_keys", [])
        defaults = (gx_data or {}).get("defaults", {}) or _defaults_from_ui(rule)

    out: dict[str, Any] = {
        "ok": True,
        "expectation_name": expectation_name,
        "category": rule.category,
        "display_name": rule.display_name,
        "domain_keys": domain_keys,
        "success_keys": success_keys,
        "runtime_keys": runtime_keys,
        "defaults": defaults,
        "ui_schema": _ui_schema_from_rule(rule),
    }

    # Helpful for debugging / UI tooling; safe to ignore.
    out["required_fields"] = [f.__dict__ for f in rule.required]
    out["optional_fields"] = [f.__dict__ for f in rule.optional]
    if gx_error:
        out["gx_error"] = gx_error
    if gx_data and not handcrafted:
        out["gx_impl"] = gx_data.get("impl")
    return out


def _self_test() -> int:
    """
    Unit-like self-test for quick debugging without pytest.
    Returns process exit code (0 ok, 1 fail).
    """

    supported = list_supported_expectations()
    total = sum(len(c["expectations"]) for c in supported)
    print(f"[rule_registry] categories={len(supported)} supported_expectations={total}")

    samples = [
        "expect_column_values_to_not_be_null",
        "UnexpectedRowsExpectation",
        "does_not_exist",
    ]
    ok = True
    for name in samples:
        s = get_expectation_schema(name)
        print(f"\n[name={name}] ok={s.get('ok')}")
        if s.get("ok"):
            print("  keys:", "domain_keys/success_keys/runtime_keys/defaults/ui_schema")
            print("  domain_keys:", s.get("domain_keys"))
            print("  success_keys:", s.get("success_keys"))
            print("  runtime_keys:", s.get("runtime_keys"))
            print("  defaults keys:", sorted(list((s.get('defaults') or {}).keys()))[:12])
            print("  ui_schema keys:", sorted(list((s.get("ui_schema") or {}).keys()))[:12])
            if "gx_error" in s:
                print("  gx_error:", s["gx_error"]["code"])
        else:
            print("  error:", s.get("error"))
            ok = False if name != "does_not_exist" else ok

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(_self_test())

