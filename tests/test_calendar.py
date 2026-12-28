"""Tests for the calendar approval: nothing is written before a yes, and the file matches the plan."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from fastapi import HTTPException

from backend import api, calendar_file, db, planner, scheduler, service

START = datetime.combine(datetime.now().date() + timedelta(days=1), time(18))


@pytest.fixture
def oid(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "calendar.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    oid = service.create_objective("Paper", "sample paper", 7, 2.0)["id"]
    assert _pending(oid) is None
    while scheduler.step(oid):
        pass
    return oid


def _pending(oid):
    waiting = [
        a for a in service.get_state(oid)["approvals"]
        if a["kind"] == "change_calendar" and a["status"] == "pending"
    ]
    assert len(waiting) <= 1
    return waiting[0] if waiting else None


def _approve(oid, start=START):
    return service.decide_approval(_pending(oid)["id"], True, start_at=start)


def _events(text):
    text = text.replace("\r\n ", "")
    return [
        dict(line.split(":", 1) for line in block.split("\r\n") if ":" in line)
        for block in text.split("BEGIN:VEVENT\r\n")[1:]
    ]


def test_file_is_written_only_after_approval(oid):
    path = calendar_file.path_for(oid)
    ap = _pending(oid)
    assert ap and not path.exists() and service.get_state(oid)["calendar"] is None
    _approve(oid)
    events = _events(path.read_bytes().decode())
    assert len(events) == len(ap["details"]["sessions"]) == service.get_state(oid)["calendar"]["sessions"]
    assert events[0]["DTSTART"] == f"{START:%Y%m%dT%H%M%S}"
    assert len({e["UID"] for e in events}) == len(events)
    assert _pending(oid) is None
    assert "saved" in service.get_readiness_report(oid)["metrics"]["human_interventions"][0]["reason"]


def test_sessions_match_what_each_day_shows(oid):
    planned = _pending(oid)["details"]["sessions"]
    for day in range(7):
        shown = service.get_state(oid)["today"]
        assert [{"name": s["name"], "hours": s["hours"]} for s in planned if s["day"] == day] == shown
        service.complete_day(oid)


def test_rejecting_writes_nothing_and_does_not_ask_again(oid):
    service.decide_approval(_pending(oid)["id"], False)
    service.complete_day(oid)
    assert not calendar_file.path_for(oid).exists() and _pending(oid) is None


def test_asks_again_only_when_the_plan_changes(oid):
    _approve(oid)
    before = _events(calendar_file.path_for(oid).read_bytes().decode())
    service.complete_day(oid)
    assert _pending(oid) is None
    service.move_deadline(oid, 3)
    ap = _pending(oid)
    assert "Your plan changed" in ap["summary"] and "does not fit" in ap["summary"]
    assert ap["details"]["suggested_start"] == (START + timedelta(days=1)).isoformat()
    assert _events(calendar_file.path_for(oid).read_bytes().decode()) == before
    service.move_deadline(oid, 7)
    assert _pending(oid) is None


@pytest.mark.parametrize("start", [None, START - timedelta(days=3)])
def test_bad_start_leaves_the_request_open(oid, start):
    with pytest.raises(ValueError):
        _approve(oid, start)
    assert _pending(oid) and not calendar_file.path_for(oid).exists()


def test_failed_save_leaves_the_request_open(oid, monkeypatch):
    def full_disk(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(calendar_file, "save", full_disk)
    with pytest.raises(ValueError, match="disk full"):
        _approve(oid)
    assert _pending(oid)


def test_daily_hours_are_never_exceeded():
    concepts = [
        {"name": n, "hours": 5.0, "studied_hours": 0, "mastery": 0, "skipped": 0} for n in ("A", "B")
    ]
    sessions, unplaced = planner.plan_sessions(concepts, 1, 4, 2.0)
    assert [s["day"] for s in sessions] == [1, 2, 3, 3] and unplaced == 4.0
    assert [s["hours"] for s in sessions] == [2.0, 2.0, 1.0, 1.0]


def test_titles_cannot_break_the_file():
    name = "Réseaux, attention; \\ " + "é" * 60 + "\nEND:VCALENDAR"
    details = {"first_day": 0, "sessions": [{"day": 0, "name": name, "hours": 1.5}]}
    text = calendar_file.render({"id": 1, "created_at": 1.0, "title": "T"}, details, START, 1)
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert text.count("\r\nEND:VCALENDAR") == 1
    event = _events(text)[0]
    assert event["SUMMARY"].startswith("Study: Réseaux\\, attention\\; \\\\ é")
    assert event["DTEND"] == f"{START + timedelta(minutes=90):%Y%m%dT%H%M%S}"


def test_api_download(oid):
    with pytest.raises(HTTPException) as missing:
        api.get_calendar(oid)
    assert missing.value.status_code == 404
    ap_id = _pending(oid)["id"]
    with pytest.raises(HTTPException) as no_start:
        api.decide_approval(ap_id, api.ApprovalDecision(approved=True))
    assert no_start.value.status_code == 400
    body = api.ApprovalDecision.model_validate({"approved": True, "start_at": START.isoformat()})
    assert api.decide_approval(ap_id, body)["status"] == "approved"
    got = api.get_calendar(oid)
    assert got.media_type == "text/calendar" and got.filename == f"study_plan_{oid}.ics"
