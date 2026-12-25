"""Resolve ``LineageProvider`` by datasource string (Databricks-only)."""

from __future__ import annotations

from typing import Any

from app.services.lineage.providers.base import LineageProvider
from app.services.lineage.providers.databricks_provider import DatabricksLineageProvider

_DEFAULT_ORDER: tuple[LineageProvider, ...] = (DatabricksLineageProvider(),)


class LineageProviderRegistry:
    def __init__(self, providers: tuple[LineageProvider, ...] | None = None) -> None:
        self._providers = providers or _DEFAULT_ORDER

    def resolve(self, datasource: str) -> LineageProvider | None:
        ds = (datasource or "").strip().lower()
        for p in self._providers:
            if p.supports(ds):
                return p
        return None

    def all_capabilities(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self._providers:
            caps = dict(p.capabilities())
            caps["name"] = p.name
            out.append(caps)
        return out


registry = LineageProviderRegistry()
