"""
AI abstraction for summarization, completion, and embeddings.

Phase 1: GCP adapter delegates summarize to existing ``get_summary_provider()``.
Completion/embeddings are wired in later waves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.domain.models import RuleConfig
    from app.services.ai_rule_generator import ProfileResult


class AIProvider(Protocol):
    def summarize(self, profile: "ProfileResult", rules: list["RuleConfig"]) -> str:
        """Profile + suggested rules → human-readable summary."""
        ...

    def complete(
        self,
        prompt: str,
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> str:
        """General text completion (copilot, etc.)."""
        ...

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Batch text embeddings for semantic search."""
        ...
