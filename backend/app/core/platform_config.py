"""
Neutral platform configuration (cloud-provider agnostic).

Provider-specific settings remain in ``gcp_config.py`` and ``databricks_config.py``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PlatformName = Literal["gcp", "databricks", "local"]


class PlatformSettings(BaseSettings):
    """Subset of hosting-platform settings not tied to a single cloud vendor."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    platform: PlatformName = Field(default="gcp", validation_alias="PLATFORM")


@lru_cache
def get_platform_settings() -> PlatformSettings:
    return PlatformSettings()
