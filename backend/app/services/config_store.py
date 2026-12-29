from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Literal

from pydantic import ValidationError

from app.domain.models import DatasourceType, RuleConfig, TableConfig
from app.core.config import get_settings
from app.services.platform.store_factory import get_config_store

def _parse_yaml(text: str) -> Any:
    try:
        import yaml  # type: ignore
    except Exception as e:
        raise RuntimeError(f"YAML support not available (missing PyYAML): {e!r}") from e
    return yaml.safe_load(text)


def parse_config_text(config_text: str, fmt: Literal["yaml", "json"]) -> dict[str, Any]:
    if fmt == "json":
        data = json.loads(config_text)
    else:
        data = _parse_yaml(config_text)

    if not isinstance(data, dict):
        raise ValueError("Config must be an object (mapping) at the top level.")
    return data


def _clean_validation_errors(e: ValidationError) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for err in e.errors():
        cleaned.append(
            {
                "loc": [str(p) for p in err.get("loc", [])],
                "msg": err.get("msg"),
                "type": err.get("type"),
            }
        )
    return cleaned


def _convert_ge_to_internal(data: dict[str, Any]) -> dict[str, Any]:
    """
    Attempts to convert a Great Expectations expectation suite (or a simple list of expectations)
    to our internal TableConfig schema format.
    """
    expectations = data.pop("expectations", None)
    data.pop("expectation_suite_name", None)
    data.pop("ge_cloud_id", None)
    data.pop("data_asset_type", None)

    if "rules" in data:
        return data
    
    if not isinstance(expectations, list):
        return data

    internal_rules = []
    for exp in expectations:
        if not isinstance(exp, dict):
            continue
            
        exp_type = exp.get("expectation_type")
        if not exp_type:
            continue
            
        kwargs = dict(exp.get("kwargs") or {})
        # Extract column/columns from kwargs if they exist
        column = kwargs.pop("column", None)
        columns = kwargs.pop("columns", None)
        
        # Meta might contain our rule_id or other Sentinel info
        meta = dict(exp.get("meta") or {})
        rule_id = str(meta.get("rule_id") or f"{exp_type}_{uuid.uuid4().hex[:8]}")
        
        from app.services.rule_identity_service import generate_rule_name

        rule = {
            "rule_id": rule_id,
            "rule_name": str(meta.get("rule_name") or "").strip()
            or generate_rule_name(
                {
                    "expectation": exp_type,
                    "column": column,
                    "columns": columns,
                    "kwargs": kwargs,
                    "meta": meta,
                }
            ),
            "rule_source": str(meta.get("rule_source") or "config"),
            "expectation": exp_type,
            "column": column,
            "columns": columns,
            "kwargs": kwargs,
            "severity": "HIGH",
            "enabled": True,
            "lifecycle_status": "ACTIVE",
            "meta": meta,
        }
        internal_rules.append(rule)
        
    return {
        **data,
        "rules": internal_rules,
    }


def validate_table_config(payload: dict[str, Any]) -> TableConfig:
    # Auto-convert GE format if detected
    if "expectations" in payload and "rules" not in payload:
        payload = _convert_ge_to_internal(payload)

    try:
        cfg = TableConfig.model_validate(payload)
    except ValidationError as e:
        raise ValueError(json.dumps({"message": "Invalid TableConfig schema.", "errors": _clean_validation_errors(e)}))
    from app.services.rule_identity_service import backfill_rule_names

    cfg = cfg.model_copy(update={"rules": backfill_rule_names(cfg.rules, default_source="config")})
    _ensure_unique_rule_ids(cfg.rules)
    return cfg


def _ensure_unique_rule_ids(rules: list[RuleConfig]) -> None:
    seen: set[str] = set()
    dupes: set[str] = set()
    for r in rules:
        if r.rule_id in seen:
            dupes.add(r.rule_id)
        seen.add(r.rule_id)
    if dupes:
        raise ValueError(f"Duplicate rule_id(s) not allowed: {', '.join(sorted(dupes))}")


def _coerce_table_config(value: TableConfig | dict[str, Any] | None) -> TableConfig | None:
    """Rehydrate TableConfig if cache returned a raw dict (legacy collision guard)."""
    if value is None:
        return None
    if isinstance(value, TableConfig):
        return value
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("config_json"), dict):
        cfg_dict = dict(value["config_json"])
        cid = cfg_dict.get("connection_id")
        if cid:
            cfg_dict["connection_id"] = cid
        return validate_table_config(cfg_dict)
    if "rules" in value or "table_name" in value:
        return validate_table_config(value)
    return None


