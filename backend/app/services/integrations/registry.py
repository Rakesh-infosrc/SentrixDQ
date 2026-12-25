from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

from app.services.integrations.base import TestResult, mask_secrets
from app.services.integrations.databricks import normalize_databricks_payload, test_databricks
from app.services.integrations.lakehouse_connectors import (
    normalize_athena_payload,
    normalize_clickhouse_payload,
    normalize_postgresql_payload,
    test_athena,
    test_clickhouse,
    test_postgresql,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Connector:
    name: str
    normalize: Callable[[dict[str, Any]], dict[str, Any]]
    test: Callable[[dict[str, Any]], TestResult]

    def mask(self, payload: dict[str, Any] | None) -> dict[str, Any] | None:
        return mask_secrets(payload)


_CONNECTORS: dict[str, Connector] = {
    "databricks": Connector(name="Databricks", normalize=normalize_databricks_payload, test=test_databricks),
    "new_databricks": Connector(name="Databricks", normalize=normalize_databricks_payload, test=test_databricks),
    "aws_athena": Connector(name="AWS Athena / Glue", normalize=normalize_athena_payload, test=test_athena),
    "clickhouse": Connector(name="ClickHouse Cloud", normalize=normalize_clickhouse_payload, test=test_clickhouse),
    "postgresql": Connector(name="Aurora / RDS PostgreSQL", normalize=normalize_postgresql_payload, test=test_postgresql),
}


def get_connector(connector: str) -> Connector | None:
    logger.info("Getting connector: %s", connector)
    return _CONNECTORS.get(connector)


def is_integration_datasource(datasource: str) -> bool:
    from app.services.integrations.bi_tools import is_bi_datasource

    ds = (datasource or "").strip().lower()
    return get_connector(ds) is not None or is_bi_datasource(ds)


def list_connectors() -> list[str]:
    return sorted(_CONNECTORS.keys())
