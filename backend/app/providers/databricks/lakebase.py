from __future__ import annotations

"""
Databricks Lakebase (Serverless Postgres) Provider & Branch Manager.
Author: Bijjam Rakesh Reddy | Powered by Info Services (https://www.infoservices.com/)

Supports:
1. Databricks Apps runtime resource bindings (`ENDPOINT_NAME`, `PGHOST`, `PGDATABASE`,
   `PGUSER`, `PGPORT`, `PGSSLMODE`) with passwordless OAuth credential injection via
   `databricks-sdk` (`WorkspaceClient().postgres.generate_database_credential`).
2. Multi-branch copy-on-write isolation (`projects/<project>/branches/<branch>/endpoints/primary`)
   with per-branch connection pools and 50-minute OAuth credential rotation.
3. Idempotent DDL schema initialization (`sentrixdq` schema) and branch lifecycle controls.
"""

from contextlib import contextmanager
from dataclasses import dataclass
import logging
import os
import re
import threading
import time
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_BRANCH_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_ENDPOINT_PATH_RE = re.compile(
    r"^projects/([^/]+)/branches/([^/]+)/endpoints/([^/]+)$"
)

# Databricks Lakebase OAuth tokens expire after 60 minutes; refresh every 50 minutes.
_TOKEN_TTL_SECONDS = 50 * 60
_DEFAULT_BRANCH = "production"
_DEFAULT_ENDPOINT_ID = "primary"
_DEFAULT_DATABASE = "databricks_postgres"
_DEFAULT_PORT = 5432
_DEFAULT_SSLMODE = "require"


@dataclass(frozen=True)
class LakebaseEndpointParts:
    project_id: str
    branch_id: str
    endpoint_id: str = _DEFAULT_ENDPOINT_ID

    @property
    def project_name(self) -> str:
        return f"projects/{self.project_id}"

    @property
    def branch_name(self) -> str:
        return f"projects/{self.project_id}/branches/{self.branch_id}"

    @property
    def endpoint_name(self) -> str:
        return f"projects/{self.project_id}/branches/{self.branch_id}/endpoints/{self.endpoint_id}"


def validate_branch_slug(branch_id: str) -> str:
    cleaned = (branch_id or "").strip().lower()
    if not _BRANCH_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Invalid Lakebase branch slug {branch_id!r}. "
            "Use 1-63 lowercase alphanumeric characters or hyphens starting with alphanumeric."
        )
    return cleaned


def parse_endpoint_name(endpoint_name: str | None) -> LakebaseEndpointParts | None:
    raw = (endpoint_name or "").strip().lstrip("/")
    if not raw:
        return None
    m = _ENDPOINT_PATH_RE.match(raw)
    if not m:
        return None
    return LakebaseEndpointParts(
        project_id=m.group(1),
        branch_id=m.group(2),
        endpoint_id=m.group(3),
    )


def resolve_endpoint_name(
    branch: str | None = None,
    endpoint_name: str | None = None,
) -> str:
    """
    Resolve a full Lakebase Autoscaling endpoint resource path.

    Priority:
      1. Explicit `endpoint_name` arg or `ENDPOINT_NAME` env var (optionally overriding branch).
      2. `LAKEBASE_PROJECT` env var + `branch` (or `LAKEBASE_BRANCH` / `"production"`).
    """
    raw_ep = (endpoint_name or os.getenv("ENDPOINT_NAME") or "").strip()
    parts = parse_endpoint_name(raw_ep)
    if parts:
        if branch:
            target_branch = validate_branch_slug(branch)
            return LakebaseEndpointParts(
                project_id=parts.project_id,
                branch_id=target_branch,
                endpoint_id=parts.endpoint_id,
            ).endpoint_name
        return parts.endpoint_name

    project = (os.getenv("LAKEBASE_PROJECT") or "").strip()
    if project:
        target_branch = validate_branch_slug(
            branch or os.getenv("LAKEBASE_BRANCH") or _DEFAULT_BRANCH
        )
        return LakebaseEndpointParts(
            project_id=project,
            branch_id=target_branch,
            endpoint_id=_DEFAULT_ENDPOINT_ID,
        ).endpoint_name

    return raw_ep


def is_lakebase_configured() -> bool:
    """Return True when either Lakebase Autoscaling (`ENDPOINT_NAME` / `LAKEBASE_PROJECT`) or `PGHOST` is set."""
    return bool(
        (os.getenv("ENDPOINT_NAME") or "").strip()
        or (os.getenv("LAKEBASE_PROJECT") or "").strip()
        or (os.getenv("PGHOST") or "").strip()
    )


