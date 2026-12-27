from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DatasourceType(str, Enum):
    databricks = "databricks"
    snowflake = "snowflake"
    bigquery = "bigquery"
    aws_athena = "aws_athena"
    clickhouse = "clickhouse"
    postgresql = "postgresql"


class ExecutionEngine(str, Enum):
    spark = "spark"
    sql = "sql"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class PartitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str
    lookback_days: int = Field(..., ge=0)


class LifecycleStatus(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    DEPRECATED = "DEPRECATED"


# Allowed metric groups for scoring (completeness, uniqueness, etc.)
METRIC_GROUPS = (
    "completeness",
    "uniqueness",
    "numeric_distribution",
    "validity_pattern",
    "volume",
    "custom_sql",
)


class RuleConfig(BaseModel):
    """
    Domain representation of a DQ rule configuration.

    Note: validation around column/columns vs expectation type will be tightened later.
    For now we only prevent the ambiguous case where both are provided.
    Only rules with lifecycle_status=ACTIVE and enabled=True are included in scoring.
    """

    model_config = ConfigDict(extra="forbid")
    
    rule_id: str
    rule_name: str = Field(
        default="",
        description="Business-facing display name shown in UI (never use rule_id for display).",
    )
    rule_source: Literal["manual", "suggest", "ai", "config"] = Field(
        default="manual",
        description="How the rule was created: manual, suggest, ai, or config upload.",
    )
    created_by: str | None = None  # User ownership
    expectation: str
    category: str | None = None
    columns: list[str] | None = None
    column: str | None = None
    kwargs: dict[str, Any] = Field(default_factory=dict)
    severity: Severity
    weight: float = 1.0
    enabled: bool = True
    meta: dict[str, Any] = Field(default_factory=dict)
    lifecycle_status: Literal["DRAFT", "ACTIVE", "DISABLED", "DEPRECATED"] = "ACTIVE"
    version: int = 1
    updated_at: str | None = None
    updated_by: str | None = None
    metric_group: str = "custom_sql"
    last_run: str | None = None
    last_status: str | None = None
    last_unexpected_count: int | None = None
    last_total_count: int | None = None
    last_actual_value: Any | None = None

    @model_validator(mode="after")
    def _soft_validate_column_fields(self) -> RuleConfig:
        # Keep permissive for now; just avoid ambiguity.
        if self.column is not None and self.columns is not None:
            raise ValueError("Provide only one of 'column' or 'columns' (not both).")
        return self


class JobDependencyConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    job_id: str | None = None
    enabled: bool = False
    job_enabled: bool | None = None
    dependency_provider: str | None = None
    dependency_type: str | None = None
    dependency_identifier: str | None = None
    validation_window_hours: int | None = None

class TableConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_name: str  # schema.table
    datasource: DatasourceType
    execution_engine: ExecutionEngine
    partition: PartitionConfig | None = None
    connection_id: str | None = None
    dependency_config: JobDependencyConfig | None = Field(default_factory=JobDependencyConfig)
    freshness_sla: dict[str, Any] | None = None
    schema_baseline: dict[str, Any] | None = None
    rules: list[RuleConfig]

