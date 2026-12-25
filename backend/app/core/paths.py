"""Filesystem path resolution for local dev and Databricks App runtime."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path


def _repo_root() -> Path:
    # backend/app/core/paths.py -> repo root is three parents up from app/
    return Path(__file__).resolve().parents[3]


@lru_cache
def resolve_frontend_dist() -> Path:
    """
    Resolve the React production build directory.

    Resolution order:
    1. ``FRONTEND_DIST_PATH`` environment variable (explicit override)
    2. Resolved relative path from cwd (Databricks App: ``./frontend/dist``)
    3. ``/app/frontend/dist`` (legacy container layout)
    4. ``<repo>/frontend/dist`` (local ``npm run build``)
    """
    explicit = os.getenv("FRONTEND_DIST_PATH", "").strip()
    if explicit:
        candidate = Path(explicit)
        if not candidate.is_absolute():
            candidate = (Path.cwd() / candidate).resolve()
        return candidate

    candidates = (
        (Path.cwd() / "frontend" / "dist").resolve(),
        Path("/app/frontend/dist"),
        _repo_root() / "frontend" / "dist",
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return candidates[-1]
