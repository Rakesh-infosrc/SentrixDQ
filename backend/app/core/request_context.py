"""Per-request context for Databricks workspace identity (user token propagation)."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

_user_access_token: ContextVar[str | None] = ContextVar("user_access_token", default=None)
_request_headers: ContextVar[dict[str, str] | None] = ContextVar("request_headers", default=None)


def set_workspace_request_context(*, user_access_token: str | None, headers: dict[str, str] | None) -> None:
    _user_access_token.set(user_access_token)
    _request_headers.set(headers)


def clear_workspace_request_context() -> None:
    _user_access_token.set(None)
    _request_headers.set(None)


def get_user_access_token() -> str | None:
    return _user_access_token.get()


def get_request_headers() -> dict[str, str]:
    return dict(_request_headers.get() or {})
