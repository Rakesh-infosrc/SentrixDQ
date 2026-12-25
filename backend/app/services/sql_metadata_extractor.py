"""SQL metadata extraction for KPI widgets (regex-based; no GCP dependencies)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


class SQLMetadataExtractor:
    """Lightweight SQL lineage extraction for Databricks deployments."""

    def __init__(self, project_id: str | None = None, location: str | None = None, model_id: str | None = None):
        self._cache: dict[str, dict[str, Any]] = {}

    def extract(self, raw_sql: str) -> dict[str, Any]:
        if raw_sql in self._cache:
            return self._cache[raw_sql]

        sql_clean = re.sub(r"--.*", "", raw_sql)
        sql_clean = re.sub(r"/\*.*?\*/", "", sql_clean, flags=re.DOTALL)
        sql_clean = re.sub(r"'.*?'", " ", sql_clean)
        tables = list(dict.fromkeys(re.findall(r"(?i)(?:FROM|JOIN)\s+([a-zA-Z0-9_\.`\-]+)", sql_clean)))
        tables = [t.strip("`") for t in tables if t.strip()]

        columns_by_table: dict[str, list[str]] = {t: [] for t in tables}
        result = {
            "source_tables": tables,
            "columns_by_table": columns_by_table,
            "aggregate_functions": [],
            "logical_filters": [],
            "extraction_mode": "regex",
            "sql_hash": hashlib.sha256(raw_sql.encode("utf-8")).hexdigest(),
        }
        self._cache[raw_sql] = result
        return result

    def extract_json(self, raw_sql: str) -> str:
        return json.dumps(self.extract(raw_sql))
