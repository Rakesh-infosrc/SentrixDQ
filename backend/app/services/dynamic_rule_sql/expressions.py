"""
Allowlisted runtime expressions → concrete values (timezone-aware anchor date/time).

Warehouse output formatting lives in ``render_sql``; this module resolves to Python scalars only.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ParameterType = Literal["string", "integer", "float", "boolean", "date", "timestamp"]


def _utc(as_of: datetime) -> datetime:
    if as_of.tzinfo is None:
        return as_of.replace(tzinfo=timezone.utc)
    return as_of.astimezone(timezone.utc)


def local_wall_time(as_of: datetime, timezone_name: str) -> datetime:
    """Interpret ``as_of`` (UTC-aware) as local wall-clock in ``timezone_name``."""
    tz = ZoneInfo(timezone_name)
    return _utc(as_of).astimezone(tz)


_EXPR_CURRENT_DATE = re.compile(
    r"^\s*current_date(?:\s*([-+])\s*(\d+))?\s*$",
    re.IGNORECASE | re.UNICODE,
)
_EXPR_CURRENT_TS = re.compile(
    r"^\s*current_timestamp(?:\s*([-+])\s*(\d+)\s*([hd]))?\s*$",
    re.IGNORECASE | re.UNICODE,
)
_EXPR_CURRENT_MONTH = re.compile(r"^\s*current_month\s*$", re.IGNORECASE | re.UNICODE)
_EXPR_CURRENT_YEAR = re.compile(r"^\s*current_year\s*$", re.IGNORECASE | re.UNICODE)


class ExpressionResolutionError(ValueError):
    pass


def infer_parameter_type_from_expression(raw: str) -> ParameterType | None:
    """
    Declared SQL parameter type implied by an allowlisted expression token.

    Used when ``parameter_schema`` is missing or still defaults to ``string``.
    """
    text = str(raw).strip()
    if not text:
        return None
    if _EXPR_CURRENT_DATE.fullmatch(text):
        return "date"
    if _EXPR_CURRENT_TS.fullmatch(text):
        return "timestamp"
    if _EXPR_CURRENT_MONTH.fullmatch(text):
        return "date"
    if _EXPR_CURRENT_YEAR.fullmatch(text):
        return "integer"
    return None


_AI_CURRENT_DATE_OFFSET = re.compile(
    r"^\s*\$?\s*current_date\s*([-+])\s*(\d+)\s*days?\s*$",
    re.IGNORECASE | re.UNICODE,
)
_AI_CURRENT_DATE_PLAIN = re.compile(r"^\s*\$?\s*current_date\s*$", re.IGNORECASE | re.UNICODE)


def normalize_dynamic_parameter_token(raw: str) -> str:
    """
    Normalize AI/UI tokens (e.g. ``$CURRENT_DATE - 7 days``) to allowlisted expressions
    (e.g. ``current_date-7``) understood by ``try_resolve_dynamic_expression``.
    """
    text = str(raw).strip()
    if not text:
        return text
    m = _AI_CURRENT_DATE_OFFSET.fullmatch(text)
    if m:
        sign, n = m.group(1), m.group(2)
        return f"current_date-{n}" if sign == "-" else f"current_date+{n}"
    if _AI_CURRENT_DATE_PLAIN.fullmatch(text):
        return "current_date"
    return text


def resolve_dynamic_parameter_value(
    raw: Any,
    *,
    as_of: datetime,
    execution_timezone: str,
) -> Any:
    """Resolve a scalar rule parameter if it is an allowlisted dynamic expression."""
    if raw is None or not isinstance(raw, str):
        return raw
    token = normalize_dynamic_parameter_token(raw)
    resolved = try_resolve_dynamic_expression(
        token,
        as_of=as_of,
        execution_timezone=execution_timezone,
    )
    return resolved if resolved is not None else raw


def try_resolve_dynamic_expression(
    raw: str,
    *,
    as_of: datetime,
    execution_timezone: str,
) -> date | datetime | int | None:
    """
    If ``raw`` matches an allowlisted expression, returns resolved value.

    Calendar expressions (``current_date``, ``current_month``) use the **calendar** in
    ``execution_timezone`` anchored to ``as_of``.

    Timestamp expressions return **UTC-aware** datetimes suitable for TIMESTAMP literals.
    """
    text = str(raw).strip()
    if not text:
        return None
    local = local_wall_time(as_of, execution_timezone)

    m = _EXPR_CURRENT_DATE.fullmatch(text)
    if m:
        sign, num = m.group(1), m.group(2)
        d = local.date()
        if sign and num is not None:
            n = int(num)
            delta = timedelta(days=n) if sign == "+" else timedelta(days=-n)
            return d + delta
        return d

    m = _EXPR_CURRENT_TS.fullmatch(text)
    if m:
        utc_now = _utc(as_of)
        sign, num, unit = m.group(1), m.group(2), m.group(3)
        if sign is None and num is None:
            return utc_now
        assert num is not None and unit is not None
        n = int(num)
        delta: timedelta
        if unit.lower() == "h":
            delta = timedelta(hours=n) if sign == "+" else timedelta(hours=-n)
        else:
            delta = timedelta(days=n) if sign == "+" else timedelta(days=-n)
        return utc_now + delta

    if _EXPR_CURRENT_MONTH.fullmatch(text):
        return date(local.year, local.month, 1)

    if _EXPR_CURRENT_YEAR.fullmatch(text):
        return local.year

    return None


def validate_execution_timezone(timezone_name: str) -> str | None:
    """Return ``None`` if valid IANA TZ, otherwise an error description."""
    if not timezone_name or not timezone_name.strip():
        return "execution_timezone must be non-empty"
    tz = timezone_name.strip()
    try:
        ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        return f"Unknown IANA timezone: {tz!r}"
    except Exception:
        return f"Invalid timezone: {tz!r}"
    return None


def normalize_as_of_execution_time(as_of: datetime | None) -> datetime:
    """Default anchor: UTC now."""
    return as_of if as_of is not None else datetime.now(timezone.utc)


def list_supported_expressions_help() -> list[dict[str, str]]:
    return [
        {"token": "current_date", "resolves_to": "Local calendar date in execution_timezone"},
        {"token": "current_date+N / current_date-N", "resolves_to": "Add/subtract integer days"},
        {"token": "current_timestamp", "resolves_to": "UTC execution anchor time"},
        {"token": "current_timestamp+Nh / -Nh", "resolves_to": "Hour offset from anchor (UTC)"},
        {"token": "current_timestamp+Nd / -Nd", "resolves_to": "Day offset from anchor (UTC)"},
        {"token": "current_month", "resolves_to": "First day of anchor month (local TZ)"},
        {"token": "current_year", "resolves_to": "Integer anchor year (local TZ)"},
    ]
