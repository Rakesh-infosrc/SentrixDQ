# Databricks notebook source
# MAGIC %md
# MAGIC # Great Expectations × Spark 4.1.0 — Minimal POC
# MAGIC
# MAGIC Validates four core expectations against Unity Catalog table
# MAGIC `workspace.synthetic_data.user_video_stream_split_hb` using the **existing**
# MAGIC cluster Spark session (no Databricks Connect, no backend changes).
# MAGIC
# MAGIC | Expectation | Purpose |
# MAGIC |---|---|
# MAGIC | `expect_column_to_exist` | Schema / column presence |
# MAGIC | `expect_column_values_to_not_be_null` | Null check |
# MAGIC | `expect_column_values_to_be_unique` | Uniqueness |
# MAGIC | `expect_table_row_count_to_be_between` | Volume bounds |
# MAGIC
# MAGIC **Success criteria for this POC:** GE imports and each expectation **executes** on Spark 4.1.0
# MAGIC without runtime errors. Individual validation pass/fail on data is reported separately.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. Environment

# COMMAND ----------

import json
import sys
import traceback
from datetime import datetime, timezone

TABLE_FQN = "workspace.synthetic_data.user_video_stream_split_hb"

# Columns chosen from table config / synthetic_data conventions; overridden after schema scan.
COLUMN_EXIST = "TENANT"
COLUMN_NOT_NULL = "TENANT"
COLUMN_UNIQUE = "USER_ID"  # fallback if not in schema
ROW_COUNT_MIN = 1
ROW_COUNT_MAX = 1_000_000

spark_version = spark.version
python_version = sys.version.replace("\n", " ")

