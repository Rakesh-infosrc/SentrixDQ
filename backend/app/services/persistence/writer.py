"""Bulk persistence writer — single Delta stage at end of table execution."""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.domain.history_models import RuleRunHistoryEntry
from app.domain.schemas import TableRunResult
from app.services.persistence.metadata import persist_rule_metadata
from app.services.history_store import save_history_entry
from app.services.persistence.bundle import ExecutionBundle
from app.services.results.rule_results_store import RuleExecutionResult, save_rule_result

logger = logging.getLogger(__name__)


class PersistenceWriter:
    """Persists an :class:`ExecutionBundle` in one bulk stage (or inline fallback)."""

    def persist(self, bundle: ExecutionBundle) -> None:
        settings = get_settings()
        if not getattr(settings, "dq_bulk_persist_enabled", True):
            self._persist_inline(bundle)
            return

        platform = (settings.platform or "").lower()
        if platform == "databricks":
            self._persist_databricks_bulk(bundle)
            return

        self._persist_inline(bundle)

    def persist_deferred(
        self,
        bundle: ExecutionBundle,
        *,
        include_table_run: bool = True,
        include_metadata: bool = True,
    ) -> None:
        """Flush a deferred bundle (fast manual runs) after HTTP response."""
        settings = get_settings()
        if not getattr(settings, "dq_bulk_persist_enabled", True):
            self._persist_inline(bundle, include_table_run=include_table_run, include_metadata=include_metadata)
            return

        platform = (settings.platform or "").lower()
        if platform == "databricks":
            self._persist_databricks_bulk(
                bundle,
                include_table_run=include_table_run,
                include_metadata=include_metadata,
            )
            return

        self._persist_inline(bundle, include_table_run=include_table_run, include_metadata=include_metadata)

    def _persist_databricks_bulk(
        self,
        bundle: ExecutionBundle,
        *,
        include_table_run: bool = True,
        include_metadata: bool = True,
    ) -> None:
        from app.providers.databricks.results_repository import DatabricksResultsRepository

        info = bundle.execution_info
        repo = DatabricksResultsRepository.for_connection(
            info.connection_id,
            info.datasource,
            table_name=info.table_name,
        )

        exec_id = str(info.execution_id)
        logger.info(
            "[DQ_PERSIST] bulk persist start execution_id=%s table=%s rules=%d events=%d",
            exec_id,
            info.table_name,
            len(bundle.rule_execution_results),
            len(bundle.history_entries),
        )

        if bundle.rule_execution_results:
            repo.save_rule_results_bulk(bundle.rule_execution_results)
        if bundle.history_entries:
            repo.save_execution_events_bulk(bundle.history_entries)
        if bundle.failed_samples:
            repo.save_failed_samples_bulk(bundle.failed_samples)

        if include_metadata and bundle.rule_results:
            persist_rule_metadata(bundle.table_config, bundle.rule_results, info.execution_ts)

        if include_table_run and bundle.table_run is not None:
            self._write_table_run(bundle.table_run, bundle)

        if bundle.table_run is not None:
            bundle.table_run = bundle.table_run.model_copy(update={"bulk_persist_completed": True})

        logger.info(
            "[DQ_PERSIST] bulk persist complete execution_id=%s table=%s",
            exec_id,
            info.table_name,
        )

    def _write_table_run(self, result: TableRunResult, bundle: ExecutionBundle | None = None) -> None:
        from app.services.platform.store_factory import get_results_store

        run_result = result
        if not run_result.datasource:
            run_result = run_result.model_copy(update={"datasource": bundle_datasource(result)})
        lifecycle = getattr(bundle, "lifecycle_metadata", None) if bundle is not None else None
        get_results_store().write_table_run(run_result, lifecycle_metadata=lifecycle)

    def _persist_inline(
        self,
        bundle: ExecutionBundle,
        *,
        include_table_run: bool = True,
        include_metadata: bool = True,
    ) -> None:
        """Legacy per-row persistence (rollback path when bulk is disabled)."""
        for entry in bundle.history_entries:
            try:
                save_history_entry(entry)
            except Exception as exc:
                logger.warning("Inline history persist failed: %s", exc)

        for result in bundle.rule_execution_results:
            try:
                save_rule_result(result)
            except Exception as exc:
                logger.warning("Inline rule result persist failed: %s", exc)

        if bundle.failed_samples:
            self._persist_failed_samples_inline(bundle)

        if include_metadata and bundle.rule_results:
            persist_rule_metadata(bundle.table_config, bundle.rule_results, bundle.execution_info.execution_ts)

        if include_table_run and bundle.table_run is not None:
            self._write_table_run(bundle.table_run, bundle)
            bundle.table_run = bundle.table_run.model_copy(update={"bulk_persist_completed": True})

    def _persist_failed_samples_inline(self, bundle: ExecutionBundle) -> None:
        settings = get_settings()
        platform = (settings.platform or "").lower()
        if platform != "databricks":
            return
        from app.providers.databricks.results_repository import DatabricksResultsRepository

        info = bundle.execution_info
        repo = DatabricksResultsRepository.for_connection(
            info.connection_id,
            info.datasource,
            table_name=info.table_name,
        )
        for batch in bundle.failed_samples:
            try:
                repo.save_failed_samples(
                    batch.execution_id,
                    batch.rule_id,
                    batch.rows,
                    table_name=batch.table_name,
                    artifact_uri=batch.artifact_uri,
                )
            except Exception as exc:
                logger.warning("Inline failed samples persist failed: %s", exc)


