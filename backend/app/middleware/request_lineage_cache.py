"""Activate per-request lineage query cache for all API requests."""

from __future__ import annotations

from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.services.lineage.request_lineage_cache import (
    activate_request_lineage_cache,
    deactivate_request_lineage_cache,
    get_request_lineage_cache,
)


class RequestLineageCacheMiddleware(BaseHTTPMiddleware):
    """Scope Unity Catalog / DESCRIBE DETAIL deduplication to one HTTP request."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        _cache, token = activate_request_lineage_cache()
        try:
            response = await call_next(request)
            cache = get_request_lineage_cache()
            if cache and cache.stats().get("hits", 0) > 0:
                response.headers["X-Lineage-Cache-Hits"] = str(cache.stats()["hits"])
            return response
        finally:
            deactivate_request_lineage_cache(token)
