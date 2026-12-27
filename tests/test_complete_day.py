"""Tests for "Mark today complete": the day's work leaves the plan and does not come back."""

from __future__ import annotations

import pytest

from backend import db, scheduler, service


@pytest.fixture
def plan(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "day.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    oid = service.create_objective("Paper", "sample paper", 7, 2.0)["id"]
    while scheduler.step(oid):
        pass
    return oid


def _names(items):
    return [i["name"] for i in items]


def test_todays_topics_do_not_come_back(plan):
    today = _names(service.get_state(plan)["today"])
    assert today
    result = service.complete_day(plan)
    state = service.get_state(plan)
    assert state["objective"]["current_day"] == 1 and _names(result["completed"]) == today
    assert state["today"] and not set(today) & set(_names(state["today"]))


def test_pressing_every_day_finishes_the_whole_plan(plan):
    # Includes topics longer than one study day, which used to be pushed back forever.
    for _ in range(7):
        service.complete_day(plan)
    state = service.get_state(plan)
    assert all(c["studied"] for c in state["concepts"])
    assert state["today"] == [] and state["objective"]["shortfall_hours"] == 0
    with pytest.raises(ValueError, match="deadline"):
        service.complete_day(plan)


def test_studied_topics_are_neither_missed_nor_mastered(plan):
    service.complete_day(plan)
    report = service.get_readiness_report(plan)
    assert report["overdue_concepts"] == []
    assert report["mastered_count"] == 0 and len(report["gaps"]) == 6
    assert service.get_state(plan)["concepts"][0]["quiz"]


def test_failed_quiz_brings_a_studied_topic_back_for_revision(plan):
    service.complete_day(plan)
    first = service.get_state(plan)["concepts"][0]
    wrong = [(q["answer"] + 1) % len(q["options"]) for q in first["quiz"]]
    service.submit_quiz(plan, first["name"], wrong)
    today = {i["name"]: i["hours"] for i in service.get_state(plan)["today"]}
    assert today[first["name"]] == 0.5


def test_needs_a_plan_first(plan):
    oid = service.create_objective("New", "text", 7, 2.0)["id"]
    with pytest.raises(ValueError, match="still being built"):
        service.complete_day(oid)
