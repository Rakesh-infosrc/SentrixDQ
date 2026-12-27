"""UC Volume backed blob/artifact store."""

from __future__ import annotations

import logging
import time
from pathlib import PurePosixPath

import requests

from app.core.databricks_config import get_databricks_settings

logger = logging.getLogger(__name__)


class DatabricksVolumeStoreAdapter:
    """BlobStore implementation backed by Unity Catalog Volumes."""

    def __init__(self, volume: str = "failed_samples_volume") -> None:
        self._settings = get_databricks_settings()
        self._volume = volume

    def _base_url(self) -> str:
        if not self._settings.host:
            raise RuntimeError("DATABRICKS_HOST is required for UC Volume artifacts.")
        return f"https://{self._settings.host}"

    def _headers(self) -> dict[str, str]:
        token = self._settings.access_token
        if not token:
            try:
                from app.core.request_context import get_user_access_token
                from app.services.databricks.workspace_identity import (
                    extract_user_access_token,
                    get_service_principal_token,
                    is_workspace_identity_active,
                )

                if is_workspace_identity_active():
                    token = (
                        get_user_access_token()
                        or extract_user_access_token()
                        or get_service_principal_token()
                    )
            except Exception as exc:
                logger.debug("Workspace identity token resolution for UC volume skipped: %s", exc)
        if not token:
            raise RuntimeError("DATABRICKS_TOKEN is required for UC Volume artifacts.")
        return {"Authorization": f"Bearer {token}"}

    def _catalog(self) -> str:
        if not self._settings.default_catalog:
            raise RuntimeError("DATABRICKS_DQ_CATALOG is required for UC Volume artifacts.")
        return self._settings.default_catalog

    def _volume_path(self, key: str) -> str:
        normalized = str(PurePosixPath("/", key.lstrip("/"))).lstrip("/")
        return f"/Volumes/{self._catalog()}/artifacts/{self._volume}/{normalized}"

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        content_encoding: str | None = None,
    ) -> str:
        path = self._volume_path(key)
        headers = {**self._headers(), "Content-Type": content_type}
        if content_encoding:
            headers["Content-Encoding"] = content_encoding
        started = time.perf_counter()
        resp = requests.put(
            f"{self._base_url()}/api/2.0/fs/files{path}",
            headers=headers,
            data=data,
            timeout=self._settings.request_timeout_seconds,
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        if resp.status_code >= 400:
            logger.warning(
                "[databricks-volume] write failed key=%s status=%s latency_ms=%s",
                key,
                resp.status_code,
                latency_ms,
            )
            raise RuntimeError(f"UC Volume write failed ({resp.status_code}): {resp.text[:300]}")
        logger.info(
            "[databricks-volume] wrote key=%s bytes=%s latency_ms=%s",
            key,
            len(data),
            latency_ms,
        )
        return f"dbfs:{path}"

    def get_bytes(self, key: str) -> bytes:
        path = self._volume_path(key)
        resp = requests.get(
            f"{self._base_url()}/api/2.0/fs/files{path}",
            headers=self._headers(),
            timeout=self._settings.request_timeout_seconds,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"UC Volume read failed ({resp.status_code}): {resp.text[:300]}")
        return resp.content

    def delete(self, key: str) -> bool:
        path = self._volume_path(key)
        resp = requests.delete(
            f"{self._base_url()}/api/2.0/fs/files{path}",
            headers=self._headers(),
            timeout=self._settings.request_timeout_seconds,
        )
        return resp.status_code < 400

    def list_keys(self, prefix: str) -> list[str]:
        path = self._volume_path(prefix)
        resp = requests.get(
            f"{self._base_url()}/api/2.0/fs/directories{path}",
            headers=self._headers(),
            timeout=self._settings.request_timeout_seconds,
        )
        if resp.status_code >= 400:
            logger.debug("[databricks-volume] list skipped prefix=%s status=%s", prefix, resp.status_code)
            return []
        body = resp.json()
        entries = body.get("contents") or []
        volume_prefix = f"/Volumes/{self._catalog()}/artifacts/{self._volume}/"
        return [
            str(item.get("path", "")).removeprefix(volume_prefix)
            for item in entries
            if item.get("path")
        ]
