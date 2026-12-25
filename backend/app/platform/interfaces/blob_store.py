"""
Object/blob storage abstraction.

DQ-specific helpers (``write_table_run``, etc.) remain on the legacy results
store facade until Phase 2.
"""

from __future__ import annotations

from typing import Protocol


class BlobStore(Protocol):
    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        content_encoding: str | None = None,
    ) -> str:
        """Store object; returns provider URI (e.g. gs://bucket/key)."""
        ...

    def get_bytes(self, key: str) -> bytes:
        ...

    def delete(self, key: str) -> bool:
        ...

    def list_keys(self, prefix: str) -> list[str]:
        """List object keys under prefix (not including bucket name)."""
        ...
