"""
Dialect-aware safe rendering of Python scalars into SQL literal fragments (typed, quoted).
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Literal

Dialect = Literal["generic", "snowflake", "databricks", "bigquery"]


_BOOL_TRUE = frozenset(("true", "1", "yes", "y"))
_BOOL_FALSE = frozenset(("false", "0", "no", "n"))


def escape_sql_string_literal(value: str) -> str:
    """Standard SQL single-quote escaping (works for BigQuery / Snowflake / Databricks)."""
    return "'" + str(value).replace("'", "''") + "'"


def render_integer(value: int | str) -> str:
    s = str(value).strip()
    if not re.fullmatch(r"[+-]?\d+", s):
        raise ValueError(f"Not a safe integer literal: {value!r}")
    return s


def render_float(value: float | str) -> str:
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("Non-finite floats are not allowed in SQL literals.")
    if x == 0.0:
        return "0.0"
    r = repr(x)
    return r.upper() if "e" in r.lower() else r


def render_boolean(raw: bool | str, _dialect: Dialect) -> str:
    if isinstance(raw, bool):
        b = raw
    else:
        t = str(raw).strip().lower()
        if t in _BOOL_TRUE:
            b = True
        elif t in _BOOL_FALSE:
            b = False
        else:
            raise ValueError(f"Cannot coerce to boolean: {raw!r}")
    return "TRUE" if b else "FALSE"


def render_date(d: date, dialect: Dialect) -> str:
    inner = d.isoformat()
    if dialect == "bigquery":
        return f"DATE '{inner}'"
    return f"DATE '{inner}'"


def render_timestamp(dt: datetime, dialect: Dialect) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc)
    s = utc.strftime("%Y-%m-%d %H:%M:%S")
    if dialect == "bigquery":
        return f"TIMESTAMP '{s} UTC'"
    if dialect == "snowflake":
        return f"TIMESTAMP_NTZ '{s}'"
    return f"TIMESTAMP '{s}'"


def render_scalar(value: object, param_type: str, dialect: Dialect) -> str:
    """Render a resolved Python value as a SQL literal fragment."""
    pt = (param_type or "string").strip().lower()
    if pt == "string":
        return escape_sql_string_literal(str(value))
    if pt == "integer":
        return render_integer(int(value))  # type: ignore[arg-type]
    if pt == "float":
        return render_float(float(value))  # type: ignore[arg-type]
    if pt == "boolean":
        return render_boolean(value, dialect)  # type: ignore[arg-type]
    if pt == "date":
        if isinstance(value, datetime):
            return render_date(value.date(), dialect)
        if isinstance(value, date):
            return render_date(value, dialect)
        raise TypeError(f"Expected date-ish value for type date; got {type(value)}")
    if pt == "timestamp":
        if isinstance(value, datetime):
            return render_timestamp(value, dialect)
        if isinstance(value, date):
            return render_timestamp(datetime(value.year, value.month, value.day, tzinfo=timezone.utc), dialect)
        raise TypeError(f"Expected datetime for timestamp; got {type(value)}")
    raise ValueError(f"Unknown parameter type: {param_type!r}")
