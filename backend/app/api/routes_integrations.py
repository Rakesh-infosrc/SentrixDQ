from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.services.platform.store_factory import get_secret_store
from app.services.integrations.registry import get_connector, list_connectors
from app.core.dependencies import require_super_admin
from app.core.config import get_settings
from app.domain.auth_models import User, AuditLog
from app.core.container import get_user_repository


router = APIRouter(prefix="/integrations", tags=["integrations"])


class CredentialsPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    payload: dict[str, Any] = Field(default_factory=dict)


@router.get("/connectors")
def get_connectors(admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    return {"connectors": list_connectors()}


@router.get("/{connector}")
def get_integration(connector: str, admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    c = get_connector(connector)
    if not c:
        raise HTTPException(status_code=404, detail=f"Unsupported connector '{connector}'.")

    try:
        payload = get_secret_store().load_secret(connector)
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to load credentials.",
        )

    return {
        "connector": connector,
        "configured": isinstance(payload, dict),
        "credentials": c.mask(payload) if isinstance(payload, dict) else None,
    }


@router.post("/{connector}/save")
def save_integration(
    connector: str, 
    body: CredentialsPayload,
    admin: User = Depends(require_super_admin),
) -> dict[str, Any]:
    c = get_connector(connector)
    if not c:
        raise HTTPException(status_code=404, detail=f"Unsupported connector '{connector}'.")

    normalized = c.normalize(body.payload)

    # Preserve existing secret fields if the UI only sends masked placeholders / blanks.
    # Without this, saving from the UI would overwrite stored tokens/passwords.
    try:
        existing = get_secret_store().load_secret(connector)
    except Exception:
        existing = None

    if isinstance(existing, dict) and existing:
        try:
            existing_norm = c.normalize(existing)
        except Exception:
            existing_norm = existing

        merged: dict[str, Any] = dict(existing_norm)
        for k, v in normalized.items():
            merged[k] = v
        for k, v in normalized.items():
            if v in (None, "", "••••••••"):
                if k in existing_norm:
                    merged[k] = existing_norm[k]
        normalized = merged
    try:
        meta = get_secret_store().save_secret(connector, normalized)
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        error_msg = str(e)
        platform = get_settings().platform
        logger.exception("Failed to save credentials for %s on %s", connector, platform)
        
        # Provide more helpful error messages based on platform.
        if platform == "gcp":
             if "DefaultCredentialsError" in error_msg or "Could not automatically determine credentials" in error_msg:
                 detail = {
                        "message": "GCP Application Default Credentials (ADC) not found. Run 'gcloud auth application-default login'.",
                        "error": error_msg,
                    }
             elif "Forbidden" in error_msg or "PermissionDenied" in error_msg:
                 detail = {
                        "message": "GCP permissions insufficient for Secret Manager. Ensure your service account or role has 'roles/secretmanager.admin'.",
                        "error": error_msg,
                    }
             else:
                 detail = {"message": "Unable to save credentials to GCP Secret Manager.", "error": error_msg}
        else:
            detail = {"message": "Unable to save credentials.", "error": error_msg}

        raise HTTPException(status_code=500, detail=detail)

    # After saving, fetch the saved credentials from the active secret store to ensure consistency
    # and return masked credentials to the frontend
    try:
        saved_creds = get_secret_store().load_secret(connector)
        masked_creds = c.mask(saved_creds) if saved_creds else None
    except Exception:
        # Fallback to masking the normalized payload if fetch fails
        masked_creds = c.mask(normalized)

    get_user_repository().log_activity(
        AuditLog(
            username=admin.username,
            action="UPDATED",
            object_type="CONNECTION",
            object_id=connector,
            details=f"Super Admin updated credentials for {connector}",
        )
    )

    return {
        "status": "success",
        "message": f"{c.name} credentials saved.",
        "connector": connector,
        "credentials": masked_creds,
        "secret": meta,
    }


@router.post("/{connector}/test")
def test_integration(
    connector: str, 
    body: CredentialsPayload | None = None,
    admin: User = Depends(require_super_admin),
) -> dict[str, Any]:
    c = get_connector(connector)
    if not c:
        raise HTTPException(status_code=404, detail=f"Unsupported connector '{connector}'.")

    # Prefer explicit payload; otherwise use stored credentials.
    payload = (body.payload if body else None) or None
    if payload is None or payload == {}:
        try:
            payload = get_secret_store().load_secret(connector)
        except Exception:
            raise HTTPException(
                status_code=500,
                detail="Unable to load credentials.",
            )

    if not isinstance(payload, dict) or not payload:
        raise HTTPException(status_code=400, detail="No credentials provided or stored for this connector.")

    normalized = c.normalize(payload)
    result = c.test(normalized)

    # If test failed due to missing required fields and we have stored credentials,
    # try falling back to the active secret store (in case frontend sent incomplete payload)
    if result.status == "failed" and "Missing required field" in result.message:
        stored_payload = None
        try:
            stored_payload = get_secret_store().load_secret(connector)
        except Exception:
            pass  # Ignore errors when trying fallback
        
        # Only use fallback if stored credentials exist and are different from what we tried
        if stored_payload and isinstance(stored_payload, dict) and stored_payload != payload:
            normalized_stored = c.normalize(stored_payload)
            result = c.test(normalized_stored)

    return {
        "status": result.status,
        "message": result.message,
        "last_tested_ts": result.last_tested_ts,
    }