class _WorkspaceClientHolder:
    _lock = threading.Lock()
    _client: Any = None

    @classmethod
    def get(cls) -> Any:
        if cls._client is not None:
            return cls._client
        with cls._lock:
            if cls._client is None:
                from databricks.sdk import WorkspaceClient

                cls._client = WorkspaceClient()
            return cls._client


class _OAuthTokenCache:
    """Thread-safe 50-minute cache for Lakebase Postgres OAuth database credentials."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tokens: dict[str, tuple[str, float]] = {}
        self._hosts: dict[str, str] = {}
        self._default_user: str | None = None

    def get_token(self, endpoint: str, *, force_refresh: bool = False) -> str:
        static_pw = (os.getenv("PGPASSWORD") or "").strip()
        if static_pw:
            return static_pw

        if not endpoint:
            raise RuntimeError(
                "Lakebase ENDPOINT_NAME (or PGPASSWORD) is required to mint database credentials."
            )

        now = time.monotonic()
        with self._lock:
            cached = self._tokens.get(endpoint)
            if not force_refresh and cached and (now - cached[1]) < _TOKEN_TTL_SECONDS:
                return cached[0]

            w = _WorkspaceClientHolder.get()
            cred = w.postgres.generate_database_credential(endpoint=endpoint)
            token = getattr(cred, "token", None) or ""
            if not token:
                raise RuntimeError(
                    f"WorkspaceClient returned empty Lakebase credential for endpoint {endpoint!r}."
                )
            self._tokens[endpoint] = (token, time.monotonic())
            return token

    def get_host(self, endpoint: str) -> str:
        base_parts = parse_endpoint_name((os.getenv("ENDPOINT_NAME") or "").strip())
        req_parts = parse_endpoint_name(endpoint)
        env_host = (os.getenv("PGHOST") or "").strip()

        # Fast path when using the runtime-injected default endpoint host.
        if env_host and (
            not endpoint
            or not req_parts
            or (base_parts and base_parts.endpoint_name == req_parts.endpoint_name)
        ):
            return env_host

        with self._lock:
            if endpoint in self._hosts:
                return self._hosts[endpoint]
            if endpoint:
                w = _WorkspaceClientHolder.get()
                ep_obj = w.postgres.get_endpoint(name=endpoint)
                status = getattr(ep_obj, "status", None)
                hosts = getattr(status, "hosts", None) if status else None
                host = getattr(hosts, "host", None) if hosts else None
                if host:
                    self._hosts[endpoint] = host
                    return host
            if env_host:
                return env_host

        raise RuntimeError(
            f"Unable to resolve Lakebase Postgres host for endpoint {endpoint!r}. "
            "Set PGHOST or verify the Lakebase endpoint status."
        )

    def get_user(self) -> str:
        env_user = (os.getenv("PGUSER") or "").strip()
        if env_user:
            return env_user
        with self._lock:
            if self._default_user:
                return self._default_user
            w = _WorkspaceClientHolder.get()
            me = w.current_user.me()
            uname = getattr(me, "user_name", None) or getattr(me, "display_name", None) or ""
            if not uname:
                raise RuntimeError("Unable to determine Postgres user; set PGUSER.")
            self._default_user = uname
            return uname

    def invalidate(self, endpoint: str) -> None:
        with self._lock:
            self._tokens.pop(endpoint, None)
            self._hosts.pop(endpoint, None)


_token_cache = _OAuthTokenCache()


def _build_oauth_connection_cls() -> type[Any]:
    """Create a psycopg.Connection subclass bound to OAuth credential refresh."""
    import psycopg

    class LakebaseOAuthConnection(psycopg.Connection):
        lakebase_endpoint: str = ""

        @classmethod
        def connect(cls, conninfo: str = "", **kwargs: Any) -> Any:
            ep = kwargs.pop("lakebase_endpoint", cls.lakebase_endpoint) or resolve_endpoint_name()
            if not kwargs.get("password"):
                kwargs["password"] = _token_cache.get_token(ep)
            return super().connect(conninfo, **kwargs)

    return LakebaseOAuthConnection


class LakebasePoolManager:
    """Manages per-endpoint psycopg3 connection pools with automatic OAuth token refresh."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pools: dict[str, Any] = {}

    def get_pool(self, *, branch: str | None = None, endpoint_name: str | None = None) -> Any:
        endpoint = resolve_endpoint_name(branch=branch, endpoint_name=endpoint_name)
        cache_key = endpoint or "__pghost_default__"

        with self._lock:
            existing = self._pools.get(cache_key)
            if existing is not None:
                return existing

            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            base_conn_cls = _build_oauth_connection_cls()

            class EndpointOAuthConnection(base_conn_cls):
                lakebase_endpoint = endpoint

            host = _token_cache.get_host(endpoint)
            user = _token_cache.get_user()
            dbname = (os.getenv("PGDATABASE") or _DEFAULT_DATABASE).strip()
            port = int((os.getenv("PGPORT") or _DEFAULT_PORT))
            sslmode = (os.getenv("PGSSLMODE") or _DEFAULT_SSLMODE).strip()

            conninfo = (
                f"host={host} port={port} dbname={dbname} user={user} sslmode={sslmode}"
            )
            pool = ConnectionPool(
                conninfo=conninfo,
                connection_class=EndpointOAuthConnection,
                min_size=int(os.getenv("LAKEBASE_POOL_MIN_SIZE", "0")),
                max_size=int(os.getenv("LAKEBASE_POOL_MAX_SIZE", "10")),
                max_lifetime=_TOKEN_TTL_SECONDS,
                reconnect_timeout=30.0,
                kwargs={"row_factory": dict_row, "autocommit": False, "connect_timeout": 20},
                open=True,
            )
            self._pools[cache_key] = pool
            logger.info("Initialized Lakebase ConnectionPool for %s (host=%s)", cache_key, host)
            return pool

    def evict_pool(self, endpoint: str) -> None:
        with self._lock:
            pool = self._pools.pop(endpoint, None)
            _token_cache.invalidate(endpoint)
        if pool is not None:
            try:
                pool.close()
            except Exception as exc:
                logger.warning("Error closing Lakebase pool %s: %s", endpoint, exc)

    def close_all(self) -> None:
        with self._lock:
            items = list(self._pools.items())
            self._pools.clear()
        for key, pool in items:
            try:
                pool.close()
            except Exception as exc:
                logger.warning("Error closing Lakebase pool %s: %s", key, exc)


