"""Table config metadata updates after a DQ run."""

from __future__ import annotations

import logging
from datetime import datetime

from app.domain.models import TableConfig
from app.domain.schemas import RuleResult

logger = logging.getLogger(__name__)


def persist_rule_metadata(
    cfg: TableConfig, results: list[RuleResult], execution_ts: datetime
) -> None:
    """Update rule last_run/last_status in the TableConfig store."""
    try:
        from app.services.config_store import load_table_config, save_table_config, update_rule_status

        updates = [
            {
                "rule_id": r.rule_id,
                "last_status": getattr(r.status, "value", str(r.status)),
                "last_run": execution_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "last_unexpected_count": r.unexpected_count,
                "last_total_count": r.total_count,
                "last_actual_value": r.actual_value,
                "explanation": r.explanation,
            }
            for r in results
        ]

        latest_cfg = load_table_config(cfg.datasource, cfg.table_name, connection_id=cfg.connection_id)
        if latest_cfg:
            new_cfg = update_rule_status(latest_cfg, updates)
            save_table_config(new_cfg)
        else:
            logger.warning("Could not persist metadata for %s: config not found.", cfg.table_name)
    except Exception as e:
        logger.warning("Failed to update rule metadata in table config: %s", e)