def load_table_config(datasource: DatasourceType | str, table_name: str, connection_id: str | None = None) -> TableConfig | None:
    env = get_settings().environment.value
    ds_val = datasource.value if hasattr(datasource, "value") else str(datasource).lower()
    from app.core.request_context import get_active_lakebase_branch

    active_branch = get_active_lakebase_branch()

    def _load() -> TableConfig | None:
        if active_branch != "production":
            try:
                from app.providers.databricks import lakebase

                if lakebase.is_lakebase_configured():
                    lb_row = lakebase.get_branch_table_config(
                        env, ds_val, table_name, connection_id=connection_id, branch=active_branch
                    )
                    if lb_row and isinstance(lb_row.get("config_json"), dict):
                        cfg_dict = dict(lb_row["config_json"])
                        if connection_id:
                            cfg_dict["connection_id"] = connection_id
                        return validate_table_config(cfg_dict)
            except Exception:
                pass

        item = get_config_store().get_table_config(env, ds_val, table_name, connection_id=connection_id)
        if (not item or not isinstance(item.get("config_json"), dict)) and connection_id:
            item = get_config_store().get_table_config(env, ds_val, table_name, connection_id=None)
        if not item or not isinstance(item.get("config_json"), dict):
            return None
        cfg_dict = item["config_json"]
        if connection_id:
            cfg_dict = {**cfg_dict, "connection_id": connection_id}
        return validate_table_config(cfg_dict)

    from app.services.platform.metadata_cache import get_or_load

    cached = get_or_load(
        "table_config",
        (env, ds_val, table_name, connection_id or "", active_branch),
        _load,
    )
    return _coerce_table_config(cached)


def save_table_config(cfg: TableConfig) -> None:
    env = get_settings().environment.value
    from app.core.request_context import get_active_lakebase_branch

    active_branch = get_active_lakebase_branch()
    payload = cfg.model_dump(mode="json")

    if active_branch != "production":
        try:
            from app.providers.databricks import lakebase

            if lakebase.is_lakebase_configured():
                lakebase.upsert_branch_table_config(
                    env,
                    cfg.datasource.value,
                    cfg.table_name,
                    payload,
                    connection_id=getattr(cfg, "connection_id", None),
                    branch=active_branch,
                )
                from app.services.platform.metadata_cache import invalidate_prefix

                invalidate_prefix("table_config", (env, cfg.datasource.value, cfg.table_name))
                return
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning(
                "[lakebase] Branch save failed (%s), falling back to primary store: %s",
                active_branch,
                exc,
            )

    get_config_store().upsert_table_config(env, cfg.datasource.value, cfg.table_name, payload)
    try:
        from app.providers.databricks import lakebase

        if lakebase.is_lakebase_configured():
            lakebase.upsert_branch_table_config(
                env,
                cfg.datasource.value,
                cfg.table_name,
                payload,
                connection_id=getattr(cfg, "connection_id", None),
                branch="production",
            )
    except Exception:
        pass
    from app.services.platform.metadata_cache import invalidate_prefix

    invalidate_prefix("table_config", (env, cfg.datasource.value, cfg.table_name))


def delete_config(datasource: DatasourceType, table_name: str) -> None:
    env = get_settings().environment.value
    get_config_store().delete_table_config(env, datasource.value, table_name)


def upsert_rule(cfg: TableConfig, rule: RuleConfig) -> TableConfig:
    rules = [r for r in cfg.rules if r.rule_id != rule.rule_id]
    rules.append(rule)
    new_cfg = cfg.model_copy(update={"rules": rules})
    _ensure_unique_rule_ids(new_cfg.rules)
    return new_cfg


def replace_rule(cfg: TableConfig, rule_id: str, rule: RuleConfig) -> TableConfig:
    if rule_id != rule.rule_id:
        raise ValueError("rule_id in path must match rule_id in body.")
    orig = next((r for r in cfg.rules if r.rule_id == rule_id), None)
    if not orig:
        raise KeyError(f"Rule '{rule_id}' not found.")
    from datetime import datetime, timezone

    prev_version = max(1, int(getattr(orig, "version", 1) or 1))
    req_version = int(getattr(rule, "version", 1) or 1)
    next_version = req_version if req_version > prev_version else prev_version + 1
    stamped = rule.model_copy(
        update={
            "version": next_version,
            "updated_at": rule.updated_at or datetime.now(timezone.utc).isoformat(),
        }
    )
    return upsert_rule(cfg, stamped)


def delete_rule(cfg: TableConfig, rule_id: str) -> TableConfig:
    found = any(r.rule_id == rule_id for r in cfg.rules)
    if not found:
        raise KeyError(f"Rule '{rule_id}' not found.")
    rules = [r for r in cfg.rules if r.rule_id != rule_id]
    return cfg.model_copy(update={"rules": rules})


