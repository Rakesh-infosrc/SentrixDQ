from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.services.dependency.types import DependencyCheckResult


class DependencyChecker(ABC):
    @abstractmethod
    def validate(self, creds: dict[str, Any], identifier: str) -> DependencyCheckResult:
        """Validate a single user-supplied identifier (no bulk listing)."""
