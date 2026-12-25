from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.schemas.dynamic_rule_sql_preview import (
    DynamicRuleSqlPreviewRequest,
    DynamicRuleSqlPreviewResponse,
)
from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.dynamic_rule_sql.models import ParameterSpec
from app.services.dynamic_rule_sql.preview import preview_sql_template

router = APIRouter(prefix="/dq/rules", tags=["dynamic-rule-sql"])


@router.post("/sql/preview", response_model=DynamicRuleSqlPreviewResponse)
def post_dynamic_rule_sql_preview(
    body: DynamicRuleSqlPreviewRequest,
    current_user: User = Depends(get_current_user),
) -> DynamicRuleSqlPreviewResponse:
    """
    Preview resolved SQL only: no warehouse execution, no persistence.
    Requires an authenticated user (same posture as other DQ APIs).
    """
    schema_map: dict[str, ParameterSpec] | None = None
    if body.parameter_schema:
        schema_map = {
            name: ParameterSpec(type=entry.type, required=entry.required)
            for name, entry in body.parameter_schema.items()
        }
    payload = preview_sql_template(
        sql_template=body.sql_template,
        parameters=body.parameters,
        parameter_schema=schema_map,
        default_parameters=body.default_parameters,
        column_types=body.column_types,
        execution_timezone=body.timezone,
        as_of=body.as_of,
        dialect=body.dialect,
    )
    return DynamicRuleSqlPreviewResponse.model_validate(payload)
