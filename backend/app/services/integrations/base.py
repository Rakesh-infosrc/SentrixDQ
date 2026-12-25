from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


DEFAULT_CREDENTIALS_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "credentials.json.enc"
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def _get_fernet() -> Fernet:
    """
    Build Fernet instance from env var `CREDENTIALS_ENCRYPTION_KEY`.

    The key must be a urlsafe base64-encoded 32-byte key.
    """

    settings = get_settings()
    key = settings.credentials_encryption_key
    if not key:
        raise RuntimeError(
            "Missing CREDENTIALS_ENCRYPTION_KEY. Set it in the environment or .env."
        )
    return Fernet(key.encode("utf-8"))


def _read_encrypted_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_bytes()
    if not raw:
        return {}
    f = _get_fernet()
    try:
        decrypted = f.decrypt(raw)
    except InvalidToken as e:
        raise RuntimeError(
            f"Unable to decrypt credentials file at {path}. Check CREDENTIALS_ENCRYPTION_KEY."
        ) from e
    try:
        return json.loads(decrypted.decode("utf-8"))
    except Exception as e:
        raise RuntimeError(f"Credentials file at {path} is not valid JSON.") from e


def _write_encrypted_file(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    f = _get_fernet()
    plaintext = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encrypted = f.encrypt(plaintext)

    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(encrypted)
    os.replace(tmp, path)


def _sanitize_error_message(message: str, payload: Mapping[str, Any] | None) -> str:
    """
    Best-effort scrubbing: if an error string contains a secret value, redact it.
    """

    if not payload:
        return message
    redacted = message
    for k, v in payload.items():
        if not isinstance(v, str) or not v:
            continue
        if _is_secret_key(k):
            redacted = redacted.replace(v, "[REDACTED]")
    return redacted


def _is_secret_key(key: str) -> bool:
    k = key.lower()
    return any(
        s in k
        for s in (
            "password",
            "token",
            "secret",
            "private_key",
            "access_key",
            "secret_key",
            "client_secret",
            "session_token",
        )
    )


def mask_secrets(payload: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    out: dict[str, Any] = {}
    for k, v in payload.items():
        if isinstance(v, Mapping):
            out[k] = mask_secrets(v)  # type: ignore[arg-type]
        elif isinstance(v, list):
            out[k] = v
        elif isinstance(v, str) and _is_secret_key(k):
            out[k] = "••••••••"
        else:
            out[k] = v
    return out


@dataclass(frozen=True)
class TestResult:
    status: str  # success|failed
    message: str
    last_tested_ts: str


def load_credentials(connector: str, *, path: Path = DEFAULT_CREDENTIALS_PATH) -> dict[str, Any] | None:
    """
    Load decrypted credentials payload for connector, or None if not configured.
    """

    data = _read_encrypted_file(path)
    record = data.get(connector)
    if not isinstance(record, dict):
        return None
    payload = record.get("payload")
    return payload if isinstance(payload, dict) else None


def save_credentials(connector: str, payload: dict[str, Any], *, path: Path = DEFAULT_CREDENTIALS_PATH) -> None:
    """
    Save encrypted credentials payload for connector.
    """

    data = _read_encrypted_file(path)
    record = data.get(connector) if isinstance(data.get(connector), dict) else {}
    meta = record.get("meta") if isinstance(record.get("meta"), dict) else {}

    data[connector] = {
        "payload": payload,
        "meta": {
            **meta,
            "saved_ts": utc_now_iso(),
        },
    }
    _write_encrypted_file(path, data)


def load_record(connector: str, *, path: Path = DEFAULT_CREDENTIALS_PATH) -> dict[str, Any] | None:
    """
    Internal helper: returns full record {payload, meta} for a connector.
    """

    data = _read_encrypted_file(path)
    record = data.get(connector)
    return record if isinstance(record, dict) else None


def update_last_test(
    connector: str,
    *,
    status: str,
    message: str,
    last_tested_ts: str,
    path: Path = DEFAULT_CREDENTIALS_PATH,
) -> None:
    """
    Update last test metadata for a connector if it exists in storage.
    (We don't create new records on test unless credentials were already saved.)
    """

    data = _read_encrypted_file(path)
    record = data.get(connector)
    if not isinstance(record, dict):
        return
    meta = record.get("meta") if isinstance(record.get("meta"), dict) else {}

    meta.update(
        {
            "last_tested_ts": last_tested_ts,
            "last_test_status": status,
            "last_test_message": message,
        }
    )
    record["meta"] = meta
    data[connector] = record
    _write_encrypted_file(path, data)


def safe_failure(message: str, payload: Mapping[str, Any] | None = None) -> TestResult:
    ts = utc_now_iso()
    return TestResult(status="failed", message=_sanitize_error_message(message, payload), last_tested_ts=ts)

