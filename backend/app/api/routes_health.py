from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.services.databricks.connect_session import get_connect_session_manager
from app.services.platform.readiness import check_readiness

router = APIRouter()


@router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "sentrixdq-backend",
        "powered_by": "Info Services (https://www.infoservices.com/)",
        "author": "Bijjam Rakesh Reddy",
    }


@router.get("/ready", tags=["health"])
def ready() -> JSONResponse:
    """Readiness probe for Databricks Apps and load balancers."""
    payload = check_readiness()
    status_code = 200 if payload.get("status") in {"ready", "degraded"} else 503
    if payload.get("status") == "not_ready":
        status_code = 503
    return JSONResponse(status_code=status_code, content=payload)


@router.get("/health/ge", tags=["health"])
def health_ge() -> dict[str, str | bool | None]:
    """Check Great Expectations version and whether PandasDataset/Validator APIs are available."""
    out: dict[str, str | bool | None] = {
        "ge_version": None,
        "pandas_dataset_available": False,
        "get_context_available": False,
        "sources_add_pandas_available": False,
    }
    try:
        import great_expectations as gx  # type: ignore
        out["ge_version"] = getattr(gx, "__version__", "unknown")
        out["get_context_available"] = callable(getattr(gx, "get_context", None))
    except ImportError as e:
        out["ge_version"] = f"ImportError: {e}"
        return out
    try:
        from great_expectations.dataset import PandasDataset  # type: ignore
        out["pandas_dataset_available"] = True
    except Exception:
        pass
    if not out["pandas_dataset_available"]:
        try:
            from great_expectations.core import PandasDataset  # type: ignore
            out["pandas_dataset_available"] = True
        except Exception:
            pass
    if out["get_context_available"]:
        try:
            try:
                context = gx.get_context(mode="ephemeral")
            except TypeError:
                context = gx.get_context()
            sources = getattr(context, "sources", None) or getattr(context, "data_sources", None)
            out["sources_add_pandas_available"] = sources is not None and callable(getattr(sources, "add_pandas", None))
        except Exception:
            pass
    return out


@router.get("/health/spark", tags=["health"])
def health_spark() -> dict[str, object]:
    """Spark execution readiness: feature flags, session cache, and Connect package."""
    settings = get_settings()
    manager = get_connect_session_manager()
    manager.cleanup_expired(settings=settings)

    connect_installed = False
    connect_error: str | None = None
    try:
        import databricks.connect  # type: ignore  # noqa: F401
        connect_installed = True
    except ImportError as exc:
        connect_error = str(exc)

    return {
        "status": "ok",
        "dq_spark_execution_enabled": bool(settings.dq_spark_execution_enabled),
        "dq_spark_auto_routing_enabled": bool(settings.dq_spark_auto_routing_enabled),
        "dq_spark_auto_routing_min_rules": int(settings.dq_spark_auto_routing_min_rules),
        "dq_spark_fallback_sql": bool(settings.dq_spark_fallback_sql),
        "dq_spark_session_ttl_seconds": int(settings.dq_spark_session_ttl_seconds),
        "dq_spark_session_retries": int(settings.dq_spark_session_retries),
        "allowlist_size": len(
            [p for p in str(settings.dq_spark_rule_allowlist or "").split(",") if p.strip()]
        ),
        "databricks_connect_installed": connect_installed,
        "databricks_connect_error": connect_error,
        "cached_session_count": manager.session_count(),
        "cached_sessions": manager.get_session_stats(),
    }
