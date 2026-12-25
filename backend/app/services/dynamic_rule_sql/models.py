from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal


@dataclass(frozen=True)
class TemplateSegment:
    kind: Literal["text", "placeholder"]
    value: str


@dataclass(frozen=True)
class TemplateParseResult:
    segments: tuple[TemplateSegment, ...]
    placeholder_names: tuple[str, ...]
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParameterSpec:
    """Lightweight schema for a single parameter (stored in rule meta later)."""

    type: Literal["string", "integer", "float", "boolean", "date", "timestamp"] = "string"
    required: bool = True


@dataclass
class ResolutionResult:
    sql: str | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resolved_parameters: dict[str, Any] = field(default_factory=dict)
    rendered_at: datetime | None = None
