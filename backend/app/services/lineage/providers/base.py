"""
Provider abstraction + normalized lineage graph (internal read model).

Workers should call providers via LineageOrchestrationService; HTTP layer remains snapshot-first.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LineageNode:
    id: str
    kind: str = "table"
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class LineageEdge:
    source: str
    target: str
    kind: str = "lineage"
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedLineageGraph:
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    provenance: dict[str, Any]


@dataclass
class LineageExtractionContext:
    datasource: str
    connection_id: str | None
    table_name: str
    env: str
    extras: dict[str, Any] = field(default_factory=dict)


class LineageProvider(ABC):
    """Pluggable lineage backend per warehouse."""

    name: str = "abstract"

    @abstractmethod
    def supports(self, datasource: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def extract_table_lineage(self, ctx: LineageExtractionContext) -> NormalizedLineageGraph:
        raise NotImplementedError

    @abstractmethod
    def extract_column_lineage(self, ctx: LineageExtractionContext) -> NormalizedLineageGraph:
        raise NotImplementedError
