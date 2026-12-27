from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Depends

from app.services.ai_rule_generator import (
    generate_rules_from_profile,
    get_summary_provider,
    profile_upload_bytes,
)
from app.services.ai_copilot_service import copilot_service
from app.domain.copilot_models import CopilotQueryRequest, CopilotResponse
from app.services.ge_rule_validator import GERuleValidator
from app.services.suggest_rules_schema import (
    compare_schemas,
    filter_profile_columns,
    filter_rules_to_columns,
    normalize_column,
    sanitize_suggest_rule_display,
)
from app.services.table_metadata_service import (
    get_table_column_names_for_user,
    parse_table_columns_json,
)

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.services.platform.ai_feedback_store import store_copilot_feedback
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

_ALLOWED_UPLOAD_SUFFIXES = (".csv", ".xlsx", ".xls")


@router.post("/copilot/feedback")
async def copilot_feedback(
    request: dict,
    current_user: User = Depends(get_current_user),
):
    """Store user feedback for AI responses."""
    try:
        feedback_data = {
            "user": current_user.username,
            "query": request.get("query"),
            "response_summary": request.get("summary"),
            "rating": request.get("rating"),  # 'good' or 'bad'
            "comment": request.get("comment"),
            "context_type": request.get("context_type"),
            "context_id": request.get("context_id"),
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        store_copilot_feedback(feedback_data)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/copilot/query", response_model=CopilotResponse)
async def copilot_query(
    request: CopilotQueryRequest,
    current_user: User = Depends(get_current_user),
) -> CopilotResponse:
    """Enterprise AI Copilot query endpoint."""
    try:
        return copilot_service.process_query(request)
    except Exception as e:
        logging.getLogger(__name__).error(f"Copilot API error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/rules/generate")
async def generate_rules(
    file: UploadFile = File(...),
    table_name: str = Form(...),
    datasource: str = Form(...),
    connection_id: str | None = Form(default=None),
    table_columns: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Profile an uploaded file and suggest DQ rules scoped to columns that exist on the selected table.
    """
    filename = file.filename or ""
    lower = filename.lower()
    if not any(lower.endswith(ext) for ext in _ALLOWED_UPLOAD_SUFFIXES):
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Upload .csv, .xlsx, or .xls.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file.")

    table_name_clean = (table_name or "").strip()
    if not table_name_clean:
        raise HTTPException(status_code=400, detail="table_name is required.")
    RbacScopeService.require_table_access(current_user, datasource, table_name_clean, connection_id)

    client_columns = parse_table_columns_json(table_columns)
    resolved_columns, column_err = get_table_column_names_for_user(
        datasource=datasource,
        table_name=table_name_clean,
        connection_id=connection_id,
        user=current_user,
        client_columns=client_columns,
    )
    if not resolved_columns:
        raise HTTPException(
            status_code=400,
            detail=column_err or "Could not resolve columns for the selected table.",
        )

    try:
        profile = profile_upload_bytes(raw, filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Unable to parse/profile file: {e}")

    file_columns = list(profile.columns.keys())
    schema_match = compare_schemas(resolved_columns, file_columns)

    if not schema_match.matched_columns:
        raise HTTPException(
            status_code=400,
            detail=(
                "No columns in the uploaded file match the selected table. "
                f"Table has {len(schema_match.table_columns)} column(s); "
                f"file has {len(schema_match.file_columns)} column(s). "
                f"Missing from table: {', '.join(schema_match.missing_columns[:12])}"
                f"{'…' if len(schema_match.missing_columns) > 12 else ''}."
            ),
        )

    filtered_profile = filter_profile_columns(profile, schema_match.matched_columns)
    owner = (current_user.username or "").strip() or None

    rules, config_json = generate_rules_from_profile(
        filtered_profile,
        table_name=table_name_clean,
        created_by=owner,
    )

    profile_summary_text: str | None = None
    try:
        profile_summary_text = get_summary_provider().summarize(filtered_profile, rules)
    except Exception:
        profile_summary_text = None

    suggested_rules = [r.model_dump(mode="json") for r in rules]

    allowed_norm = {normalize_column(c) for c in schema_match.matched_columns}
    schema_map = {normalize_column(c): {} for c in schema_match.matched_columns}
    validator = GERuleValidator(actual_schema=schema_map, existing_rules=[])
    validated_rules, rejections = validator.validate(suggested_rules)
    suggested_rules, dropped = filter_rules_to_columns(validated_rules, schema_match.matched_columns)
    if dropped:
        logger.info("Suggest rules dropped after validation: %s", dropped[:10])

    suggested_rules = [sanitize_suggest_rule_display(r) for r in suggested_rules]

    merged_config = dict(config_json)
    merged_config["rules"] = suggested_rules

    return {
        "table_name": table_name_clean,
        "datasource": datasource,
        "connection_id": connection_id,
        "profile_summary": profile_summary_text,
        "suggested_rules": suggested_rules,
        "schema_match": schema_match.to_dict(),
        "column_discovery_note": column_err,
        "validation_rejections": rejections[:20] if rejections else [],
        "profiling_summary": {
            "row_count": filtered_profile.row_count,
            "columns": filtered_profile.columns,
            "file_columns_all": file_columns,
        },
        "config_json": merged_config,
        "config_text_json": json.dumps(merged_config, ensure_ascii=False, indent=2),
    }


@router.post("/rules/profile-live")
def profile_live_table_endpoint(
    payload: dict[str, Any],
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Profile a live warehouse table directly via SQL and suggest DQX/IoT rules (no CSV required)."""
    from app.services.live_profiler_service import run_live_warehouse_profile

    table_name = str(payload.get("table_name") or "").strip()
    datasource = str(payload.get("datasource") or "databricks").strip()
    connection_id = payload.get("connection_id")
    sample_limit = int(payload.get("sample_limit") or 5000)
    if not table_name:
        raise HTTPException(status_code=400, detail="table_name is required.")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    try:
        raw_rules, summary = run_live_warehouse_profile(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            sample_limit=min(max(sample_limit, 100), 50000),
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Live table profiling failed: {e}")

    schema_cols = list((summary.get("columns") or {}).keys())
    schema_map = {normalize_column(c): {} for c in schema_cols}
    validator = GERuleValidator(actual_schema=schema_map, existing_rules=[])
    validated_rules, rejections = validator.validate(raw_rules)

    return {
        "table_name": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "suggested_rules": validated_rules,
        "validation_rejections": rejections[:20],
        "profiling_summary": summary,
    }


@router.post("/rules/from-prompt")
def generate_rules_from_prompt_endpoint(
    payload: dict[str, Any],
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Compile natural language DQ requirements into executable DQX/IoT rules."""
    from app.services.live_profiler_service import synthesize_rules_from_prompt

    prompt = str(payload.get("prompt") or "").strip()
    table_name = str(payload.get("table_name") or "").strip()
    datasource = str(payload.get("datasource") or "databricks").strip()
    connection_id = payload.get("connection_id")
    client_columns = payload.get("columns") or []
    if not prompt or not table_name:
        raise HTTPException(status_code=400, detail="prompt and table_name are required.")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    resolved_columns, col_err = get_table_column_names_for_user(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        user=current_user,
        client_columns=client_columns if isinstance(client_columns, list) else None,
    )
    cols = resolved_columns or (client_columns if isinstance(client_columns, list) else [])
    raw_rules = synthesize_rules_from_prompt(prompt=prompt, columns=cols, table_name=table_name)
    schema_map = {normalize_column(c): {} for c in cols} if cols else {}
    validator = GERuleValidator(actual_schema=schema_map, existing_rules=[])
    validated_rules, rejections = validator.validate(raw_rules)
    return {
        "table_name": table_name,
        "datasource": datasource,
        "suggested_rules": validated_rules,
        "validation_rejections": rejections[:20],
        "column_discovery_note": col_err,
        "columns_used": cols,
    }


@router.post("/contracts/odcs/import")
def import_odcs_contract_endpoint(
    payload: dict[str, Any],
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Parse an ODCS YAML/JSON data contract into validated DQX/IoT rules."""
    from app.services.odcs_contract_service import parse_odcs_contract

    contract_text = str(payload.get("contract_text") or "")
    table_name = str(payload.get("table_name") or "").strip() or None
    client_columns = payload.get("columns") or []
    try:
        parsed = parse_odcs_contract(contract_text, target_table=table_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    cols = client_columns if isinstance(client_columns, list) and client_columns else parsed.get("columns_discovered", [])
    schema_map = {normalize_column(c): {} for c in cols} if cols else {}
    validator = GERuleValidator(actual_schema=schema_map, existing_rules=[])
    validated_rules, rejections = validator.validate(parsed["rules"])
    return {
        **parsed,
        "rules": validated_rules,
        "suggested_rules": validated_rules,
        "validation_rejections": rejections[:20],
    }


@router.get("/insights/{datasource}/{table_name:path}")
def get_advanced_table_insights_endpoint(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    max_age_hours: float | None = None,
    timestamp_column: str | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return Phase 8 advanced DQ insights: freshness, schema drift, trends, lineage & recommendations."""
    from app.services.advanced_dq_insights import get_table_advanced_insights

    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)
    try:
        return get_table_advanced_insights(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            max_age_hours=max_age_hours,
            timestamp_column=timestamp_column,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Advanced insights failed for %s/%s: %s", datasource, table_name, exc)
        raise HTTPException(status_code=500, detail=f"Failed to compute advanced insights: {exc}")


@router.post("/freshness/{datasource}/{table_name:path}")
def check_or_save_freshness_endpoint(
    datasource: str,
    table_name: str,
    payload: dict[str, Any] | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Run live table freshness check and optionally persist freshness SLA settings."""
    from app.services.advanced_dq_insights import evaluate_table_freshness

    body = dict(payload or {})
    connection_id = body.get("connection_id")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    max_age = body.get("max_age_hours")
    ts_col = body.get("timestamp_column")
    save_sla = bool(body.get("save_sla", False))
    try:
        return evaluate_table_freshness(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            max_age_hours=float(max_age) if max_age is not None else None,
            timestamp_column=str(ts_col).strip() if ts_col else None,
            save_sla=save_sla,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Freshness evaluation failed: {exc}")


@router.post("/schema-drift/{datasource}/{table_name:path}")
def capture_schema_drift_baseline_endpoint(
    datasource: str,
    table_name: str,
    payload: dict[str, Any] | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Capture current live schema as baseline or return current schema drift diff."""
    from app.services.advanced_dq_insights import detect_table_schema_drift, save_schema_baseline

    body = dict(payload or {})
    connection_id = body.get("connection_id")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    capture = bool(body.get("save_baseline", True))
    try:
        if capture:
            saved = save_schema_baseline(
                datasource=datasource,
                table_name=table_name,
                connection_id=connection_id,
                actor=current_user.username,
            )
            drift = detect_table_schema_drift(
                datasource=datasource,
                table_name=table_name,
                connection_id=connection_id,
            )
            return {**drift, "baseline_saved": True, "baseline": saved["baseline"]}
        return detect_table_schema_drift(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Schema drift baseline operation failed: {exc}")
