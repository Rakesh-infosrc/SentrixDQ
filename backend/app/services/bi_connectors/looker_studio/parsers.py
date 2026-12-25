"""Parse metadata-light Looker Studio asset fields into warehouse hints."""

from __future__ import annotations

import re
from typing import Any

_BQ_FQN_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9_-]+)\.([a-z][a-z0-9_]+)\.([a-z][a-z0-9_]+)\b"
)
_BQ_DATASET_TABLE_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9_]+)\.([a-z][a-z0-9_]+)\b"
)
_METRIC_WORDS = frozenset(
    {
        "revenue",
        "sales",
        "profit",
        "margin",
        "count",
        "volume",
        "orders",
        "customers",
        "users",
        "amount",
        "total",
        "avg",
        "average",
        "rate",
        "kpi",
        "metric",
        "conversion",
        "retention",
        "churn",
    }
)


def normalize_member(value: str | None) -> str:
    if not value:
        return ""
    v = str(value).strip().lower()
    for prefix in ("user:", "group:", "domain:", "serviceaccount:"):
        if v.startswith(prefix):
            return v[len(prefix) :]
    return v


def infer_connector_type(title: str, description: str | None = None) -> str:
    blob = f"{title} {description or ''}".lower()
    if "bigquery" in blob or re.search(r"\bbq\b", blob):
        return "BIGQUERY"
    if "google analytics" in blob or " ga " in f" {blob} ":
        return "GOOGLE_ANALYTICS"
    if "sheets" in blob or "spreadsheet" in blob:
        return "GOOGLE_SHEETS"
    if "postgres" in blob or "postgresql" in blob:
        return "POSTGRESQL"
    if "mysql" in blob:
        return "MYSQL"
    if "sql server" in blob or "mssql" in blob:
        return "SQL_SERVER"
    return "UNKNOWN"