def bundle_datasource(result: TableRunResult) -> str:
    return str(result.datasource or "databricks")


def flush_deferred_bundle(
    bundle: ExecutionBundle,
    *,
    include_table_run: bool = True,
    include_metadata: bool = True,
) -> None:
    """Entry point for fast-manual deferred flush."""
    PersistenceWriter().persist_deferred(
        bundle,
        include_table_run=include_table_run,
        include_metadata=include_metadata,
    )


def legacy_deferred_to_bundle(
    deferred: list[dict[str, Any]],
    *,
    table_config: Any,
    execution_request: Any,
    table_run: TableRunResult | None = None,
) -> ExecutionBundle:
    """Convert legacy deferred_persistence payloads into an ExecutionBundle."""
    from app.services.persistence.bundle import ExecutionInfo

    if table_run is None and deferred:
        first = deferred[0].get("result") or {}
        from uuid import UUID
        from datetime import datetime, timezone

        exec_ts = first.get("execution_ts")
        if isinstance(exec_ts, str):
            exec_ts = datetime.fromisoformat(exec_ts.replace("Z", "+00:00"))
        info = ExecutionInfo(
            execution_id=UUID(str(first.get("execution_id"))),
            execution_ts=exec_ts or datetime.now(timezone.utc),
            datasource=str(first.get("datasource") or "databricks"),
            table_name=str(first.get("table_name") or table_config.table_name),
            connection_id=first.get("connection_id") or table_config.connection_id,
            run_mode="manual",
            run_as="system",
        )
    elif table_run is not None:
        info = ExecutionInfo(
            execution_id=table_run.execution_id,
            execution_ts=table_run.execution_ts,
            datasource=str(table_run.datasource or "databricks"),
            table_name=table_run.table_name,
            connection_id=table_run.connection_id,
            run_mode="manual",
            run_as="system",
        )
    else:
        raise ValueError("Cannot build bundle from empty deferred list")

    bundle = ExecutionBundle(
        execution_info=info,
        table_config=table_config,
        execution_request=execution_request,
        table_run=table_run,
    )
    for item in deferred:
        try:
            hist = RuleRunHistoryEntry.model_validate(item["history"])
            bundle.history_entries.append(hist)
        except Exception:
            pass
        try:
            payload = item["result"]
            exec_ts = payload.get("execution_ts")
            if isinstance(exec_ts, str):
                from datetime import datetime

                exec_ts = datetime.fromisoformat(exec_ts.replace("Z", "+00:00"))
            bundle.rule_execution_results.append(
                RuleExecutionResult(
                    execution_id=payload["execution_id"],
                    datasource=payload["datasource"],
                    table_name=payload["table_name"],
                    connection_id=payload.get("connection_id"),
                    rule_id=payload["rule_id"],
                    expectation=payload["expectation"],
                    status=payload["status"],
                    expected_value=payload.get("expected_value"),
                    actual_value=payload.get("actual_value"),
                    unexpected_count=payload.get("unexpected_count"),
                    total_count=payload.get("total_count"),
                    execution_ts=exec_ts,
                    execution_duration_ms=payload.get("execution_duration_ms"),
                    sample_failed_rows_uri=payload.get("sample_failed_rows_uri"),
                    details_json=payload.get("details_json"),
                    explanation=payload.get("explanation"),
                )
            )
        except Exception:
            pass
    if table_run is not None:
        bundle.rule_results = list(table_run.rule_results or [])
    return bundle
