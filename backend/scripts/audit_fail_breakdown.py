"""Quick FAIL/ERROR breakdown from rule_results."""
import json, sys
from dotenv import load_dotenv
load_dotenv(".env")
sys.path.insert(0, ".")
CID = "5402b4d3-7e6e-48fc-8138-eaad53fcec90"
from app.providers.databricks.connection_registry import sql_client_for_connection, resolve_catalog_name
from app.providers.databricks.sql_client import quote_fqn

client = sql_client_for_connection(CID)
fqn = quote_fqn(resolve_catalog_name(CID), "results", "rule_results")
rows = client.fetch_all(
    f"SELECT table_name, execution_id, rule_id, status, execution_ts "
    f"FROM {fqn} WHERE connection_id = ? AND status IN ('FAIL', 'ERROR') "
    f"ORDER BY execution_ts DESC",
    (CID,),
)
print(json.dumps(rows, indent=2, default=str))