_pool_manager = LakebasePoolManager()
_initialized_branches_lock = threading.Lock()
_initialized_branches: set[str] = set()


def enable_endpoint(endpoint_name: str) -> bool:
    """Re-enable a disabled Lakebase compute endpoint using databricks-sdk."""
    if not endpoint_name:
        return False
    try:
        from databricks.sdk.service.postgres import Endpoint, EndpointSpec

        w = _WorkspaceClientHolder.get()
        op = w.postgres.update_endpoint(
            name=endpoint_name,
            update_mask="spec.disabled",
            endpoint=Endpoint(spec=EndpointSpec(disabled=False)),
        )
        if hasattr(op, "wait"):
            op.wait()
        _pool_manager.evict_pool(endpoint_name)
        logger.info("[lakebase] Re-enabled endpoint %s", endpoint_name)
        return True
    except Exception as exc:
        logger.warning("[lakebase] Failed to auto-enable endpoint %s: %s", endpoint_name, exc)
        return False


@contextmanager
def get_connection(
    *,
    branch: str | None = None,
    endpoint_name: str | None = None,
    timeout: float | None = None,
) -> Iterator[Any]:
    """Borrow a Lakebase Postgres connection (dict_row enabled), auto-enabling disabled endpoints."""
    ep = resolve_endpoint_name(branch=branch, endpoint_name=endpoint_name)
    try:
        pool = _pool_manager.get_pool(branch=branch, endpoint_name=endpoint_name)
        conn_ctx = pool.connection(timeout=timeout) if timeout is not None else pool.connection()
        with conn_ctx as conn:
            yield conn
            return
    except Exception as exc:
        if "endpoint has been disabled" in str(exc).lower() and enable_endpoint(ep):
            pool = _pool_manager.get_pool(branch=branch, endpoint_name=endpoint_name)
            conn_ctx = pool.connection(timeout=timeout) if timeout is not None else pool.connection()
            with conn_ctx as conn:
                yield conn
                return
        raise


def query_all(
    sql: str,
    params: Any = None,
    *,
    branch: str | None = None,
) -> list[dict[str, Any]]:
    with get_connection(branch=branch) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(r) for r in rows]


def query_one(
    sql: str,
    params: Any = None,
    *,
    branch: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any] | None:
    with get_connection(branch=branch, timeout=timeout) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None