print("=== Spark / Python environment ===")
print(f"Spark version     : {spark_version}")
print(f"Python            : {python_version}")
print(f"Target table      : {TABLE_FQN}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Install Great Expectations
# MAGIC
# MAGIC DBR 18 / Spark 4.1 may not ship GE. Install the same range as the DQ backend
# MAGIC (`>=0.18.0,<3`) without letting pip downgrade the cluster PySpark.

# COMMAND ----------

# MAGIC %pip install --quiet "great-expectations>=0.18.0,<3" altair marshmallow mistune

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

import great_expectations as gx

ge_version = getattr(gx, "__version__", "unknown")
print(f"great_expectations: {ge_version}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. Load table and inspect schema

# COMMAND ----------

df = spark.table(TABLE_FQN)
row_count = df.count()
columns = [f.name for f in df.schema.fields]

print(f"Row count : {row_count:,}")
print(f"Columns   : {columns}")

if COLUMN_EXIST not in columns:
    COLUMN_EXIST = columns[0]
    print(f"Adjusted COLUMN_EXIST -> {COLUMN_EXIST!r}")

if COLUMN_NOT_NULL not in columns:
    COLUMN_NOT_NULL = columns[0]
    print(f"Adjusted COLUMN_NOT_NULL -> {COLUMN_NOT_NULL!r}")

if COLUMN_UNIQUE not in columns:
    # Prefer an *_ID column; otherwise first column (uniqueness may fail on data — that's OK).
    id_cols = [c for c in columns if c.upper().endswith("_ID") or c.upper() == "ID"]
    COLUMN_UNIQUE = id_cols[0] if id_cols else columns[0]
    print(f"Adjusted COLUMN_UNIQUE -> {COLUMN_UNIQUE!r}")

# Widen row-count bounds from observed count (+10% headroom).
ROW_COUNT_MIN = 1
ROW_COUNT_MAX = max(int(row_count * 1.1), row_count + 1)

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. Build GE Spark Validator (GE 1.18.1+)
# MAGIC
# MAGIC GE 1.18.1 requires an **ephemeral DataContext** before any `expect_*` call.
# MAGIC `Validator` without `data_context` raises `DataContextRequiredError`.
# MAGIC `persist=False` on the execution engine avoids `PERSIST TABLE` on serverless.

# COMMAND ----------

from great_expectations.core import ExpectationSuite
from great_expectations.core.batch import Batch
from great_expectations.validator.validator import Validator
from great_expectations.execution_engine import SparkDFExecutionEngine
from great_expectations.execution_engine.sparkdf_batch_data import SparkDFBatchData

context = gx.get_context(mode="ephemeral")

_ds_name = f"dq_spark_poc_{int(datetime.now(timezone.utc).timestamp())}"
_asset_name = "user_video_stream_split_hb"
_batch_def_name = "whole_dataframe"
_suite_name = "poc_suite"

batch_definition = (
    context.data_sources.add_spark(name=_ds_name)
    .add_dataframe_asset(name=_asset_name)
    .add_batch_definition_whole_dataframe(_batch_def_name)
)

ge_dataset = None
ge_batch = None
ge_api_path = None
_setup_errors: list[str] = []

# Path 1 (preferred): official GE 1.x validator from ephemeral context
try:
    ge_dataset = context.get_validator(
        batch_definition=batch_definition,
        batch_parameters={"dataframe": df},
        expectation_suite_name=_suite_name,
    )
    ge_api_path = "get_context(ephemeral) -> get_validator -> expect_*"
except Exception as exc:
    _setup_errors.append(f"get_validator: {exc!r}")

# Path 2: manual Validator with explicit data_context (user's approach + context fix)
if ge_dataset is None:
    try:
        execution_engine = SparkDFExecutionEngine(persist=False)
        batch_data = SparkDFBatchData(execution_engine=execution_engine, dataframe=df)
        batch = Batch(data=batch_data)
        ge_dataset = Validator(
            execution_engine=execution_engine,
            data_context=context,
            expectation_suite=ExpectationSuite(name=_suite_name),
            batches=[batch],
        )
        ge_api_path = "get_context(ephemeral) -> Validator(data_context=...) -> expect_*"
    except Exception as exc:
        _setup_errors.append(f"Validator+data_context: {exc!r}")

# Path 3: batch.validate fallback (still uses ephemeral context)
if ge_dataset is None:
    ge_batch = batch_definition.get_batch(batch_parameters={"dataframe": df})
    ge_api_path = "get_context(ephemeral) -> batch.validate(expect=...)"

if ge_dataset is None and ge_batch is None:
    raise RuntimeError(
        "Could not build GE Spark validator.\n" + "\n".join(_setup_errors)
    )

print(f"GE ready via {ge_api_path}")
if _setup_errors:
    print("Setup fallbacks:", _setup_errors)

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5. Run expectations

# COMMAND ----------

import great_expectations.expectations as gxe


def _expectation_class(name: str, **kwargs):
    """Map legacy expect_* names to GE 1.x Expectation classes (batch.validate fallback)."""
    mapping = {
        "expect_column_to_exist": gxe.ExpectColumnToExist,
        "expect_column_values_to_not_be_null": gxe.ExpectColumnValuesToNotBeNull,
        "expect_column_values_to_be_unique": gxe.ExpectColumnValuesToBeUnique,
        "expect_table_row_count_to_be_between": gxe.ExpectTableRowCountToBeBetween,
    }
    cls = mapping.get(name)
    if cls is None:
        raise ValueError(f"No GE 1.x expectation class mapped for {name!r}")
    return cls(**kwargs)


def _result_summary(result) -> dict:
    """Normalize GE validation result into a compact report row."""
    if isinstance(result, dict):
        success = bool(result.get("success"))
        meta = result.get("result") or {}
    else:
        success = bool(getattr(result, "success", False))
        meta = getattr(result, "result", None)
        if meta is None and hasattr(result, "to_json_dict"):
            try:
                meta = result.to_json_dict().get("result") or {}
            except Exception:
                meta = {}
        if not isinstance(meta, dict):
            meta = {}

    return {
        "validation_success": success,
        "observed_value": meta.get("observed_value"),
        "unexpected_count": meta.get("unexpected_count"),
        "element_count": meta.get("element_count"),
        "partial_unexpected_list": (meta.get("partial_unexpected_list") or [])[:5],
    }


def run_ge_expectation(name: str, **kwargs) -> dict:
    """Execute one GE expectation; distinguish runtime errors from validation failures."""
    started = datetime.now(timezone.utc).isoformat()
    try:
        if ge_dataset is not None:
            raw = getattr(ge_dataset, name)(**kwargs)
        else:
            raw = ge_batch.validate(expect=_expectation_class(name, **kwargs))

        if not isinstance(raw, dict):
            raw = {
                "success": bool(getattr(raw, "success", False)),
                "result": getattr(raw, "result", {}),
            }
        summary = _result_summary(raw)
        return {
            "expectation": name,
            "kwargs": kwargs,
            "ge_runtime_ok": True,
            "ge_runtime_error": None,
            **summary,
            "started_at": started,
        }
    except Exception as exc:
        return {
            "expectation": name,
            "kwargs": kwargs,
            "ge_runtime_ok": False,
            "ge_runtime_error": f"{type(exc).__name__}: {exc}",
            "validation_success": None,
            "traceback": traceback.format_exc(),
            "started_at": started,
        }

cases = [
    ("expect_column_to_exist", {"column": COLUMN_EXIST}),
    ("expect_column_values_to_not_be_null", {"column": COLUMN_NOT_NULL}),
    ("expect_column_values_to_be_unique", {"column": COLUMN_UNIQUE}),
    (
        "expect_table_row_count_to_be_between",
        {"min_value": ROW_COUNT_MIN, "max_value": ROW_COUNT_MAX},
    ),
]

results = [run_ge_expectation(name, **kwargs) for name, kwargs in cases]

for row in results:
    status = "RUNTIME_OK" if row["ge_runtime_ok"] else "RUNTIME_FAIL"
    val = row.get("validation_success")
    val_str = "PASS" if val is True else ("FAIL" if val is False else "N/A")
    print("-" * 72)
    print(f"{row['expectation']}")
    print(f"  kwargs              : {row['kwargs']}")
    print(f"  GE runtime          : {status}")
    print(f"  Validation result   : {val_str}")
    if row.get("observed_value") is not None:
        print(f"  observed_value      : {row['observed_value']}")
    if row.get("unexpected_count") is not None:
        print(f"  unexpected_count    : {row['unexpected_count']}")
    if row.get("element_count") is not None:
        print(f"  element_count       : {row['element_count']}")
    if row.get("ge_runtime_error"):
        print(f"  error               : {row['ge_runtime_error']}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 6. Verdict — Does GE work on Spark 4.1.0?

# COMMAND ----------

all_runtime_ok = all(r["ge_runtime_ok"] for r in results)
validation_passes = sum(1 for r in results if r.get("validation_success") is True)
validation_fails = sum(1 for r in results if r.get("validation_success") is False)
runtime_failures = [r for r in results if not r["ge_runtime_ok"]]

verdict = {
    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    "table": TABLE_FQN,
    "spark_version": spark_version,
    "great_expectations_version": ge_version,
    "ge_api_path": ge_api_path,
    "row_count": row_count,
    "columns": columns,
    "ge_spark_runtime_ok": all_runtime_ok,
    "expectations_runtime_ok": sum(1 for r in results if r["ge_runtime_ok"]),
    "expectations_runtime_failed": len(runtime_failures),
    "validation_pass": validation_passes,
    "validation_fail": validation_fails,
    "verdict": (
        "GE WORKS with Spark 4.1.0 — all four expectations executed without runtime errors."
        if all_runtime_ok
        else "GE BLOCKED on Spark 4.1.0 — one or more expectations failed at runtime (see errors above)."
    ),
    "results": results,
}

print("=" * 72)
print("GE × Spark 4.1.0 POC VERDICT")
print("=" * 72)
print(json.dumps({k: v for k, v in verdict.items() if k != "results"}, indent=2))
print()
print(verdict["verdict"])

if runtime_failures:
    print("\nRuntime failures:")
    for r in runtime_failures:
        print(f"  - {r['expectation']}: {r['ge_runtime_error']}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 7. Optional — persist verdict as a one-row Delta table
# MAGIC
# MAGIC Uncomment to write results to your catalog for audit history.

# COMMAND ----------

# from pyspark.sql import Row
#
# audit_df = spark.createDataFrame([Row(**{k: v for k, v in verdict.items() if k != "results"})])
# audit_df.write.mode("append").saveAsTable("workspace.synthetic_data.ge_spark41_poc_audit")
