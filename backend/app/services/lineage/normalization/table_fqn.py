"""Canonical table FQN helpers (BigQuery: project.dataset.table)."""

from __future__ import annotations

import re

_BQ_FQN_RE = re.compile(
    r"^`?(?P<project>[a-zA-Z0-9_-]+)`?\.`?(?P<dataset>[a-zA-Z0-9_]+)`?\.`?(?P<table>[a-zA-Z0-9_]+)`?$"
)


def normalize_bq_table_fqn(project: str, dataset: str, table: str) -> str:
    return f"{project.strip()}.{dataset.strip()}.{table.strip()}"


def parse_bq_table_fqn(fqn: str) -> tuple[str, str, str] | None:
    raw = (fqn or "").strip()
    if raw.lower().startswith("bigquery:"):
        raw = raw.split(":", 1)[1]
    m = _BQ_FQN_RE.match(raw)
    if not m:
        return None
    return m.group("project"), m.group("dataset"), m.group("table")


def normalize_bq_fqn_string(fqn: str) -> str:
    """Normalize arbitrary BQ reference to project.dataset.table."""
    parsed = parse_bq_table_fqn(fqn)
    if parsed:
        return normalize_bq_table_fqn(*parsed)
    return fqn.strip().strip("`")
