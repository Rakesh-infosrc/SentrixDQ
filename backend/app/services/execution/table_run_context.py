"""Per-table-run metadata cache shared across rule execution."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import TableConfig


@dataclass
class TableRunContext:
    """Column metadata and config loaded once per table run."""

    physical_columns: tuple[str, ...]
    physical_column_types: dict[str, str]
    config: TableConfig

    def column_type(self, column_name: str) -> str | None:
        if not column_name:
            return None
        return self.physical_column_types.get(column_name.lower())
