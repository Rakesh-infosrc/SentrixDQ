from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CatalogScanStatus = Literal["pending", "running", "success", "partial", "failed"]
CatalogScanTrigger = Literal["sync", "manual", "scheduled"]


class CatalogInventoryRow(BaseModel):
    datasource: str
    connection_id: str
    qualified_name: str
    database: str = ""
    schema: str = ""
    table_name: str = ""
    table_type: str = "TABLE"
    owner: str | None = None
    last_discovered_at: str
    last_seen_scan_run_id: str
    is_active: bool = True
    removed_at: str | None = None
    platform_metadata: dict[str, Any] = Field(default_factory=dict)


class CatalogScanRun(BaseModel):
    scan_run_id: str
    datasource: str
    connection_id: str
    status: CatalogScanStatus = "pending"
    trigger: CatalogScanTrigger = "manual"
    started_at: str | None = None
    finished_at: str | None = None
    tables_upserted: int = 0
    tables_tombstoned: int = 0
    error_message: str | None = None
