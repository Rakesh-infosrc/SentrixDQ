from app.services.dependency.gcp_checker import _parse_dataflow_job_ref


def test_parse_job_id_only():
    out = _parse_dataflow_job_ref("2026-06-04_22_03_24-13512806224042113417", "my-proj", "us-central1")
    assert out == {
        "project_id": "my-proj",
        "location": "us-central1",
        "job_id": "2026-06-04_22_03_24-13512806224042113417",
    }


def test_parse_region_and_job_id():
    out = _parse_dataflow_job_ref("europe-west1/my-job", "my-proj", "us-central1")
    assert out["location"] == "europe-west1"
    assert out["job_id"] == "my-job"


def test_parse_full_resource_name():
    out = _parse_dataflow_job_ref(
        "projects/p1/locations/us-central1/jobs/job-abc",
        "ignored",
        "us-central1",
    )
    assert out == {
        "project_id": "p1",
        "location": "us-central1",
        "job_id": "job-abc",
    }
