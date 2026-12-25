from app.services.dependency.config import normalize_dependency_config, should_verify_external_dependency


def test_legacy_databricks_job_id():
    norm = normalize_dependency_config(
        {"job_enabled": True, "job_id": "12345"},
        table_datasource="databricks",
    )
    assert norm is not None
    assert norm["dependency_provider"] == "databricks"
    assert norm["dependency_type"] == "job"
    assert norm["dependency_identifier"] == "12345"
    assert norm["validation_window_hours"] == 24


def test_cloud_agnostic_gcp():
    norm = normalize_dependency_config(
        {
            "job_enabled": True,
            "dependency_provider": "gcp",
            "dependency_type": "composer_dag",
            "dependency_identifier": "daily_sales",
            "validation_window_hours": 48,
            "composer_airflow_uri": "https://abc-dot-us-central1.composer.googleusercontent.com/",
        },
        table_datasource="bigquery",
    )
    assert norm["validation_window_hours"] == 48
    assert norm["dependency_type"] == "composer_dag"
    assert norm["composer_airflow_uri"] == (
        "https://abc-dot-us-central1.composer.googleusercontent.com"
    )


def test_dataflow_region_preserved():
    norm = normalize_dependency_config(
        {
            "job_enabled": True,
            "dependency_type": "dataflow_job",
            "dependency_identifier": "us-central1/job-1",
            "dataflow_region": "europe-west1",
        },
        table_datasource="bigquery",
    )
    assert norm["dataflow_region"] == "europe-west1"


def test_job_disabled_returns_none():
    assert (
        normalize_dependency_config(
            {"job_enabled": False, "job_id": "x"},
            table_datasource="databricks",
        )
        is None
    )


def test_should_verify():
    assert should_verify_external_dependency(
        {"job_id": "1", "job_enabled": True},
        "snowflake",
    )
    assert not should_verify_external_dependency(
        {"job_id": "1", "job_enabled": False},
        "snowflake",
    )
