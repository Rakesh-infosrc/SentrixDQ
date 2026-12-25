from __future__ import annotations

from typing import Any

from app.domain.auth_models import User
from app.services.catalog.connection_scope_filter import (
    filter_inventory_rows_by_connection_scope,
)
from app.services.rbac_scope_service import RbacScopeService


def filter_catalog_rows_for_user(
    user: User,
    datasource: str,
    connection_id: str,
    conn: dict[str, Any],
    conn_name: str | None,
    rows: list[dict[str, Any]],
    *,
    apply_connection_scope: bool = True,
) -> list[dict[str, Any]]:
    """
    Rows visible in Asset Catalog for this user:
    integration connection scope (if enabled) ∩ per-user table RBAC.
    """
    scoped = (
        filter_inventory_rows_by_connection_scope(rows, conn)
        if apply_connection_scope and conn
        else list(rows)
    )

    if RbacScopeService.is_super_admin(user):
        return scoped

    out: list[dict[str, Any]] = []
    for row in scoped:
        qn = str(row.get("qualified_name") or "").strip()
        if not qn:
            continue
        if RbacScopeService.table_allowed(
            user,
            datasource,
            connection_id,
            conn_name,
            qn,
        ):
            out.append(row)
    return out
