"""Databricks AI adapter placeholder."""

from __future__ import annotations

from app.domain.models import RuleConfig
from app.services.ai_rule_generator import ProfileResult


class DatabricksAIAdapter:
    """Deterministic fallback until a Databricks Model Serving endpoint is configured."""

    def summarize(self, profile: ProfileResult, rules: list[RuleConfig]) -> str:
        return "Profile analyzed and rules generated using deterministic Databricks provider fallback."

    def complete(
        self,
        prompt: str,
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> str:
        return ""

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] for _ in texts]
