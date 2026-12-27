"""
Central RBAC scope checks: role (SUPER_ADMIN / ADMIN / USER) plus
allowed_connections, allowed_tables, allowed_dashboards, and legacy allowed_datasources.
"""

from __future__ import annotations

import fnmatch
from typing import Optional, List, Dict, Any, Union

from fastapi import HTTPException, status

from app.domain.auth_models import User, UserRole
from app.services.authz_service import AuthzService
from app.services.audit_service import audit_service
import time

# Short-lived caches for redundant lookups during list operations
_CONNECTION_NAME_CACHE: dict[str, tuple[float, str]] = {}
_SUPERVISED_USERS_CACHE: dict[str, tuple[float, list[str]]] = {}
_EFFECTIVE_SCOPE_CACHE: dict[str, tuple[float, dict[str, list[str]]]] = {}
_APP_MEMBERSHIP_CACHE: dict[str, tuple[float, list[str]]] = {}
_CACHE_TTL = 10.0 # seconds

def _get_rbac_cache(cache: dict, key: str):
    if key in cache:
        ts, val = cache[key]
        if time.time() - ts < _CACHE_TTL:
            return val
    return None

def _set_rbac_cache(cache: dict, key: str, val: any):
    cache[key] = (time.time(), val)


class RbacScopeService:
    @staticmethod
    def is_super_admin(user: User) -> bool:
        return user.role == UserRole.SUPER_ADMIN

    @staticmethod
    def resolve_connection_by_id(connection_id: str) -> tuple[str, dict[str, Any]] | None:
        """Return ``(datasource, connection dict)`` for a Firestore connection document id."""
        cid = (connection_id or "").strip()
        if not cid:
            return None
        from app.services.platform.store_factory import get_connections_store

        store = get_connections_store()
        for ds in ("databricks", "snowflake", "bigquery"):
            conn = store.get_connection(ds, cid)
            if conn:
                actual_ds = (conn.get("datasource") or ds).strip().lower()
                return actual_ds, conn
        return None

    @staticmethod
    def list_accessible_connection_ids(user: User) -> list[str] | None:
        """
        Connection ids the user may use (same rules as integrations list API).

        Returns ``None`` when the user may access all connections (super-admin or wildcard).
        """
        if RbacScopeService.is_super_admin(user):
            return None

        scopes = RbacScopeService.get_effective_scopes(user)
        if RbacScopeService._has_wildcard(scopes.get("connections") or []):
            return None

        from app.services.platform.store_factory import get_connections_store

        store = get_connections_store()
        ids: list[str] = []
        for ds in ("databricks", "snowflake", "bigquery"):
            for conn in store.list_connections(ds) or []:
                cid = (conn.get("id") or "").strip()
                if not cid:
                    continue
                cname = (conn.get("connection_name") or "").strip() or None
                if RbacScopeService.connection_allowed(user, ds, cid, cname):
                    ids.append(cid)
        return list(dict.fromkeys(ids))

    @staticmethod
    def connection_id_allowed(user: User, connection_id: str | None) -> bool:
        """Whether ``connection_id`` is in the user's effective integration scope."""
        if not connection_id or RbacScopeService.is_super_admin(user):
            return True

        cid = connection_id.strip()
        looked = RbacScopeService.resolve_connection_by_id(cid)
        if looked:
            ds_val, conn = looked
            cname = (conn.get("connection_name") or "").strip() or None
            return RbacScopeService.connection_allowed(user, ds_val, cid, cname)

        scopes = RbacScopeService.get_effective_scopes(user)
        if RbacScopeService._has_wildcard(scopes.get("connections") or []):
            return True
        cid_l = cid.lower()
        for entry in scopes.get("connections") or []:
            e = (entry or "").strip()
            if not e or e == "*":
                return True
            if ":" in e:
                _, right = [x.strip() for x in e.split(":", 1)]
                if right.lower() == cid_l:
                    return True
            elif e.lower() == cid_l:
                return True
        return False

    @staticmethod
    def _has_wildcard(values: list[str] | None) -> bool:
        return bool(values) and "*" in values

    @staticmethod
    def _connection_name(datasource: str, connection_id: str | None) -> str | None:
        if not connection_id:
            return None
        
        ckey = f"{datasource}:{connection_id}"
        cached = _get_rbac_cache(_CONNECTION_NAME_CACHE, ckey)
        if cached:
            return cached

        from app.services.platform.store_factory import get_connections_store
        conn = get_connections_store().get_connection(datasource, connection_id)
        if not conn:
            return None
        
        name = (conn.get("connection_name") or "").strip() or None
        if name:
            _set_rbac_cache(_CONNECTION_NAME_CACHE, ckey, name)
        return name

    @staticmethod
    def get_effective_scopes(user: User) -> dict[str, list[str]]:
        """
        Computes the aggregate scope for a user by merging direct scopes 
        with inherited team scopes.
        """
        # 1. Check Cache
        ckey = f"scope:{user.user_id}"
        cached = _get_rbac_cache(_EFFECTIVE_SCOPE_CACHE, ckey)
        if cached:
            return cached

        # 2. Start with User Direct Scopes
        effective = {
            "connections": list(user.allowed_connections or []),
            "tables": list(user.allowed_tables or []),
            "dashboards": list(user.allowed_dashboards or []),
            "datasources": list(user.allowed_datasources or [])
        }

        # 3. Merge Team Scopes
        if hasattr(user, "team_ids") and user.team_ids:
            from app.core.container import get_team_repository

            teams = get_team_repository()
            for tid in user.team_ids:
                team = teams.get_team(tid)
                if team:
                    effective["connections"].extend(team.allowed_connections or [])
                    effective["tables"].extend(team.allowed_tables or [])
                    effective["dashboards"].extend(team.allowed_dashboards or [])

        # 3b. Merge Application-derived Scopes (Application-centric ownership)
        # Membership comes from `user.assigned_application_ids` (primary) and can be extended later.
        app_ids: list[str] = []
        if hasattr(user, "assigned_application_ids") and user.assigned_application_ids:
            app_ids = [a for a in (user.assigned_application_ids or []) if a and str(a).strip()]
        else:
            # Cache empty list too to avoid repeated attribute checks in list operations
            app_ids = []

        if app_ids:
            ckey_apps = f"apps:{user.user_id}"
            cached_apps = _get_rbac_cache(_APP_MEMBERSHIP_CACHE, ckey_apps)
            if cached_apps is None:
                _set_rbac_cache(_APP_MEMBERSHIP_CACHE, ckey_apps, app_ids)
            else:
                app_ids = cached_apps

            from app.core.container import get_app_repository
            from app.services.dashboard_lineage_service import DashboardLineageService

            apps = get_app_repository()
            lineage = DashboardLineageService()
            for app_id in app_ids:
                app = apps.get_app(app_id)
                if not app:
                    continue

                root_cid = (getattr(app, "connection_id", None) or "").strip()
                if root_cid:
                    effective["connections"].append(root_cid)

                # Tables: allow direct table name plus connection-qualified patterns to match `table_allowed` candidates.
                for ref in app.table_refs or []:
                    tname = (ref.table_name or "").strip()
                    if not tname:
                        continue
                    if ref.connection_id:
                        cid = ref.connection_id.strip()
                        if cid:
                            effective["connections"].append(cid)
                            if ref.datasource:
                                effective["connections"].append(
                                    f"{(ref.datasource or '').strip().lower()}:{cid}"
                                )
                    effective["tables"].append(tname)
                    if ref.connection_id:
                        effective["tables"].append(f"{ref.connection_id}:{tname}")
                        if ref.datasource:
                            effective["tables"].append(f"{ref.datasource}:{ref.connection_id}:{tname}")

                    # Dashboards impacted by those tables via dashboard_lineage cache.
                    try:
                        lin = lineage.get_lineage_for_table(tname) or {}
                        for d in (lin.get("dashboards") or []):
                            did = d.get("id")
                            title = d.get("title")
                            if title:
                                effective["dashboards"].append(f"dashboard:{title}")
                            if did:
                                effective["dashboards"].append(f"dashboard:{did}")
                    except Exception:
                        # RBAC must never fail closed due to lineage cache hiccups; table scopes remain authoritative.
                        pass

        # 4. Merge Granted Scopes (Temporary/Request-based)
        from app.core.container import get_access_repository

        active_grants = get_access_repository().list_active_grants_for_user(user.user_id)
        for g in active_grants:
            if g.scope.connection_id:
                effective["connections"].append(g.scope.connection_id)
            effective["connections"].extend(g.scope.datasources or [])
            effective["tables"].extend(g.scope.tables or [])
            effective["dashboards"].extend(g.scope.dashboards or [])

        # 3c. Infer connection IDs from table scope tokens (e.g. "databricks:connId:catalog.schema.table")
        for pat in list(effective["tables"]):
            p = (pat or "").strip()
            if not p or p == "*":
                continue
            parts = p.split(":")
            if len(parts) >= 3:
                ds0, cid0 = parts[0].strip(), parts[1].strip()
                if cid0 and cid0 != "*":
                    effective["connections"].append(cid0)
                    if ds0:
                        effective["connections"].append(f"{ds0.lower()}:{cid0}")

        # 3d. Two-segment scope: "snowflake:connectionUuid" (table list may be managed elsewhere)
        _known_ds = ("databricks", "snowflake", "bigquery")
        for pat in list(effective["tables"]):
            p = (pat or "").strip()
            if not p or p == "*":
                continue
            parts = p.split(":")
            if len(parts) == 2:
                ds0, cid0 = parts[0].strip().lower(), parts[1].strip()
                if ds0 in _known_ds and cid0 and "*" not in cid0:
                    effective["connections"].append(cid0)
                    effective["connections"].append(f"{ds0}:{cid0}")

        # 5. Deduplicate
        for k in effective:
            effective[k] = list(set(effective[k]))

        _set_rbac_cache(_EFFECTIVE_SCOPE_CACHE, ckey, effective)
        return effective

    @staticmethod
    def get_allowed_connections(user: User) -> list[str] | None:
        """
        Returns a flat list of connection_ids allowed for this user.
        Returns None if user has Super Admin or wildcard '*' access (allow all).
        """
        if RbacScopeService.is_super_admin(user):
            return None
        
        scopes = RbacScopeService.get_effective_scopes(user)
        conns = scopes["connections"]
        if RbacScopeService._has_wildcard(conns):
            return None
            
        # If specific list exists, return it
        # Entries might be "datasource:id" or just "id"
        cleaned_ids = []
        for entry in conns:
            if ":" in entry:
                _, cid = [x.strip() for x in entry.split(":", 1)]
                if cid and "*" not in cid:
                    cleaned_ids.append(cid)
            elif "*" not in entry:
                cleaned_ids.append(entry.strip())
        
        # If no specific IDs found but allowed_datasources exists, we might need to resolve
        # but for now, we'll return the specific IDs if they exist.
        return cleaned_ids if cleaned_ids else []

    @staticmethod
    def application_visible_to_user(user: User, app: Any) -> bool:
        """
        Whether the user may list or open this application.

        True if the user is an app owner/member, has the app in assigned_application_ids,
        belongs to the owning team, or has table-level access to at least one app table_ref.

        Not based on connection_id alone (that would expose every app on a shared connection).
        """
        if RbacScopeService.is_super_admin(user):
            return True

        uid = (user.user_id or "").strip()
        aid = str(getattr(app, "app_id", "") or "").strip()
        if aid and aid in (user.assigned_application_ids or []):
            return True

        owners = set(getattr(app, "application_owner_ids", None) or [])
        members = set(getattr(app, "application_member_ids", None) or [])
        if uid and (uid in owners or uid in members):
            return True

        team_owner_id = getattr(app, "team_owner_id", None)
        if team_owner_id and team_owner_id in (user.team_ids or []):
            return True

        from app.services.platform.store_factory import get_connections_store

        conn_store = get_connections_store()
        for ref in getattr(app, "table_refs", None) or []:
            ds = (getattr(ref, "datasource", None) or "").strip()
            cid = (getattr(ref, "connection_id", None) or "").strip()
            tname = (getattr(ref, "table_name", None) or "").strip()
            if not ds or not tname:
                continue
            cname = None
            if cid:
                for dkey in ("databricks", "snowflake", "bigquery", ds.lower()):
                    candidate = conn_store.get_connection(dkey, cid)
                    if candidate:
                        cname = (candidate.get("connection_name") or "").strip() or None
                        break
            if RbacScopeService.table_allowed(user, ds, cid or None, cname, tname):
                return True

        return False

    @staticmethod
    def _merge_scope_string_into_catalog_hints(
        raw: str,
        ds_l: str,
        cid_l: str,
        cnm_l: str,
        catalogs: set[str],
        schema_keys: set[str],
    ) -> None:
        """Parse one scope token (from tables or datasources) for catalog/schema discovery."""
        p = (raw or "").strip()
        if not p or p == "*":
            return
        segs = [s.strip() for s in p.split(":")]
        tail: str | None = None
        if len(segs) >= 3 and segs[0].lower() == ds_l:
            mid = segs[1].lower()
            if mid != cid_l and not (cnm_l and mid == cnm_l):
                return
            if len(segs) >= 5 and "." not in (segs[2] or ""):
                cat = (segs[2] or "").strip()
                sch = (segs[3] or "").strip()
                if cat and cat != "*":
                    catalogs.add(cat)
                if cat and sch and sch != "*":
                    schema_keys.add(f"{cat}.{sch}")
                return
            tail = ":".join(segs[2:])
        elif len(segs) >= 2 and segs[0].lower() == cid_l:
            tail = ":".join(segs[1:])
        else:
            tail = None
        if not tail or tail == "*":
            return
        if "*" in tail:
            tail = tail.split("*", 1)[0].rstrip(".")
        if not tail:
            return
        parts_dot = [x for x in tail.split(".") if x]
        if len(parts_dot) >= 3:
            catalogs.add(parts_dot[0])
            schema_keys.add(f"{parts_dot[0]}.{parts_dot[1]}")
        elif len(parts_dot) == 2:
            schema_keys.add(parts_dot[0])

    @staticmethod
    def user_derived_assets_from_table_scope_for_connection(
        user: User,
        datasource: str,
        connection_id: str,
        connection_name: str | None,
    ) -> tuple[set[str], set[str]]:
        """
        Catalog / schema hints from the user's effective table tokens for this connection.

        Used to widen integration ``visible-tables`` discovery when the connection's
        ``allowed_databases`` / ``allowed_schemas`` only cover app assets but the user
        also has direct table grants (e.g. ``workspace.live_data.ott_movies``).

        Also reads ``allowed_datasources``-stored wizard paths (same strings as table grants).
        """
        catalogs: set[str] = set()
        schema_keys: set[str] = set()
        ds_l = (datasource or "").strip().lower()
        cid_l = (connection_id or "").strip().lower()
        cnm_l = (connection_name or "").strip().lower()

        scopes = RbacScopeService.get_effective_scopes(user)
        for raw in scopes.get("tables") or []:
            RbacScopeService._merge_scope_string_into_catalog_hints(
                raw, ds_l, cid_l, cnm_l, catalogs, schema_keys
            )
        for raw in scopes.get("datasources") or []:
            RbacScopeService._merge_scope_string_into_catalog_hints(
                raw, ds_l, cid_l, cnm_l, catalogs, schema_keys
            )

        return catalogs, schema_keys

    @staticmethod
    def connection_allowed_from_datasources(
        user: User,
        datasource: str,
        connection_id: str | None,
        connection_name: str | None,
    ) -> bool:
        scopes = RbacScopeService.get_effective_scopes(user)
        for scope in scopes["datasources"]:
            if ":" not in scope:
                if scope.strip().lower() == datasource.lower():
                    return True
                continue
            parts = [p.strip() for p in scope.split(":")]
            if not parts or parts[0].lower() != datasource.lower():
                continue
            s_conn = parts[1] if len(parts) >= 2 else "*"
            if s_conn == "*":
                return True
            if connection_id and s_conn.lower() == connection_id.lower():
                return True
            if connection_name and s_conn.lower() == connection_name.strip().lower():
                return True
        return False

    @staticmethod
    def connection_allowed(
        user: User,
        datasource: str,
        connection_id: str | None,
        connection_name: str | None,
    ) -> bool:
        if RbacScopeService.is_super_admin(user):
            return True
        
        scopes = RbacScopeService.get_effective_scopes(user)
        conns = scopes["connections"]
        if RbacScopeService._has_wildcard(conns):
            return True
        if conns:
            cname = connection_name
            for entry in conns:
                if RbacScopeService._entry_matches_connection(
                    entry.strip(), datasource, connection_id, cname
                ):
                    return True
            return False
        return RbacScopeService.connection_allowed_from_datasources(
            user, datasource, connection_id, connection_name
        )

    @staticmethod
    def _entry_matches_connection(
        entry: str,
        datasource: str,
        connection_id: str | None,
        connection_name: str | None,
    ) -> bool:
        if entry == "*":
            return True
        e = entry
        if ":" in e:
            left, right = [x.strip() for x in e.split(":", 1)]
            if left.lower() != datasource.lower():
                return False
            e = right
        el = e.lower()
        if connection_id and (el == connection_id.lower() or fnmatch.fnmatch(connection_id.lower(), el)):
            return True
        if connection_name and (
            el == connection_name.strip().lower()
            or fnmatch.fnmatch(connection_name.strip().lower(), el)
        ):
            return True
        return False

    @staticmethod
    def table_allowed(
        user: User,
        datasource: str,
        connection_id: str | None,
        connection_name: str | None,
        table_name: str,
    ) -> bool:
        if RbacScopeService.is_super_admin(user):
            return True
        cname = connection_name
        if connection_id and not cname:
            cname = RbacScopeService._connection_name(datasource, connection_id)
        if not RbacScopeService.connection_allowed(user, datasource, connection_id, cname):
            return False

        scopes = RbacScopeService.get_effective_scopes(user)
        tables = scopes["tables"]
        if RbacScopeService._has_wildcard(tables):
            return True

        parts = table_name.split(".")
        catalog = parts[0] if len(parts) > 2 else None
        schema = parts[-2] if len(parts) > 1 else None
        table = parts[-1] if len(parts) > 0 else None

        def _authz_datasources(*, granular_only: bool = False) -> bool:
            ds_scopes = (
                [s for s in scopes["datasources"] if ":" in str(s)]
                if granular_only
                else scopes["datasources"]
            )
            return AuthzService.is_resource_allowed(
                ds_scopes,
                datasource,
                connection_id=connection_id,
                connection_name=cname,
                catalog=catalog,
                schema=schema,
                table=table,
            )

        if tables:
            candidates = [
                table_name,
                f"{cname}:{table_name}" if cname else None,
                f"{connection_id}:{table_name}" if connection_id else None,
                f"{datasource}:{connection_id}:{table_name}" if connection_id else None,
            ]
            for pat in tables:
                p = pat.strip()
                if p == "*":
                    return True
                for c in candidates:
                    if not c:
                        continue
                    if fnmatch.fnmatch(c.lower(), p.lower()):
                        return True
                if ":" in p:
                    if AuthzService.is_resource_allowed(
                        [p],
                        datasource,
                        connection_id=connection_id,
                        connection_name=cname,
                        catalog=catalog,
                        schema=schema,
                        table=table,
                    ):
                        return True
            # Wizard / admin UI store granular paths under allowed_datasources; application
            # inheritance may still populate allowed_tables — union only granular entries so
            # a bare platform token (e.g. "databricks") never bypasses explicit allowed_tables.
            if _authz_datasources(granular_only=True):
                return True
            return False

        return _authz_datasources()

    @staticmethod
    def dashboard_allowed(
        user: User,
        datasource: str,
        connection_id: str | None,
        dashboard_id: str,
    ) -> bool:
        if RbacScopeService.is_super_admin(user):
            return True
        cname = RbacScopeService._connection_name(datasource, connection_id)
        if not RbacScopeService.connection_allowed(user, datasource, connection_id, cname):
            return False
            
        scopes = RbacScopeService.get_effective_scopes(user)
        dash_scopes = scopes["dashboards"]
        if RbacScopeService._has_wildcard(dash_scopes):
            return True
        if not dash_scopes:
            return False
            
        key = dashboard_id.strip().lower()
        # Build candidates for matching
        candidates = {
            key,
            f"{datasource.lower()}:{key}",
        }
        if connection_id:
            candidates.add(f"{datasource.lower()}:{connection_id.lower()}:{key}")
        if cname:
            candidates.add(f"{datasource.lower()}:{cname.strip().lower()}:{key}")
            
        for scope in dash_scopes:
            pat = scope.strip().lower()
            if pat == "*":
                return True
            
            # Normalize pattern: strip optional "dashboard:" prefix
            if pat.startswith("dashboard:"):
                pat = pat[10:]
            
            # Exact match check
            if pat in candidates:
                return True
            
            # Wildcard match check
            for cand in candidates:
                if fnmatch.fnmatch(cand, pat):
                    return True
                    
        return False

    @staticmethod
    def dq_rule_mutation_allowed(current_user: User, rule_created_by: str | None) -> bool:
        """
        Whether the caller may modify (update, delete, toggle) a DQ or anomaly rule
        identified by ``created_by``. List/read visibility is table-scoped; this gate is
        owner- and role-based only.

        - SUPER_ADMIN: may mutate any rule.
        - ADMIN: own rules, rules created by supervised users, and legacy rules with no owner.
        - USER: only rules whose created_by matches this user (case-insensitive); legacy rules denied.
        """
        if RbacScopeService.is_super_admin(current_user):
            return True

        def _n(value: str | None) -> str:
            return (value or "").strip().lower()

        owner = _n(rule_created_by)
        me = _n(current_user.username)

        if current_user.role == UserRole.USER:
            if not owner:
                return False
            return owner == me

        if current_user.role == UserRole.ADMIN:
            if not owner:
                return True
            if owner == me:
                return True

            ckey = f"{current_user.org_id}:{current_user.username}"
            supervised = _get_rbac_cache(_SUPERVISED_USERS_CACHE, ckey)
            if supervised is None:
                from app.core.container import get_user_repository

                supervised = get_user_repository().get_usernames_supervised_by(
                    current_user.org_id, current_user.username
                )
                _set_rbac_cache(_SUPERVISED_USERS_CACHE, ckey, supervised)

            allowed = {_n(u) for u in supervised if u}
            allowed.add(me)
            return owner in allowed

        return False

    @staticmethod
    def dq_rule_visible_in_api_list(current_user: User, rule_created_by: str | None) -> bool:
        """Backward-compatible alias for :meth:`dq_rule_mutation_allowed` (mutations only)."""
        return RbacScopeService.dq_rule_mutation_allowed(current_user, rule_created_by)

    @staticmethod
    def require_table_access(
        user: User,
        datasource: str,
        table_name: str,
        connection_id: str | None = None,
    ) -> None:
        cname = RbacScopeService._connection_name(datasource, connection_id)
        if not RbacScopeService.table_allowed(
            user, datasource, connection_id, cname, table_name
        ):
            audit_service.log_access_denied(user, "TABLE", f"{datasource}:{table_name}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for this resource.",
            )

    @staticmethod
    def require_dashboard_access(
        user: User,
        datasource: str,
        connection_id: str | None,
        dashboard_id: str,
    ) -> None:
        if not RbacScopeService.dashboard_allowed(
            user, datasource, connection_id, dashboard_id
        ):
            audit_service.log_access_denied(user, "DASHBOARD", dashboard_id)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for this dashboard.",
            )
    @staticmethod
    def explain_access(user: User) -> dict[str, Any]:
        """
        Decomposes the user's access into its sources.
        Useful for transparency ("Why do I have access?").
        """
        explanation = {
            "user_id": user.user_id,
            "username": user.username,
            "role": user.role,
            "direct_scopes": {
                "connections": list(user.allowed_connections or []),
                "tables": list(user.allowed_tables or []),
                "dashboards": list(user.allowed_dashboards or [])
            },
            "team_scopes": [],
            "granted_scopes": []
        }

        # 1. Team Scopes
        if hasattr(user, "team_ids") and user.team_ids:
            from app.core.container import get_team_repository

            teams = get_team_repository()
            for tid in user.team_ids:
                team = teams.get_team(tid)
                if team:
                    explanation["team_scopes"].append({
                        "team_id": tid,
                        "team_name": team.name,
                        "connections": team.allowed_connections or [],
                        "tables": team.allowed_tables or [],
                        "dashboards": team.allowed_dashboards or []
                    })

        # 2. Granted Scopes
        from app.core.container import get_access_repository

        active_grants = get_access_repository().list_active_grants_for_user(user.user_id)
        for g in active_grants:
            explanation["granted_scopes"].append({
                "grant_id": g.grant_id,
                "granted_by": g.granted_by,
                "scope": g.scope.model_dump(),
                "expires_at": g.expires_at,
                "source_request_id": g.source_request_id
            })

        return explanation
