from __future__ import annotations

from app.services.dependency.base import DependencyChecker
from app.services.dependency.databricks_checker import DatabricksJobChecker, DatabricksPipelineChecker


def get_dependency_checker(provider: str, dependency_type: str) -> DependencyChecker | None:
    p = (provider or "databricks").strip().lower()
    t = (dependency_type or "").strip().lower()

    if p != "databricks":
        return None

    if t == "pipeline":
        return DatabricksPipelineChecker()
    return DatabricksJobChecker()