def execute(
    sql: str,
    params: Any = None,
    *,
    branch: str | None = None,
) -> int:
    with get_connection(branch=branch) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rowcount = cur.rowcount
        conn.commit()
        return int(rowcount or 0)


_SCHEMA_DDL = """
CREATE SCHEMA IF NOT EXISTS sentrixdq;

CREATE TABLE IF NOT EXISTS sentrixdq.schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sentrixdq.connections (
    id TEXT PRIMARY KEY,
    datasource TEXT NOT NULL,
    connection_name TEXT NOT NULL,
    environment TEXT NOT NULL DEFAULT 'PROD',
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    test_status TEXT NOT NULL DEFAULT 'not_tested',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sentrixdq.table_configs (
    id TEXT PRIMARY KEY,
    environment TEXT NOT NULL,
    datasource TEXT NOT NULL,
    table_name TEXT NOT NULL,
    connection_id TEXT NOT NULL DEFAULT '',
    config_json JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (environment, datasource, table_name, connection_id)
);

CREATE INDEX IF NOT EXISTS idx_sentrixdq_table_configs_lookup
    ON sentrixdq.table_configs (environment, datasource, table_name);

CREATE TABLE IF NOT EXISTS sentrixdq.action_policies (
    action_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    action_type TEXT NOT NULL,
    datasource TEXT,
    table_name TEXT NOT NULL DEFAULT '*',
    condition TEXT NOT NULL,
    cooldown_minutes INTEGER NOT NULL DEFAULT 15,
    on_status_change_only BOOLEAN NOT NULL DEFAULT TRUE,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sentrixdq.action_events (
    event_id TEXT PRIMARY KEY,
    action_id TEXT NOT NULL,
    action_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sentrixdq_action_events_created
    ON sentrixdq.action_events (created_at DESC);

CREATE TABLE IF NOT EXISTS sentrixdq.branch_audit_log (
    audit_id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    source_branch TEXT NOT NULL,
    target_branch TEXT NOT NULL,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def init_schema(*, branch: str | None = None) -> None:
    """Idempotently bootstrap SentrixDQ OLTP schema inside Lakebase Postgres."""
    with get_connection(branch=branch) as conn:
        with conn.cursor() as cur:
            for statement in _SCHEMA_DDL.split(";"):
                statement = statement.strip()
                if statement:
                    cur.execute(statement)
            cur.execute(
                """
                INSERT INTO sentrixdq.schema_migrations (version)
                VALUES ('001_initial_sentrixdq_oltp')
                ON CONFLICT (version) DO NOTHING
                """
            )
        conn.commit()
    logger.info("Verified Lakebase schema sentrixdq (branch=%s)", branch or _DEFAULT_BRANCH)


def healthcheck(*, branch: str | None = None) -> dict[str, Any]:
    """Run a lightweight connectivity check against Lakebase Postgres and measure latency."""
    endpoint = resolve_endpoint_name(branch=branch)
    parts = parse_endpoint_name(endpoint)
    if not is_lakebase_configured():
        return {
            "status": "unconfigured",
            "endpoint_name": endpoint or None,
            "branch": parts.branch_id if parts else (branch or _DEFAULT_BRANCH),
        }

    t0 = time.perf_counter()
    try:
        row = query_one(
            "SELECT version() AS pg_version, current_database() AS db, NOW() AS server_time;",
            branch=branch,
            timeout=20.0,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "status": "ok",
            "endpoint_name": endpoint,
            "project_id": parts.project_id if parts else None,
            "branch": parts.branch_id if parts else (branch or _DEFAULT_BRANCH),
            "database": (row or {}).get("db"),
            "pg_version": (row or {}).get("pg_version"),
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        diag: dict[str, Any] = {}
        direct_err = str(exc)
        try:
            import psycopg

            host = _token_cache.get_host(endpoint)
            user = _token_cache.get_user()
            dbname = (os.getenv("PGDATABASE") or _DEFAULT_DATABASE).strip()
            port = int((os.getenv("PGPORT") or _DEFAULT_PORT))
            sslmode = (os.getenv("PGSSLMODE") or _DEFAULT_SSLMODE).strip()
            diag = {"host": host, "user": user, "database": dbname}
            tok = _token_cache.get_token(endpoint, force_refresh=True)
            with psycopg.connect(
                host=host,
                port=port,
                dbname=dbname,
                user=user,
                password=tok,
                sslmode=sslmode,
                connect_timeout=15,
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT version(), current_database();")
                    direct_row = cur.fetchone()
                    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return {
                        "status": "ok",
                        "endpoint_name": endpoint,
                        "project_id": parts.project_id if parts else None,
                        "branch": parts.branch_id if parts else (branch or _DEFAULT_BRANCH),
                        "database": direct_row[1] if direct_row else dbname,
                        "pg_version": direct_row[0] if direct_row else None,
                        "latency_ms": latency_ms,
                        "note": "Connected via direct fallback after pool timeout.",
                    }
        except Exception as diag_exc:
            direct_err = f"{type(diag_exc).__name__}: {diag_exc}"
            logger.warning("[lakebase] Healthcheck failed for %s (%s): %s", endpoint, diag, direct_err)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "status": "error",
            "endpoint_name": endpoint,
            "project_id": parts.project_id if parts else None,
            "branch": parts.branch_id if parts else (branch or _DEFAULT_BRANCH),
            **diag,
            "error": direct_err,
            "latency_ms": latency_ms,
        }


# ---------------------------------------------------------------------------
# Lakebase Copy-on-Write Branching API Wrappers (databricks-sdk w.postgres)
# ---------------------------------------------------------------------------


def _require_project_parts(project_name: str | None = None) -> LakebaseEndpointParts:
    endpoint = resolve_endpoint_name()
    parts = parse_endpoint_name(endpoint)
    if parts:
        return parts
    proj = (project_name or os.getenv("LAKEBASE_PROJECT") or "").strip()
    if not proj:
        raise RuntimeError(
            "LAKEBASE_PROJECT or ENDPOINT_NAME (projects/<project>/branches/<branch>/endpoints/<endpoint>) must be set."
        )
    return LakebaseEndpointParts(project_id=proj, branch_id=_DEFAULT_BRANCH)


def list_branches(*, project_name: str | None = None) -> list[dict[str, Any]]:
    """List branches for the configured Lakebase Autoscaling project."""
    parts = _require_project_parts(project_name)
    w = _WorkspaceClientHolder.get()
    branches = w.postgres.list_branches(parent=parts.project_name)
    items: list[dict[str, Any]] = []
    for b in branches:
        full_name = getattr(b, "name", "") or ""
        branch_id = full_name.rsplit("/", 1)[-1] if "/" in full_name else full_name
        spec = getattr(b, "spec", None)
        status = getattr(b, "status", None)
        items.append(
            {
                "name": full_name,
                "branch_id": branch_id,
                "is_default": bool(getattr(status, "default", False) or branch_id == _DEFAULT_BRANCH),
                "source_branch": getattr(spec, "source_branch", None),
                "current_state": str(getattr(status, "current_state", "") or "").split(".")[-1],
                "expire_time": str(getattr(status, "expire_time", "") or ""),
                "create_time": str(getattr(b, "create_time", "") or ""),
            }
        )
    return items


def create_branch(
    branch_id: str,
    *,
    source_branch: str = _DEFAULT_BRANCH,
    ttl_seconds: int | None = None,
    project_name: str | None = None,
) -> dict[str, Any]:
    """Create a copy-on-write Lakebase branch from `source_branch` with optional TTL."""
    clean_id = validate_branch_slug(branch_id)
    clean_source = validate_branch_slug(source_branch)
    parts = _require_project_parts(project_name)

    from databricks.sdk.service.postgres import Branch, BranchSpec
    from google.protobuf.duration_pb2 import Duration

    spec_kwargs: dict[str, Any] = {
        "source_branch": f"{parts.project_name}/branches/{clean_source}",
    }
    if ttl_seconds and ttl_seconds > 0:
        spec_kwargs["ttl"] = Duration(seconds=int(ttl_seconds))

    w = _WorkspaceClientHolder.get()
    op = w.postgres.create_branch(
        parent=parts.project_name,
        branch=Branch(spec=BranchSpec(**spec_kwargs)),
        branch_id=clean_id,
    )
    branch_obj = op.wait() if hasattr(op, "wait") else op
    target_endpoint = LakebaseEndpointParts(
        project_id=parts.project_id,
        branch_id=clean_id,
        endpoint_id=parts.endpoint_id,
    ).endpoint_name
    return {
        "name": getattr(branch_obj, "name", f"{parts.project_name}/branches/{clean_id}"),
        "branch_id": clean_id,
        "source_branch": clean_source,
        "endpoint_name": target_endpoint,
        "ttl_seconds": ttl_seconds,
    }


def delete_branch(branch_id: str, *, project_name: str | None = None) -> dict[str, Any]:
    """Delete a non-production Lakebase branch and close any pooled connections to it."""
    clean_id = validate_branch_slug(branch_id)
    if clean_id in (_DEFAULT_BRANCH, "main", "master"):
        raise ValueError(f"Refusing to delete protected Lakebase branch {clean_id!r}.")

    parts = _require_project_parts(project_name)
    target_branch = f"{parts.project_name}/branches/{clean_id}"
    target_endpoint = LakebaseEndpointParts(
        project_id=parts.project_id,
        branch_id=clean_id,
        endpoint_id=parts.endpoint_id,
    ).endpoint_name

    _pool_manager.evict_pool(target_endpoint)

    w = _WorkspaceClientHolder.get()
    op = w.postgres.delete_branch(name=target_branch)
    if hasattr(op, "wait"):
        op.wait()
    return {"deleted": True, "branch_id": clean_id, "name": target_branch}


def close_all_pools() -> None:
    """Shut down all cached Lakebase connection pools (for FastAPI lifespan shutdown)."""
    _pool_manager.close_all()


# ---------------------------------------------------------------------------
# Branch-Scoped OLTP Persistence, Diff & Promotion Helpers
# ---------------------------------------------------------------------------


def ensure_branch_schema(*, branch: str | None = None) -> str:
    """Ensure `sentrixdq` schema & tables exist on `branch` (cached per process)."""
    target_branch = validate_branch_slug(branch or _DEFAULT_BRANCH)
    with _initialized_branches_lock:
        if target_branch in _initialized_branches:
            return target_branch
    try:
        row = query_one(
            "SELECT to_regclass('sentrixdq.table_configs') AS tbl, "
            "to_regclass('sentrixdq.action_policies') AS pol, "
            "to_regclass('sentrixdq.branch_audit_log') AS aud;",
            branch=target_branch,
        )
        if row and row.get("tbl") and row.get("pol") and row.get("aud"):
            with _initialized_branches_lock:
                _initialized_branches.add(target_branch)
            return target_branch
    except Exception:
        pass
    init_schema(branch=target_branch)
    with _initialized_branches_lock:
        _initialized_branches.add(target_branch)
    return target_branch


def record_branch_audit(
    *,
    actor: str,
    action: str,
    source_branch: str,
    target_branch: str,
    details: dict[str, Any] | None = None,
    branch: str = _DEFAULT_BRANCH,
) -> str:
    """Write an audit record into `sentrixdq.branch_audit_log`."""
    import json
    from uuid import uuid4

    audit_id = f"lb-aud-{uuid4().hex[:12]}"
    ensure_branch_schema(branch=branch)
    execute(
        """
        INSERT INTO sentrixdq.branch_audit_log
            (audit_id, actor, action, source_branch, target_branch, details_json)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
        """,
        (
            audit_id,
            actor or "system",
            action,
            source_branch,
            target_branch,
            json.dumps(details or {}, default=str),
        ),
        branch=branch,
    )
    return audit_id


def list_branch_audit(*, limit: int = 50, branch: str = _DEFAULT_BRANCH) -> list[dict[str, Any]]:
    """Return recent branch lifecycle & promotion audit events."""
    ensure_branch_schema(branch=branch)
    rows = query_all(
        """
        SELECT audit_id, actor, action, source_branch, target_branch, details_json, created_at
        FROM sentrixdq.branch_audit_log
        ORDER BY created_at DESC
        LIMIT %s
        """,
        (max(1, min(int(limit), 200)),),
        branch=branch,
    )
    for r in rows:
        if r.get("created_at") is not None:
            r["created_at"] = r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])
    return rows


def get_branch_table_config(
    env: str,
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    *,
    branch: str = _DEFAULT_BRANCH,
) -> dict[str, Any] | None:
    """Load a table's DQ rule config JSON from the specified Lakebase branch."""
    ensure_branch_schema(branch=branch)
    conn_key = connection_id or ""
    row = query_one(
        """
        SELECT id, environment, datasource, table_name, connection_id, config_json, updated_at
        FROM sentrixdq.table_configs
        WHERE environment = %s AND datasource = %s AND table_name = %s AND connection_id = %s
        LIMIT 1
        """,
        (env, datasource.lower(), table_name, conn_key),
        branch=branch,
    )
    if not row and conn_key:
        row = query_one(
            """
            SELECT id, environment, datasource, table_name, connection_id, config_json, updated_at
            FROM sentrixdq.table_configs
            WHERE environment = %s AND datasource = %s AND table_name = %s
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (env, datasource.lower(), table_name),
            branch=branch,
        )
    return row


def upsert_branch_table_config(
    env: str,
    datasource: str,
    table_name: str,
    config_json: dict[str, Any],
    connection_id: str | None = None,
    *,
    branch: str = _DEFAULT_BRANCH,
) -> None:
    """Upsert a table's DQ rule config JSON into the specified Lakebase branch."""
    import json

    ensure_branch_schema(branch=branch)
    conn_key = connection_id or str(config_json.get("connection_id") or "")
    row_id = f"{env}:{datasource.lower()}:{table_name}:{conn_key}"
    execute(
        """
        INSERT INTO sentrixdq.table_configs
            (id, environment, datasource, table_name, connection_id, config_json, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, NOW())
        ON CONFLICT (environment, datasource, table_name, connection_id)
        DO UPDATE SET config_json = EXCLUDED.config_json, updated_at = NOW()
        """,
        (row_id, env, datasource.lower(), table_name, conn_key, json.dumps(config_json, default=str)),
        branch=branch,
    )


def list_branch_table_configs(env: str, *, branch: str = _DEFAULT_BRANCH) -> list[dict[str, Any]]:
    ensure_branch_schema(branch=branch)
    return query_all(
        """
        SELECT id, environment, datasource, table_name, connection_id, config_json, updated_at
        FROM sentrixdq.table_configs
        WHERE environment = %s
        ORDER BY table_name
        """,
        (env,),
        branch=branch,
    )


def list_branch_action_policies(*, branch: str = _DEFAULT_BRANCH, table_name: str | None = None) -> list[dict[str, Any]]:
    ensure_branch_schema(branch=branch)
    rows = query_all(
        """
        SELECT action_id, name, action_type, datasource, table_name, condition,
               cooldown_minutes, on_status_change_only, config_json, enabled, updated_at
        FROM sentrixdq.action_policies
        ORDER BY updated_at DESC
        """,
        branch=branch,
    )
    items: list[dict[str, Any]] = []
    for r in rows:
        cfg = dict(r.get("config_json") or {})
        cfg.setdefault("action_id", r["action_id"])
        cfg.setdefault("name", r["name"])
        cfg.setdefault("action_type", r["action_type"])
        cfg.setdefault("datasource", r.get("datasource"))
        cfg.setdefault("table_name", r.get("table_name") or "*")
        cfg.setdefault("condition", r["condition"])
        cfg.setdefault("cooldown_minutes", r["cooldown_minutes"])
        cfg.setdefault("on_status_change_only", r["on_status_change_only"])
        cfg.setdefault("enabled", r["enabled"])
        if table_name and cfg.get("table_name") not in (None, "*", table_name):
            continue
        items.append(cfg)
    return items


def upsert_branch_action_policy(action_dict: dict[str, Any], *, branch: str = _DEFAULT_BRANCH) -> None:
    import json

    ensure_branch_schema(branch=branch)
    execute(
        """
        INSERT INTO sentrixdq.action_policies
            (action_id, name, action_type, datasource, table_name, condition,
             cooldown_minutes, on_status_change_only, config_json, enabled, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, NOW())
        ON CONFLICT (action_id) DO UPDATE SET
            name = EXCLUDED.name,
            action_type = EXCLUDED.action_type,
            datasource = EXCLUDED.datasource,
            table_name = EXCLUDED.table_name,
            condition = EXCLUDED.condition,
            cooldown_minutes = EXCLUDED.cooldown_minutes,
            on_status_change_only = EXCLUDED.on_status_change_only,
            config_json = EXCLUDED.config_json,
            enabled = EXCLUDED.enabled,
            updated_at = NOW()
        """,
        (
            action_dict["action_id"],
            action_dict["name"],
            action_dict["action_type"],
            action_dict.get("datasource"),
            action_dict.get("table_name") or "*",
            action_dict.get("condition") or "failed_rules > 0",
            int(action_dict.get("cooldown_minutes") or 15),
            bool(action_dict.get("on_status_change_only", False)),
            json.dumps(action_dict, default=str),
            bool(action_dict.get("enabled", True)),
        ),
        branch=branch,
    )


def delete_branch_action_policy(action_id: str, *, branch: str = _DEFAULT_BRANCH) -> bool:
    ensure_branch_schema(branch=branch)
    count = execute(
        "DELETE FROM sentrixdq.action_policies WHERE action_id = %s",
        (action_id,),
        branch=branch,
    )
    return count > 0


def diff_branches(
    source_branch: str,
    target_branch: str = _DEFAULT_BRANCH,
    *,
    env: str = "PROD",
) -> dict[str, Any]:
    """Compare table rule configs and action policies between `source_branch` and `target_branch`."""
    src = validate_branch_slug(source_branch)
    tgt = validate_branch_slug(target_branch)

    src_tables = {(r["datasource"], r["table_name"], r["connection_id"]): r for r in list_branch_table_configs(env, branch=src)}
    tgt_tables = {(r["datasource"], r["table_name"], r["connection_id"]): r for r in list_branch_table_configs(env, branch=tgt)}

    table_diffs: list[dict[str, Any]] = []
    for key, s_row in src_tables.items():
        t_row = tgt_tables.get(key)
        s_rules = {r.get("rule_id"): r for r in (s_row.get("config_json") or {}).get("rules", []) if r.get("rule_id")}
        t_rules = {r.get("rule_id"): r for r in ((t_row or {}).get("config_json") or {}).get("rules", []) if r.get("rule_id")}

        added = [r for rid, r in s_rules.items() if rid not in t_rules]
        removed = [r for rid, r in t_rules.items() if rid not in s_rules]
        modified = [
            {"rule_id": rid, "before": t_rules[rid], "after": r}
            for rid, r in s_rules.items()
            if rid in t_rules and r != t_rules[rid]
        ]
        if added or removed or modified or t_row is None:
            table_diffs.append(
                {
                    "datasource": key[0],
                    "table_name": key[1],
                    "connection_id": key[2],
                    "change_type": "ADDED_TABLE" if t_row is None else "MODIFIED",
                    "added_rules": added,
                    "modified_rules": modified,
                    "removed_rules": removed,
                }
            )

    src_actions = {a["action_id"]: a for a in list_branch_action_policies(branch=src)}
    tgt_actions = {a["action_id"]: a for a in list_branch_action_policies(branch=tgt)}
    action_diffs: list[dict[str, Any]] = []
    for aid, s_act in src_actions.items():
        t_act = tgt_actions.get(aid)
        if t_act is None:
            action_diffs.append({"action_id": aid, "name": s_act.get("name"), "change_type": "ADDED", "after": s_act})
        elif s_act != t_act:
            action_diffs.append({"action_id": aid, "name": s_act.get("name"), "change_type": "MODIFIED", "before": t_act, "after": s_act})

    return {
        "source_branch": src,
        "target_branch": tgt,
        "has_changes": bool(table_diffs or action_diffs),
        "table_changes_count": len(table_diffs),
        "action_changes_count": len(action_diffs),
        "table_diffs": table_diffs,
        "action_diffs": action_diffs,
    }


def promote_branch(
    source_branch: str,
    target_branch: str = _DEFAULT_BRANCH,
    *,
    actor: str = "system",
    env: str = "PROD",
) -> dict[str, Any]:
    """Promote table rule configs and action policies from `source_branch` into `target_branch`."""
    src = validate_branch_slug(source_branch)
    tgt = validate_branch_slug(target_branch)
    if src == tgt:
        raise ValueError("Source and target branches must be different.")

    diff = diff_branches(src, tgt, env=env)
    src_tables = list_branch_table_configs(env, branch=src)
    src_actions = list_branch_action_policies(branch=src)

    promoted_tables = 0
    for row in src_tables:
        upsert_branch_table_config(
            env,
            row["datasource"],
            row["table_name"],
            row["config_json"],
            connection_id=row.get("connection_id"),
            branch=tgt,
        )
        promoted_tables += 1

    promoted_actions = 0
    for act in src_actions:
        upsert_branch_action_policy(act, branch=tgt)
        promoted_actions += 1

    audit_id = record_branch_audit(
        actor=actor,
        action="PROMOTE_BRANCH",
        source_branch=src,
        target_branch=tgt,
        details={
            "promoted_tables": promoted_tables,
            "promoted_actions": promoted_actions,
            "table_changes_count": diff["table_changes_count"],
            "action_changes_count": diff["action_changes_count"],
        },
        branch=tgt,
    )
    return {
        "promoted": True,
        "source_branch": src,
        "target_branch": tgt,
        "promoted_tables": promoted_tables,
        "promoted_actions": promoted_actions,
        "audit_id": audit_id,
    }
