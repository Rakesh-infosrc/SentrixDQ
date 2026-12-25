"""Request correlation id (``X-Correlation-ID``) via contextvars."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_CORRELATION_ID: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def get_correlation_id() -> str | None:
    return _CORRELATION_ID.get()


def set_correlation_id(value: str | None) -> Token:
    return _CORRELATION_ID.set(value)


def reset_correlation_id(token: Token) -> None:
    _CORRELATION_ID.reset(token)


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Propagate ``X-Correlation-ID`` (generate if absent) and echo on response."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        header_cid = request.headers.get("X-Correlation-ID") or request.headers.get("x-correlation-id")
        cid = (header_cid or "").strip() or str(uuid.uuid4())
        token = set_correlation_id(cid)
        try:
            response: Response = await call_next(request)
            response.headers["X-Correlation-ID"] = cid
            return response
        finally:
            reset_correlation_id(token)