def toggle_rule(cfg: TableConfig, rule_id: str, enabled: bool) -> TableConfig:
    from datetime import datetime, timezone

    updated = False
    new_rules: list[RuleConfig] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    for r in cfg.rules:
        if r.rule_id == rule_id:
            prev_ver = max(1, int(getattr(r, "version", 1) or 1))
            new_rules.append(
                r.model_copy(
                    update={
                        "enabled": enabled,
                        "version": prev_ver + 1,
                        "updated_at": now_iso,
                    }
                )
            )
            updated = True
        else:
            new_rules.append(r)
    if not updated:
        raise KeyError(f"Rule '{rule_id}' not found.")
    return cfg.model_copy(update={"rules": new_rules})


def set_rule_lifecycle(
    cfg: TableConfig,
    rule_id: str,
    lifecycle_status: Literal["DRAFT", "ACTIVE", "DISABLED", "DEPRECATED"],
    *,
    updated_by: str | None = None,
) -> TableConfig:
    """Set lifecycle_status for a rule (e.g. promote DRAFT -> ACTIVE or demote to DISABLED/DEPRECATED)."""
    from datetime import datetime, timezone

    updated = False
    new_rules: list[RuleConfig] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    for r in cfg.rules:
        if r.rule_id == rule_id:
            prev_ver = max(1, int(getattr(r, "version", 1) or 1))
            patch_fields: dict[str, Any] = {
                "lifecycle_status": lifecycle_status,
                "version": prev_ver + 1,
                "updated_at": now_iso,
            }
            if updated_by:
                patch_fields["updated_by"] = updated_by
            if lifecycle_status == "ACTIVE":
                patch_fields["enabled"] = True
            elif lifecycle_status in ("DISABLED", "DEPRECATED"):
                patch_fields["enabled"] = False
            new_rules.append(r.model_copy(update=patch_fields))
            updated = True
        else:
            new_rules.append(r)
    if not updated:
        raise KeyError(f"Rule '{rule_id}' not found.")
    return cfg.model_copy(update={"rules": new_rules})


def update_rule_status(
    cfg: TableConfig,
    updates: list[dict[str, Any]],
) -> TableConfig:
    """Update metadata for multiple rules at once. Each update dict must have 'rule_id'."""
    update_map = {u["rule_id"]: u for u in updates}
    new_rules: list[RuleConfig] = []
    found_any = False
    
    for r in cfg.rules:
        if r.rule_id in update_map:
            u = update_map[r.rule_id]
            # Create update dict filtering out common fields and keeping last_* ones
            upd = {k: v for k, v in u.items() if k != "rule_id"}
            new_rules.append(r.model_copy(update=upd))
            found_any = True
        else:
            new_rules.append(r)
            
    if not found_any and updates:
        # If we had updates but none were found by ID, it's worth noting, but maybe not a hard error
        # for bulk updates where some rules might have been deleted/renamed.
        pass
        
    return cfg.model_copy(update={"rules": new_rules})

def enrich_rule_metadata(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Overlays latest configured metadata (severity, created_by) onto rule result items.
    """
    _cache: dict[str, TableConfig | None] = {}
    logger = logging.getLogger(__name__)
    
    for f in items:
        ds = f.get("datasource")
        tn = f.get("table_name")
        rule_id = f.get("rule_id")
        
        if not ds or not tn or not rule_id:
            continue
            
        key = f"{ds}:{tn}"
        if key not in _cache:
            try:
                _cache[key] = load_table_config(DatasourceType(ds.lower()), tn)
            except Exception as e:
                logger.warning(f"Failed to load config for {key} in enrichment: {e}")
                _cache[key] = None
        
        cfg = _cache[key]
        if cfg:
            rule_id_clean = rule_id.replace("expect_", "").lower()
            match = next((r for r in cfg.rules if r.rule_id == rule_id or r.rule_id.lower() == rule_id_clean or r.rule_id.replace("expect_", "").lower() == rule_id_clean), None)
            
            if match:
                if match.severity:
                    sev_str = str(getattr(match.severity, "value", str(match.severity))).upper()
                    f["severity"] = sev_str
                    if isinstance(f.get("details"), dict):
                        f["details"]["severity"] = sev_str
                
                if match.created_by:
                    f["created_by"] = match.created_by
                    if isinstance(f.get("details"), dict):
                        f["details"]["created_by"] = match.created_by

    return items


def enrich_rule_severities(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Legacy wrapper for backward compatibility."""
    return enrich_rule_metadata(items)

