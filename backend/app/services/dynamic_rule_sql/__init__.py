"""
Enterprise dynamic rule SQL: template parsing, expression resolution, safe literal rendering.

Phase 1 — used by preview API and dq_runner (later). See package engine module.
"""

from app.services.dynamic_rule_sql.engine import resolve_sql_template
from app.services.dynamic_rule_sql.execution_context import ExecutionContext, build_execution_context
from app.services.dynamic_rule_sql.expressions import list_supported_expressions_help
from app.services.dynamic_rule_sql.resolve_for_execution import resolve_rule_sql_for_execution
from app.services.dynamic_rule_sql.models import (
    ParameterSpec,
    ResolutionResult,
    TemplateParseResult,
)
from app.services.dynamic_rule_sql.parser import parse_template

__all__ = [
    "ExecutionContext",
    "ParameterSpec",
    "ResolutionResult",
    "TemplateParseResult",
    "build_execution_context",
    "list_supported_expressions_help",
    "parse_template",
    "resolve_rule_sql_for_execution",
    "resolve_sql_template",
]
