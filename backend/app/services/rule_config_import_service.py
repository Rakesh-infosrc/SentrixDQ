"""
Enterprise rule config import: parse, validate, preview, and commit YAML/JSON imports.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Literal

from pydantic import ValidationError

from app.domain.models import RuleConfig, Severity, TableConfig
from app.services.config_store import validate_table_config

ImportFormat = Literal["yaml", "json"]
DuplicateAction = Literal["skip", "overwrite", "import_new"]
ALLOWED_SEVERITIES = frozenset(s.value for s in Severity)
RULE_NAME_MAX_LEN = 200
WEIGHT_MIN = 0.0
WEIGHT_MAX = 100.0


def _parse_yaml(text: str) -> Any:
    try:
        import yaml  # type: ignore
    except Exception as e:
        raise RuntimeError(f"YAML support not available (missing PyYAML): {e!r}") from e
    return yaml.safe_load(text)


def parse_with_diagnostics(config_text: str, fmt: ImportFormat) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Parse config text; return (data, errors)."""
    errors: list[dict[str, Any]] = []
    text = config_text or ""
    if not text.strip():
        return None, [{"code": "EMPTY", "line": 1, "column": 1, "message": "Config text is empty."}]

    if fmt == "json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            return None, [
                {
                    "code": "JSON_SYNTAX",
                    "line": e.lineno,
                    "column": e.colno,
                    "message": e.msg,
                }
            ]
    else:
        try:
            data = _parse_yaml(text)
        except Exception as e:
            line, col = 1, 1
            msg = str(e)
            mark = getattr(e, "problem_mark", None)
            if mark is not None:
                line = int(getattr(mark, "line", 0)) + 1
                col = int(getattr(mark, "column", 0)) + 1
            return None, [{"code": "YAML_SYNTAX", "line": line, "column": col, "message": msg}]

    if not isinstance(data, dict):
        return None, [{"code": "INVALID_ROOT", "line": 1, "column": 1, "message": "Config must be a mapping at the top level."}]
    return data, errors


def infer_rule_category(expectation: str, metric_group: str | None = None) -> str:
    if metric_group:
        g = metric_group.strip().lower()
        labels = {
            "completeness": "Completeness",
            "uniqueness": "Uniqueness",
            "numeric_distribution": "Range",
            "validity_pattern": "Pattern",
            "custom_sql": "SQL",
            "volume": "Volume",
        }
        if g in labels:
            return labels[g]
    exp = (expectation or "").lower()
    if "not_be_null" in exp or "column_to_exist" in exp:
        return "Completeness"
    if "unique" in exp:
        return "Uniqueness"
    if "between" in exp or "in_set" in exp:
        return "Range"
    if "of_type" in exp or "be_of_type" in exp:
        return "Data Type"
    if "regex" in exp or "like_pattern" in exp:
        return "Pattern"
    if "sql" in exp or "query" in exp or exp == "custom_sql":
        return "SQL"
    if "row_count" in exp:
        return "Volume"
    return "Other"


