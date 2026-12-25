"""
Parse `{{parameter_name}}` templates into text + placeholder segments.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from app.services.dynamic_rule_sql.models import TemplateParseResult, TemplateSegment

# Mustache-style: {{ param_name }} — allow inner spaces; names are strict identifiers
PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
# Disallow broken braces (unclosed / nested) in v1: any lone { or } outside placeholders
_STRAY_BRACE = re.compile(r"(?<!\{)\{(?!\{)|(?<!\})\}(?!\})")


def parse_template(template: str) -> TemplateParseResult:
    errors: list[str] = []
    if not (template or "").strip():
        return TemplateParseResult(segments=(), placeholder_names=(), errors=("Template is empty.",))

    s = template
    warnings: list[str] = []
    if "\r" in s:
        errors.append("Template contains carriage returns; normalize to \\n.")

    if _STRAY_BRACE.search(s):
        errors.append(
            "Template contains stray `{` or `}` outside `{{placeholder}}`; fix delimiters "
            "(v1 does not support placeholders inside string literals)."
        )

    segments: list[TemplateSegment] = []
    names: list[str] = []
    pos = 0
    for m in PLACEHOLDER_PATTERN.finditer(s):
        if m.start() > pos:
            segments.append(TemplateSegment("text", s[pos : m.start()]))
        name = m.group(1)
        segments.append(TemplateSegment("placeholder", name))
        names.append(name)
        pos = m.end()
    if pos < len(s):
        segments.append(TemplateSegment("text", s[pos:]))

    if not names:
        warnings.append("No `{{parameter}}` placeholders found; SQL is static.")

    counts = Counter(names)
    dupes = sorted([n for n, k in counts.items() if k > 1])
    if dupes:
        warnings.append(f"Duplicate placeholder names (allowed): {dupes!r}.")

    return TemplateParseResult(
        segments=tuple(segments),
        placeholder_names=tuple(names),
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def template_references_parameter(parse: TemplateParseResult, name: str) -> bool:
    return name in parse.placeholder_names


def parse_result_to_public_dict(pr: TemplateParseResult) -> dict[str, Any]:
    return {
        "placeholders": list(pr.placeholder_names),
        "errors": list(pr.errors),
        "warnings": list(pr.warnings),
        "segment_preview": [{"kind": seg.kind, "value": seg.value} for seg in pr.segments],
    }