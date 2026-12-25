from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ParameterSchemaEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Literal["string", "integer", "float", "boolean", "date", "timestamp"] = "string"
    required: bool = True
    description: str | None = None


class DynamicRuleSqlPreviewRequest(BaseModel):
    """Preview-only: resolves and validates SQL templates; never executes warehouses."""

    model_config = ConfigDict(extra="ignore")

    sql_template: str = Field(..., description="SQL with {{parameter}} placeholders.")
    parameter_schema: dict[str, ParameterSchemaEntry] | None = Field(
        None, description="Optional per-parameter type/requirements."
    )
    default_parameters: dict[str, Any] | None = Field(
        None,
        description="Defaults merged before request parameters (same keys as parameter_schema).",
    )
    parameters: dict[str, Any] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", description="IANA TZ for calendar expressions.")
    as_of: datetime | None = Field(None, description="Anchor for current_date / current_timestamp.")
    dialect: Literal["generic", "snowflake", "databricks", "bigquery"] = "generic"
    column_types: dict[str, str] | None = Field(
        None,
        description="Table column name → warehouse data_type; used to infer parameter types when placeholders match column names.",
    )


class PreviewStructuredError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class DynamicRuleSqlPreviewMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dialect: str
    timezone: str
    expression_count: int = 0
    placeholder_count: int = 0
    incremental_detected: bool = False
    template_hash: str | None = None
    inferred_parameter_types: dict[str, str] = Field(default_factory=dict)


class DynamicRuleSqlPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    resolved_sql: str | None = None
    resolved_parameters: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[PreviewStructuredError] = Field(default_factory=list)
    metadata: DynamicRuleSqlPreviewMetadata