def _normalize_name(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def _assign_temp_rule_ids(rules: list[dict[str, Any]]) -> None:
    for i, r in enumerate(rules):
        if not isinstance(r, dict):
            continue
        rid = str(r.get("rule_id") or "").strip()
        if not rid:
            r["rule_id"] = f"__import_pending_{i}_{uuid.uuid4().hex[:8]}__"


def _normalize_rule_dict(raw: dict[str, Any]) -> None:
    """Accept common shorthand fields from hand-authored YAML."""
    if "sql" in raw and "kwargs" not in raw:
        raw["kwargs"] = {"sql": raw.pop("sql")}
    elif "sql" in raw:
        kwargs = dict(raw.get("kwargs") or {})
        if "sql" not in kwargs:
            kwargs["sql"] = raw.pop("sql")
        raw["kwargs"] = kwargs
    if raw.get("severity") is None:
        raw["severity"] = "MEDIUM"
    if raw.get("weight") is None:
        raw["weight"] = 10.0
    if not str(raw.get("metric_group") or "").strip():
        exp = str(raw.get("expectation") or "")
        raw["metric_group"] = infer_rule_category(exp).lower().replace(" ", "_")
        if raw["metric_group"] == "data_type":
            raw["metric_group"] = "validity_pattern"
        elif raw["metric_group"] == "range":
            raw["metric_group"] = "numeric_distribution"
        elif raw["metric_group"] == "pattern":
            raw["metric_group"] = "validity_pattern"
        elif raw["metric_group"] == "sql":
            raw["metric_group"] = "custom_sql"
        elif raw["metric_group"] == "other":
            raw["metric_group"] = "custom_sql"


def _config_scope_errors(
    data: dict[str, Any],
    *,
    datasource: str,
    table_name: str,
) -> list[dict[str, Any]]:
    """Table/datasource in the file must match the asset the user selected."""
    errors: list[dict[str, Any]] = []
    selected_table = str(table_name).strip()
    declared_table = ""
    if "table_name" in data:
        declared_table = str(data.get("table_name") or "").strip()
    elif "table" in data:
        declared_table = str(data.get("table") or "").strip()

    if declared_table and declared_table != selected_table:
        errors.append(
            {
                "code": "TABLE_MISMATCH",
                "field": "table" if "table" in data else "table_name",
                "message": (
                    "This configuration is for a different table. "
                    "Select the table it was written for, or upload a config for the current table."
                ),
                "details": {
                    "config_table": declared_table,
                    "selected_table": selected_table,
                },
            }
        )

    if "datasource" in data:
        declared_ds = str(data.get("datasource") or "").strip()
        if declared_ds and declared_ds != str(datasource).strip():
            errors.append(
                {
                    "code": "DATASOURCE_MISMATCH",
                    "field": "datasource",
                    "message": (
                        "This configuration is for a different data source. "
                        "Select the matching source or use a config for the current connection."
                    ),
                    "details": {
                        "config_datasource": declared_ds,
                        "selected_datasource": str(datasource).strip(),
                    },
                }
            )
    return errors


def normalize_import_payload(
    data: dict[str, Any],
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
) -> dict[str, Any]:
    """Accept rules-only snippets or full table configs."""
    out = dict(data)
    # Support GE-style suites that use `table:` instead of `table_name:`
    if "table" in out and "table_name" not in out:
        # Remove before schema validation (TableConfig forbids extra keys)
        out.pop("table", None)
    out["datasource"] = datasource
    out["table_name"] = table_name
    if connection_id:
        out["connection_id"] = connection_id
    if out.get("execution_engine") is None:
        out["execution_engine"] = "sql"
    # Allow Great Expectations import format (expects validate_table_config to convert
    # `expectations:` -> internal `rules:` later).
    if "rules" in out:
        rules = out.get("rules")
        if not isinstance(rules, list):
            raise ValueError("Config 'rules' must be a list.")
        _assign_temp_rule_ids(rules)
        for r in rules:
            if isinstance(r, dict):
                _normalize_rule_dict(r)
            if isinstance(r, dict) and not str(r.get("rule_source") or "").strip():
                r["rule_source"] = "config"
    elif "expectations" in out:
        # nothing to do here; conversion happens in validate_table_config
        pass
    else:
        raise ValueError("Config must include either a 'rules' list or a Great Expectations 'expectations' list.")
    return out


def _business_rule_errors(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    seen_names: dict[str, int] = {}

    for idx, raw in enumerate(rules):
        if not isinstance(raw, dict):
            errors.append(
                {
                    "code": "INVALID_RULE",
                    "rule_index": idx,
                    "field": "rules",
                    "message": f"Rule {idx + 1}: must be an object.",
                }
            )
            continue

        exp = str(raw.get("expectation") or "").strip()
        if not exp:
            errors.append(
                {
                    "code": "MISSING_FIELD",
                    "rule_index": idx,
                    "field": "expectation",
                    "message": f"Rule {idx + 1}: missing required field 'expectation'.",
                }
            )

        sev = raw.get("severity")
        if sev is not None:
            sev_s = str(sev).strip().upper()
            if sev_s not in ALLOWED_SEVERITIES:
                errors.append(
                    {
                        "code": "INVALID_SEVERITY",
                        "rule_index": idx,
                        "field": "severity",
                        "message": (
                            f"Rule {idx + 1}: invalid severity '{sev}'. "
                            f"Allowed values: {', '.join(sorted(ALLOWED_SEVERITIES))}."
                        ),
                    }
                )
            else:
                raw["severity"] = sev_s

        weight = raw.get("weight")
        if weight is not None:
            try:
                w = float(weight)
            except (TypeError, ValueError):
                errors.append(
                    {
                        "code": "INVALID_WEIGHT",
                        "rule_index": idx,
                        "field": "weight",
                        "message": f"Rule {idx + 1}: weight must be numeric.",
                    }
                )
            else:
                if w < WEIGHT_MIN or w > WEIGHT_MAX:
                    errors.append(
                        {
                            "code": "INVALID_WEIGHT",
                            "rule_index": idx,
                            "field": "weight",
                            "message": f"Rule {idx + 1}: weight must be between {WEIGHT_MIN:g} and {WEIGHT_MAX:g}.",
                        }
                    )

        name = str(raw.get("rule_name") or "").strip()
        if name:
            if len(name) > RULE_NAME_MAX_LEN:
                errors.append(
                    {
                        "code": "RULE_NAME_TOO_LONG",
                        "rule_index": idx,
                        "field": "rule_name",
                        "message": f"Rule {idx + 1}: rule_name exceeds {RULE_NAME_MAX_LEN} characters.",
                    }
                )
            norm = _normalize_name(name)
            if norm in seen_names:
                errors.append(
                    {
                        "code": "DUPLICATE_RULE_NAME",
                        "rule_index": idx,
                        "field": "rule_name",
                        "message": f"Rule {idx + 1}: duplicate rule_name '{name}' (also at rule {seen_names[norm] + 1}).",
                    }
                )
            else:
                seen_names[norm] = idx

    return errors


def _schema_errors(payload: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        # validate_table_config may mutate input during GE conversion (it pops `expectations`).
        # Always validate on a copy so callers can reuse the original payload.
        import copy

        validate_table_config(copy.deepcopy(payload))
        return []
    except ValueError as e:
        try:
            parsed = json.loads(str(e))
        except Exception:
            return [{"code": "SCHEMA", "message": str(e)}]
        if isinstance(parsed, dict) and parsed.get("errors"):
            out: list[dict[str, Any]] = []
            for err in parsed["errors"]:
                loc = err.get("loc") or []
                rule_index = None
                field = None
                if len(loc) >= 2 and loc[0] == "rules" and str(loc[1]).isdigit():
                    rule_index = int(loc[1])
                    field = loc[2] if len(loc) > 2 else None
                out.append(
                    {
                        "code": "SCHEMA",
                        "rule_index": rule_index,
                        "field": field,
                        "message": err.get("msg") or parsed.get("message") or "Invalid schema.",
                    }
                )
            return out
        return [{"code": "SCHEMA", "message": parsed.get("message") or str(e)}]
    except ValidationError as e:
        return [{"code": "SCHEMA", "message": str(e)}]


def apply_rule_overrides(rules: list[RuleConfig], overrides: list[dict[str, Any]] | None) -> list[RuleConfig]:
    if not overrides:
        return rules
    by_idx = {int(o["rule_index"]): o for o in overrides if "rule_index" in o}
    out: list[RuleConfig] = []
    for i, r in enumerate(rules):
        o = by_idx.get(i)
        if not o:
            out.append(r)
            continue
        patch: dict[str, Any] = {}
        if o.get("severity") is not None:
            patch["severity"] = Severity(str(o["severity"]).strip().upper())
        if o.get("weight") is not None:
            patch["weight"] = float(o["weight"])
        if o.get("rule_name") is not None:
            patch["rule_name"] = str(o["rule_name"]).strip()
        out.append(r.model_copy(update=patch) if patch else r)
    return out


def build_preview_rows(rules: list[RuleConfig]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i, r in enumerate(rules):
        col = r.column
        if not col and r.columns:
            col = str(r.columns[0])
        rows.append(
            {
                "index": i,
                "rule_name": r.rule_name,
                "category": infer_rule_category(r.expectation, r.metric_group),
                "expectation": r.expectation,
                "column": col,
                "severity": r.severity.value if hasattr(r.severity, "value") else str(r.severity),
                "weight": r.weight,
                "rule_source": r.rule_source or "config",
            }
        )
    return rows


def build_summary(rules: list[RuleConfig]) -> dict[str, Any]:
    by_category: dict[str, int] = {}
    for r in rules:
        cat = infer_rule_category(r.expectation, r.metric_group)
        by_category[cat] = by_category.get(cat, 0) + 1
    return {"rules_detected": len(rules), "by_category": by_category}


def detect_duplicates(
    incoming: list[RuleConfig],
    existing: list[RuleConfig],
) -> list[dict[str, Any]]:
    existing_by_name: dict[str, RuleConfig] = {}
    for r in existing:
        name = _normalize_name(r.rule_name)
        if name:
            existing_by_name[name] = r

    dupes: list[dict[str, Any]] = []
    for i, r in enumerate(incoming):
        name = _normalize_name(r.rule_name)
        if not name:
            continue
        ex = existing_by_name.get(name)
        if ex:
            dupes.append(
                {
                    "import_index": i,
                    "rule_name": r.rule_name,
                    "existing_rule_id": ex.rule_id,
                    "message": f"{r.rule_name} already exists on this table.",
                }
            )
    return dupes


def prepare_import_config(
    config_text: str,
    fmt: ImportFormat,
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    rules_overrides: list[dict[str, Any]] | None = None,
    table_columns: list[str] | None = None,
) -> tuple[TableConfig | None, list[dict[str, Any]]]:
    data, parse_errors = parse_with_diagnostics(config_text, fmt)
    if parse_errors:
        return None, parse_errors
    assert data is not None

    scope_errors = _config_scope_errors(
        data,
        datasource=datasource,
        table_name=table_name,
    )
    if scope_errors:
        return None, scope_errors

    try:
        payload = normalize_import_payload(
            data,
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
    except ValueError as e:
        return None, [{"code": "NORMALIZE", "message": str(e)}]

    # First: schema validation (also converts GE expectations -> internal rules)
    schema_errors = _schema_errors(payload)
    if schema_errors:
        return None, schema_errors

    cfg = validate_table_config(payload)

    # Column restrictor: prevent importing rules that reference columns not on this table
    if table_columns is not None:
        allowed = {str(c).strip().lower() for c in table_columns if str(c).strip()}
        invalid: list[dict[str, Any]] = []
        for idx, r in enumerate(cfg.rules or []):
            # Direct column/columns fields
            cols: list[str] = []
            if r.column:
                cols.append(str(r.column))
            if r.columns:
                cols.extend([str(x) for x in (r.columns or [])])
            # GE table-columns expectations commonly use kwargs.column_list
            col_list = (r.kwargs or {}).get("column_list")
            if isinstance(col_list, list):
                cols.extend([str(x) for x in col_list])

            missing = [c for c in cols if str(c).strip() and str(c).strip().lower() not in allowed]
            if missing:
                invalid.append(
                    {
                        "code": "COLUMN_NOT_IN_TABLE",
                        "rule_index": idx,
                        "field": "column",
                        # UI already prefixes with "Rule N:"; keep message concise
                        "message": f"Column(s) not found on this table: {', '.join(sorted(set(missing)))}.",
                    }
                )
        if invalid:
            return None, invalid

    # Second: business validation (now we always have internal rules)
    biz_errors = _business_rule_errors([r.model_dump(mode="json") for r in (cfg.rules or [])])
    if biz_errors:
        return None, biz_errors

    cfg = cfg.model_copy(update={"rules": apply_rule_overrides(cfg.rules, rules_overrides)})

    from app.services.rule_identity_service import collect_all_rule_ids_in_env, prepare_rules_for_create

    id_pool = collect_all_rule_ids_in_env()
    rules = prepare_rules_for_create(cfg.rules, source="config", existing_ids=id_pool)
    cfg = cfg.model_copy(update={"rules": rules})
    return cfg, []


def preview_config_import(
    config_text: str,
    fmt: ImportFormat,
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    rules_overrides: list[dict[str, Any]] | None = None,
    existing_cfg: TableConfig | None = None,
    table_columns: list[str] | None = None,
) -> dict[str, Any]:
    cfg, errors = prepare_import_config(
        config_text,
        fmt,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        rules_overrides=rules_overrides,
        table_columns=table_columns,
    )
    if errors:
        return {"valid": False, "errors": errors, "rules": [], "summary": {}, "duplicates": []}

    assert cfg is not None
    existing_rules = list(existing_cfg.rules) if existing_cfg else []
    return {
        "valid": True,
        "errors": [],
        "rules": build_preview_rows(cfg.rules),
        "summary": build_summary(cfg.rules),
        "duplicates": detect_duplicates(cfg.rules, existing_rules),
    }


def _unique_rule_name(base: str, used: set[str]) -> str:
    name = base.strip()
    if _normalize_name(name) not in used:
        used.add(_normalize_name(name))
        return name
    n = 2
    while True:
        candidate = f"{name} ({n})"
        if _normalize_name(candidate) not in used:
            used.add(_normalize_name(candidate))
            return candidate
        n += 1


def commit_config_import(
    config_text: str,
    fmt: ImportFormat,
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    rules_overrides: list[dict[str, Any]] | None = None,
    resolutions: list[dict[str, Any]] | None = None,
    merge: bool = True,
    existing_cfg: TableConfig | None = None,
    username: str | None = None,
    table_columns: list[str] | None = None,
) -> tuple[TableConfig | None, list[dict[str, Any]], dict[str, Any]]:
    cfg, errors = prepare_import_config(
        config_text,
        fmt,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        rules_overrides=rules_overrides,
        table_columns=table_columns,
    )
    if errors:
        return None, errors, {}

    assert cfg is not None
    incoming = list(cfg.rules)
    existing = list(existing_cfg.rules) if existing_cfg else []
    existing_by_name = {_normalize_name(r.rule_name): r for r in existing if r.rule_name}

    resolution_map: dict[str, DuplicateAction] = {}
    for item in resolutions or []:
        name = str(item.get("rule_name") or "").strip()
        action = str(item.get("action") or "skip").strip().lower()
        if name and action in ("skip", "overwrite", "import_new"):
            resolution_map[_normalize_name(name)] = action  # type: ignore[assignment]

    if merge and existing_cfg:
        rules_by_id = {r.rule_id: r for r in existing}
    else:
        rules_by_id = {}

    used_names = {_normalize_name(r.rule_name) for r in rules_by_id.values() if r.rule_name}
    imported_count = 0
    skipped_count = 0
    overwritten_count = 0

    for rule in incoming:
        if username and not rule.created_by:
            rule = rule.model_copy(update={"created_by": username})

        norm = _normalize_name(rule.rule_name)
        is_dupe = norm in existing_by_name

        if is_dupe:
            action = resolution_map.get(norm, "skip")
            if action == "skip":
                skipped_count += 1
                continue
            if action == "overwrite":
                old = existing_by_name[norm]
                updated = rule.model_copy(update={"rule_id": old.rule_id})
                rules_by_id[old.rule_id] = updated
                existing_by_name[norm] = updated
                overwritten_count += 1
                imported_count += 1
                continue
            # import_new: fall through and add as new rule (may rename)

        rule_to_add = rule
        if norm in used_names:
            new_name = _unique_rule_name(rule.rule_name, used_names)
            rule_to_add = rule.model_copy(update={"rule_name": new_name})
            norm = _normalize_name(new_name)
        used_names.add(norm)
        rules_by_id[rule_to_add.rule_id] = rule_to_add
        existing_by_name[norm] = rule_to_add
        imported_count += 1

    if existing_cfg:
        base = existing_cfg
        if not merge:
            base = cfg.model_copy(
                update={
                    "execution_engine": cfg.execution_engine,
                    "partition": cfg.partition,
                    "connection_id": connection_id or cfg.connection_id or existing_cfg.connection_id,
                }
            )
        out_cfg = base.model_copy(update={"rules": list(rules_by_id.values())})
    else:
        out_cfg = cfg.model_copy(update={"rules": list(rules_by_id.values())})

    stats = {
        "imported": imported_count,
        "skipped": skipped_count,
        "overwritten": overwritten_count,
        "total_rules": len(out_cfg.rules),
    }
    return out_cfg, [], stats
