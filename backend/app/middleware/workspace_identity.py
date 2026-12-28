"""Capture Databricks Apps forwarded headers into request context."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.request_context import (
    clear_workspace_request_context,
    set_active_lakebase_branch,
    set_workspace_request_context,
)
from app.services.databricks.workspace_identity import extract_user_access_token, is_workspace_identity_active


class WorkspaceIdentityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        headers = {str(k).lower(): str(v) for k, v in request.headers.items()}
        raw_branch = headers.get("x-lakebase-branch") or request.query_params.get("branch")
        if raw_branch:
            try:
                from app.providers.databricks.lakebase import validate_branch_slug

                set_active_lakebase_branch(validate_branch_slug(raw_branch))
            except Exception:
                set_active_lakebase_branch("production")
        else:
            set_active_lakebase_branch("production")

        if is_workspace_identity_active():
            token = extract_user_access_token(headers)
            set_workspace_request_context(user_access_token=token, headers=headers)
        try:
            return await call_next(request)
        finally:
            clear_workspace_request_context()
