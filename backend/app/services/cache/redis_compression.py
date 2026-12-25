"""
Optional Redis payload compression (ASCII-safe for decode_responses=True clients).

Format: ``DSZ1:`` + base64(zlib(bytes)) or ``DSL1:`` + base64(lz4).
"""

from __future__ import annotations

import base64
import logging
import zlib
from typing import Final

from app.core.config import get_settings

logger = logging.getLogger(__name__)

PREFIX_ZLIB: Final = "DSZ1:"
PREFIX_LZ4: Final = "DSL1:"


def maybe_compress_payload(raw_json: str) -> tuple[str, int, str]:
    """
    Returns ``(stored_string, saved_bytes, algorithm_label)``.

    ``saved_bytes`` is 0 when compression is skipped.
    """
    settings = get_settings()
    if not settings.redis_compression:
        return raw_json, 0, "none"
    raw_b = raw_json.encode("utf-8")
    min_b = max(256, int(settings.redis_compression_min_bytes))
    if len(raw_b) < min_b:
        return raw_json, 0, "none"
    algo = (settings.redis_compression_algorithm or "zlib").strip().lower()
    try:
        if algo == "lz4":
            try:
                import lz4.frame  # type: ignore

                comp = lz4.frame.compress(raw_b)
                out = PREFIX_LZ4 + base64.b64encode(comp).decode("ascii")
            except Exception:
                comp = zlib.compress(raw_b, level=3)
                out = PREFIX_ZLIB + base64.b64encode(comp).decode("ascii")
                algo = "zlib"
        else:
            comp = zlib.compress(raw_b, level=3)
            out = PREFIX_ZLIB + base64.b64encode(comp).decode("ascii")
            algo = "zlib"
        saved = max(0, len(raw_b) - len(out.encode("utf-8")))
        if saved <= 0:
            return raw_json, 0, "none"
        return out, saved, algo
    except Exception as e:
        logger.debug("[redis_compression] compress skipped: %s", e)
        return raw_json, 0, "none"


def maybe_decompress_payload(stored: str) -> str:
    if not isinstance(stored, str):
        return str(stored)
    if stored.startswith(PREFIX_ZLIB):
        blob = base64.b64decode(stored[len(PREFIX_ZLIB) :].encode("ascii"), validate=True)
        return zlib.decompress(blob).decode("utf-8")
    if stored.startswith(PREFIX_LZ4):
        blob = base64.b64decode(stored[len(PREFIX_LZ4) :].encode("ascii"), validate=True)
        try:
            import lz4.frame  # type: ignore

            return lz4.frame.decompress(blob).decode("utf-8")
        except Exception:
            return zlib.decompress(blob).decode("utf-8")
    return stored
