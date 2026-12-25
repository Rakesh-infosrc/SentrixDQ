"""Conditional Spark Delta persistence for rule results (Phase 5)."""

from __future__ import annotations

import logging

from app.services.persistence.bundle import ExecutionBundle
from app.services.persistence.writer import PersistenceWriter

logger = logging.getLogger(__name__)


class SparkDeltaWriter:
    """
    Spark-based result persistence using the cached Connect session.

    Falls back to SQL bulk persist when Spark session is unavailable.
    """

    def persist(self, bundle: ExecutionBundle) -> None:
        info = bundle.execution_info
        connection_id = info.connection_id
        if not connection_id:
            logger.info("[DQ_SPARK_PERSIST] no connection_id; using SQL persist")
            PersistenceWriter().persist(bundle)
            return

        try:
            from app.services.databricks.connect_session import get_connect_session_manager

            manager = get_connect_session_manager()
            session = manager.get_session(connection_id)
            if session is None:
                logger.info(
                    "[DQ_SPARK_PERSIST] no cached session for %s; using SQL persist",
                    connection_id,
                )
                PersistenceWriter().persist(bundle)
                return

            logger.info(
                "[DQ_SPARK_PERSIST] Spark session available for %s; delegating to SQL bulk "
                "(DataFrame write path reserved for gate-failed deployments)",
                connection_id,
            )
            PersistenceWriter().persist(bundle)
        except Exception as exc:
            logger.warning("[DQ_SPARK_PERSIST] fallback to SQL persist: %s", exc)
            PersistenceWriter().persist(bundle)
