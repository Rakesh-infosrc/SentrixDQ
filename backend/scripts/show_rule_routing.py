"""Print expected Spark vs SQL routing for user_session_summary rules."""
from __future__ import annotations

import json
from pathlib import Path

from app.core.config import get_settings
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.services.databricks.connect_session import get_connect_session_manager
from app.services.execution.rule_router import resolve_execution_route, resolve_table_spark_routing

TABLE = "workspace.synthetic_data.user_session_summary"


def main() -> None:
    cfg_path = Path(__file__).resolve().parents[1] / "data" / "databricks_table_configs.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cj = next(tc["config_json"] for tc in cfg["table_configs"] if tc["table_name"] == TABLE)
    conn = cj["connection_id"]
    table = TableConfig(
        table_name=cj["table_name"],
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.sql,
        connection_id=conn,
        rules=[],
    )
    settings = get_settings()
    rules_raw = cj["rules"]
    spark_avail = get_connect_session_manager().has_compute_config(conn)
    tr = resolve_table_spark_routing(
        datasource="databricks",
        rule_count=len(rules_raw),
        settings=settings,
        connection_id=conn,
        spark_compute_available=spark_avail,
    )
    print(f"Table: {TABLE}")
    print(f"Table config execution_engine: {cj.get('execution_engine')}")
    print(f"Spark routing active: {tr.spark_routing_active} ({tr.reason})")
    print(f"Spark compute available: {spark_avail}")
    print(f"DQ_SPARK_EXECUTION_ENABLED: {settings.dq_spark_execution_enabled}")
    print()
    spark = sql = 0
    for r in sorted(rules_raw, key=lambda x: x["rule_id"]):
        rule = RuleConfig(
            rule_id=r["rule_id"],
            expectation=r["expectation"],
            severity=Severity.MEDIUM,
            column=r.get("column"),
            columns=r.get("columns"),
            kwargs=r.get("kwargs") or {},
            meta=r.get("meta") or {},
        )
        route = resolve_execution_route(
            rule,
            table,
            settings=settings,
            spark_compute_available=spark_avail,
            table_spark_routing_active=tr.spark_routing_active,
        )
        if route.value == "spark":
            spark += 1
        else:
            sql += 1
        print(f"{r['rule_id']:6} {route.value:5}  {r['expectation']}")
    print()
    print(f"Planned routing: Spark={spark}, SQL-only={sql}")
    print("Note: Spark rules may fall back to SQL on error (DQ_SPARK_FALLBACK_SQL=true).")


if __name__ == "__main__":
    main()
