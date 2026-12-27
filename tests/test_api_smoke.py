"""Smoke test for FastAPI routes and Pydantic request models."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from backend import api, db  # noqa: E402


def test_api_routes_and_objective_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "api_test.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()

    paths = {route.path for route in api.app.routes}
    for expected in (
        "/health",
        "/state",
        "/objectives",
        "/objectives/{objective_id}/quiz",
        "/objectives/{objective_id}/clock/advance",
        "/objectives/{objective_id}/day/complete",
        "/objectives/{objective_id}/deadline",
        "/objectives/{objective_id}/approvals",
        "/approvals/{approval_id}/decide",
        "/tasks/{task_id}/retry",
        "/scheduler/step",
        "/report",
        "/report.md",
    ):
        assert expected in paths
    assert "/debug/inject-failure" not in paths

    assert api.health() == {"status": "ok"}

    created = api.create_objective(
        api.ObjectiveCreate(title="API Test", paper_text="demo", deadline_day=7, hours_per_day=2.0)
    )
    oid = created["objective_id"]

    for _ in range(40):
        if not api.step_once(oid)["worked"]:
            break

    rep = api.get_report(oid)
    assert rep["metrics"]["autonomous_completion_rate"] == 1.0
    md = api.get_report_markdown(oid)
    assert "Readiness Summary" in md
    assert "PS09" not in md
