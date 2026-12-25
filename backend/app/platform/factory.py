"""
Platform container factory — Databricks-only deployment.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import TYPE_CHECKING

from app.core.config import get_settings

if TYPE_CHECKING:
    from app.providers.databricks.container import DatabricksPlatformContainer

logger = logging.getLogger(__name__)


@lru_cache
def get_platform_container() -> "DatabricksPlatformContainer":
    """Return the cached Databricks platform container."""
    platform = (get_settings().platform or "databricks").lower()
    if platform != "databricks":
        raise RuntimeError(
            f"Unsupported PLATFORM={platform!r}. This repository is Databricks-only; set PLATFORM=databricks."
        )
    logger.debug("Resolving platform container for PLATFORM=databricks")
    from app.providers.databricks.container import DatabricksPlatformContainer

    return DatabricksPlatformContainer.create()


def clear_platform_container_cache() -> None:
    """Test helper — reset cached container after env changes."""
    get_platform_container.cache_clear()
