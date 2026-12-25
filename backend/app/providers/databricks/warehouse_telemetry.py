"""Thread-local SQL Warehouse telemetry for performance benchmarking."""

from __future__ import annotations

import threading
from contextvars import ContextVar, Token
from dataclasses import dataclass

_telemetry: ContextVar["_TelemetryState | None"] = ContextVar(
    "dq_warehouse_telemetry",
    default=None,
)


@dataclass
class _TelemetryState:
    connections_opened: int = 0
    statements_executed: int = 0
    writes_executed: int = 0


@dataclass(frozen=True)
class WarehouseTelemetrySnapshot:
    connections_opened: int = 0
    statements_executed: int = 0
    writes_executed: int = 0

    @property
    def connection_reuse_ratio(self) -> float:
        if self.connections_opened <= 0:
            return 0.0
        if self.statements_executed <= self.connections_opened:
            return 0.0
        return round(
            max(0.0, 1.0 - (self.connections_opened / max(self.statements_executed, 1))),
            4,
        )


_WRITE_PREFIXES = ("INSERT INTO", "DELETE FROM", "MERGE INTO", "UPDATE ")


def _is_write(statement: str) -> bool:
    upper = statement.strip().upper()
    return any(upper.startswith(p) for p in _WRITE_PREFIXES)


class WarehouseTelemetry:
    """Accumulates warehouse connection and statement counts (per context)."""

    _lock = threading.Lock()
    _global_connections_opened: int = 0
    _global_statements: int = 0

    @classmethod
    def reset(cls) -> Token:
        return _telemetry.set(_TelemetryState())

    @classmethod
    def reset_global(cls) -> None:
        with cls._lock:
            cls._global_connections_opened = 0
            cls._global_statements = 0

    @classmethod
    def restore(cls, token: Token) -> None:
        _telemetry.reset(token)

    @classmethod
    def record_connection_opened(cls) -> None:
        state = _telemetry.get()
        if state is not None:
            state.connections_opened += 1
        with cls._lock:
            cls._global_connections_opened += 1

    @classmethod
    def record_statement(cls, statement: str) -> None:
        state = _telemetry.get()
        if state is not None:
            state.statements_executed += 1
            if _is_write(statement):
                state.writes_executed += 1
        with cls._lock:
            cls._global_statements += 1

    @classmethod
    def snapshot(cls) -> WarehouseTelemetrySnapshot:
        state = _telemetry.get()
        if state is None:
            return WarehouseTelemetrySnapshot()
        return WarehouseTelemetrySnapshot(
            connections_opened=state.connections_opened,
            statements_executed=state.statements_executed,
            writes_executed=state.writes_executed,
        )

    @classmethod
    def global_snapshot(cls) -> WarehouseTelemetrySnapshot:
        with cls._lock:
            return WarehouseTelemetrySnapshot(
                connections_opened=cls._global_connections_opened,
                statements_executed=cls._global_statements,
            )
