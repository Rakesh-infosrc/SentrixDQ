"""Rule cache stub — vector RAG was GCP-only; Databricks uses on-demand generation."""

from __future__ import annotations

from typing import Any


class RuleCacheService:
    def lookup_similar_rules(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]] | None:
        return None

    def index_rule_context(self, *args: Any, **kwargs: Any) -> None:
        return None


_service: RuleCacheService | None = None


def get_rule_cache_service() -> RuleCacheService:
    global _service
    if _service is None:
        _service = RuleCacheService()
    return _service
