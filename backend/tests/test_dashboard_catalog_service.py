"""Tests for dashboard catalog normalization."""

from __future__ import annotations

from app.services.dashboard.dashboard_catalog_service import _widget_rows_from_metadata


def test_widget_rows_extract_sql_and_tables():
    rows = _widget_rows_from_metadata(
        connection_id="conn-1",
        dashboard_id="dash-1",
        dashboard_title="Sales KPIs",
        dashboard_url="https://adb.example/sql/dashboardsv3/dash-1",
        raw_widgets=[
            {
                "widget_id": "w1",
                "title": "Revenue KPI",
                "type": "counter",
                "sql_queries": ["SELECT * FROM workspace.live_data.ott_movie_ratings"],
                "datasets": ["ds_ratings"],
            }
        ],
    )
    assert len(rows) == 1
    assert rows[0]["widget_title"] == "Revenue KPI"
    assert rows[0]["widget_type"] == "counter"
    assert "ott_movie_ratings" in rows[0]["sql_text"]
    assert "workspace.live_data.ott_movie_ratings" in rows[0]["tables_used"]
