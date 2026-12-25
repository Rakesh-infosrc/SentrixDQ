"""Capture Databricks Apps forwarded headers into request context."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.request_context import clear_workspace_request_context, set_workspace_request_context
from app.services.databricks.workspace_identity import extract_user_access_token, is_workspace_identity_active


class WorkspaceIdentityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not is_workspace_identity_active():
            return await call_next(request)

        headers = {str(k).lower(): str(v) for k, v in request.headers.items()}
        token = extract_user_access_token(headers)
        set_workspace_request_context(user_access_token=token, headers=headers)
        try:
            return await call_next(request)
        finally:
            clear_workspace_request_context()
