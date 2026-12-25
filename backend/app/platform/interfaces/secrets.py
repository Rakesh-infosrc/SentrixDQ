"""
Secrets abstraction for connection credentials and platform secrets.

Matches the duck-typed API of ``app.services.gcp.secret_manager_store``.
"""

from __future__ import annotations

from typing import Any, Protocol


class SecretsProvider(Protocol):
    def save_secret(
        self,
        connector: str,
        payload: dict[str, Any],
        connection_id: str | None = None,
    ) -> dict[str, Any]:
        """Create or update a secret. Returns metadata (name, version, last_changed)."""
        ...

    def load_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        ...

    def delete_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> bool:
        ...

    def masked_secret(self, connector: str) -> dict[str, Any] | None:
        """Return payload with sensitive fields redacted."""
        ...