def extract_bq_tables_from_text(*chunks: str | None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        if not chunk:
            continue
        for m in _BQ_FQN_RE.finditer(chunk):
            fqn = f"{m.group(1).lower()}.{m.group(2).lower()}.{m.group(3).lower()}"
            if fqn not in seen:
                seen.add(fqn)
                found.append(fqn)
        for m in _BQ_DATASET_TABLE_RE.finditer(chunk):
            pair = f"{m.group(1).lower()}.{m.group(2).lower()}"
            if pair.count(".") == 1 and pair not in seen:
                seen.add(pair)
                found.append(pair)
    return found


def normalize_bq_table_refs(
    refs: list[str],
    *,
    project_id: str,
) -> list[str]:
    """Expand dataset.table or bare table_id to project.dataset.table when possible."""
    pid = (project_id or "").strip().lower()
    out: list[str] = []
    seen: set[str] = set()
    for ref in refs:
        r = (ref or "").strip().lower()
        if not r:
            continue
        parts = [p for p in r.split(".") if p]
        if len(parts) == 3:
            fqn = ".".join(parts)
        elif len(parts) == 2 and pid:
            fqn = f"{pid}.{parts[0]}.{parts[1]}"
        elif len(parts) == 1:
            fqn = parts[0]
        else:
            continue
        if fqn not in seen:
            seen.add(fqn)
            out.append(fqn)
    return out


def parse_datasource_title_bq_refs(title: str, project_id: str | None = None) -> list[str]:
    """
    Parse common Looker Studio datasource naming patterns.

    Examples:
      observability-data-poc.retail_gold.customer_metrics  -> full FQN
      retail_gold.customer_metrics -> dataset.table (+ project)
      customer_metrics -> table id only (resolved via warehouse catalog)
    """
    raw = (title or "").strip()
    if not raw:
        return []

    from_text = extract_bq_tables_from_text(raw)
    if from_text:
        full = [t for t in from_text if t.count(".") == 2]
        partial = [t for t in from_text if t.count(".") == 1]
        if full:
            return full
        if partial and project_id:
            return normalize_bq_table_refs(partial, project_id=project_id)

    compact = raw.replace(" ", "")
    if _BQ_FQN_RE.fullmatch(compact):
        return [compact.lower()]

    if project_id and re.fullmatch(r"[\w-]+\.[\w-]+", compact, re.I):
        return normalize_bq_table_refs([compact], project_id=project_id)

    if re.fullmatch(r"[\w-]+", compact, re.I) and compact.lower() not in _METRIC_WORDS:
        return [compact.lower()]
    return []


def extract_custom_query_hint(description: str | None) -> str | None:
    if not description:
        return None
    text = description.strip()
    if not text:
        return None
    if re.search(r"(?i)\b(select|with)\b", text):
        return text[:2000]
    return None


def infer_field_names_from_text(title: str, description: str | None = None) -> list[str]:
    """Infer logical field / metric labels from datasource naming."""
    blob = f"{title} {description or ''}"
    tokens = re.split(r"[\s\-_|,/]+", blob)
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        t = tok.strip()
        if len(t) < 2:
            continue
        low = t.lower()
        if low in ("kpi", "metric", "chart", "report", "dashboard", "studio", "bigquery", "bq"):
            continue
        if low in _METRIC_WORDS or (t[0].isupper() and len(t) > 2):
            key = t.title() if low in _METRIC_WORDS else t
            if key.lower() not in seen:
                seen.add(key.lower())
                out.append(key)
    return out[:12]


def parse_asset_id(asset_name: str) -> str:
    return asset_name.split("/")[-1] if asset_name else ""


def report_url_for_id(report_id: str) -> str:
    rid = (report_id or "").strip()
    if rid.startswith("studio:"):
        rid = rid.split(":", 1)[1]
    return f"https://lookerstudio.google.com/reporting/{rid}"


def asset_to_report(asset: dict[str, Any]) -> dict[str, Any]:
    report_id = parse_asset_id(str(asset.get("name") or ""))
    title = str(asset.get("title") or asset.get("displayName") or report_id or "Untitled report")
    return {
        "report_id": report_id,
        "report_name": title,
        "report_url": report_url_for_id(report_id),
        "owner": asset.get("owner"),
        "creator": asset.get("creator"),
        "create_time": asset.get("createTime"),
        "update_time": asset.get("updateTime"),
        "description": asset.get("description"),
    }


def asset_to_datasource(asset: dict[str, Any]) -> dict[str, Any]:
    ds_id = parse_asset_id(str(asset.get("name") or ""))
    title = str(asset.get("title") or asset.get("displayName") or ds_id or "Untitled data source")
    description = asset.get("description")
    connector = infer_connector_type(title, description)
    bq_tables = extract_bq_tables_from_text(title, description, str(asset.get("name") or ""))
    bq_tables.extend(parse_datasource_title_bq_refs(title))
    # dedupe preserve order
    seen_tbl: set[str] = set()
    deduped: list[str] = []
    for t in bq_tables:
        tl = t.lower()
        if tl not in seen_tbl:
            seen_tbl.add(tl)
            deduped.append(tl)
    bq_tables = deduped
    bq_project = bq_dataset = bq_table = None
    if bq_tables and bq_tables[0].count(".") == 2:
        parts = bq_tables[0].split(".")
        bq_project, bq_dataset, bq_table = parts[0], parts[1], parts[2]
    fields = infer_field_names_from_text(title, description)
    return {
        "datasource_id": ds_id,
        "datasource_name": title,
        "connector_type": connector,
        "owner": asset.get("owner"),
        "creator": asset.get("creator"),
        "create_time": asset.get("createTime"),
        "update_time": asset.get("updateTime"),
        "description": description,
        "bq_project": bq_project,
        "bq_dataset": bq_dataset,
        "bq_table": bq_table,
        "bq_tables": bq_tables,
        "custom_query_hint": extract_custom_query_hint(
            description if isinstance(description, str) else None
        ),
        "field_names": fields,
    }
