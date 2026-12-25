from app.services.dependency.service import _credentials_for_dependency_check, _dependency_credential_overrides


def test_dependency_overrides_composer_uri():
    overrides = _dependency_credential_overrides(
        {"composer_airflow_uri": "https://host.composer.googleusercontent.com/"}
    )
    assert overrides["composer_airflow_uri"] == "https://host.composer.googleusercontent.com"


def test_credentials_merge_prefers_schedule_uri(monkeypatch):
    def fake_load(_ds, _cid):
        return {"project_id": "poc", "service_account_json": "{}"}

    monkeypatch.setattr(
        "app.services.dependency.service._load_connection_credentials",
        fake_load,
    )
    merged = _credentials_for_dependency_check(
        "bigquery",
        "conn-1",
        {"composer_airflow_uri": "https://schedule-uri.composer.googleusercontent.com"},
    )
    assert merged is not None
    assert merged["project_id"] == "poc"
    assert merged["composer_airflow_uri"] == "https://schedule-uri.composer.googleusercontent.com"
