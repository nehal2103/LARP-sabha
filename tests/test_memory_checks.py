"""Tests that passed topics are checked again later, with new questions, and return if forgotten."""

from __future__ import annotations

import sqlite3

import pytest

from backend import db, llm, planner, scheduler, service

TOPIC = "Vectors and matrices"


@pytest.fixture
def oid(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "memory.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    oid = service.create_objective("Paper", "sample paper", 7, 2.0)["id"]
    _run(oid)
    return oid


def _run(oid):
    while scheduler.step(oid):
        db.execute("UPDATE tasks SET run_after=0 WHERE objective_id=?", (oid,))


def _topic(oid):
    return next(c for c in service.get_state(oid)["concepts"] if c["name"] == TOPIC)


def _answer(oid, memory_check=False, right=True):
    c = _topic(oid)
    quiz = c["check_quiz"]["questions"] if memory_check else c["quiz"]
    answers = [q["answer"] if right else (q["answer"] + 1) % len(q["options"]) for q in quiz]
    return service.submit_quiz(oid, TOPIC, answers, memory_check)


def _check_tasks(oid):
    return db.query("SELECT * FROM tasks WHERE objective_id=? AND kind='prepare_check' ORDER BY id", (oid,))


@pytest.mark.parametrize(
    "passes, passed_day, deadline, expected",
    [(1, 0, 30, 2), (2, 2, 30, 6), (3, 6, 30, 14), (9, 6, 30, 14), (2, 4, 7, 6), (1, 6, 7, None), (1, 5, 3, None)],
)
def test_check_day(passes, passed_day, deadline, expected):
    c = {"passes": passes, "passed_day": passed_day, "mastery": 1.0, "skipped": 0}
    assert planner.memory_check_day(c, deadline) == expected
    assert planner.memory_check_day({**c, "mastery": 0.3}, deadline) is None
    assert planner.memory_check_day({**c, "skipped": 1}, deadline) is None


def test_pass_prepares_new_questions_and_waits_for_the_day(oid):
    assert _answer(oid)["next_check_day"] == 2
    _run(oid)
    c = _topic(oid)
    assert c["check_quiz"]["verified"] and not c["check_due"]
    assert not {q["q"] for q in c["check_quiz"]["questions"]} & {q["q"] for q in c["quiz"]}
    with pytest.raises(ValueError, match="No memory check is due"):
        _answer(oid, memory_check=True)
    service.advance_clock(oid, 2)
    assert _topic(oid)["check_due"]


def test_remembering_widens_the_gap_and_prepares_another(oid):
    _answer(oid)
    _run(oid)
    service.advance_clock(oid, 2)
    result = _answer(oid, memory_check=True)
    assert result["passed"] and result["next_check_day"] == 6 and all(q["correct"] for q in result["review"])
    assert not _topic(oid)["check_due"] and _topic(oid)["check_quiz"] is None
    _run(oid)
    assert _topic(oid)["check_quiz"] and len(_check_tasks(oid)) == 2
    m = service.get_readiness_report(oid)["metrics"]
    assert (m["memory_checks_passed"], m["memory_checks_taken"]) == (1, 1)


def test_forgetting_returns_only_the_revision_to_the_plan(oid):
    _answer(oid)
    _run(oid)
    service.advance_clock(oid, 2)
    result = _answer(oid, memory_check=True, right=False)
    c = _topic(oid)
    assert not result["passed"] and not c["mastered"] and c["check_day"] is None
    assert planner.remaining_hours(c) == 0.5
    assert TOPIC in [t["name"] for t in service.get_state(oid)["today"]]
    report = service.format_report_markdown(service.get_readiness_report(oid))
    assert "**Memory Checks Passed:** 0 of 1" in report
    assert _answer(oid)["next_check_day"] == 4


def test_retaking_the_original_quiz_does_not_move_the_check(oid):
    _answer(oid)
    service.advance_clock(oid, 1)
    assert _answer(oid)["next_check_day"] == 2
    assert _topic(oid)["passes"] == 1


def test_check_follows_the_deadline(oid):
    _answer(oid)
    service.move_deadline(oid, 2)
    assert _topic(oid)["check_day"] == 1 and _check_tasks(oid)[0]["due_day"] == 1
    service.move_deadline(oid, 1)
    assert _topic(oid)["check_day"] is None and _check_tasks(oid)[0]["status"] == "skipped"
    service.move_deadline(oid, 7)
    _run(oid)
    assert _topic(oid)["check_day"] == 2 and _topic(oid)["check_quiz"]


def test_original_quiz_is_reused_when_new_questions_fail(oid, monkeypatch):
    def fail(*_args):
        raise llm.LLMError("outage")

    monkeypatch.setattr(llm, "generate_memory_check", fail)
    _answer(oid)
    _run(oid)
    c = _topic(oid)
    assert c["check_quiz"]["questions"] == c["quiz"]
    assert _check_tasks(oid)[0]["used_fallback"] == 1
    assert service.get_readiness_report(oid)["metrics"]["recovery_text"] == "0 of 1"


def test_unsupported_check_questions_are_never_asked(oid, monkeypatch):
    monkeypatch.setattr(llm, "verify_quiz_item", lambda *_: {"supported": False, "reason": "not in paper"})
    _answer(oid)
    _run(oid)
    assert _topic(oid)["check_quiz"]["questions"] == _topic(oid)["quiz"]


def test_interrupted_check_resumes(oid):
    _answer(oid)
    db.execute("UPDATE tasks SET status='running' WHERE id=?", (_check_tasks(oid)[0]["id"],))
    assert scheduler.recover_interrupted(oid) == 1
    _run(oid)
    assert _topic(oid)["check_quiz"]
    assert service.get_readiness_report(oid)["metrics"]["recovery_text"] == "1 of 1"


def test_older_databases_are_upgraded(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    schema = db.SCHEMA
    for line in (
        "    passes INTEGER NOT NULL DEFAULT 0,\n",
        "    passed_day INTEGER,\n",
        "    check_quiz TEXT,\n",
        ",\n    memory_check INTEGER NOT NULL DEFAULT 0",
    ):
        assert line in schema
        schema = schema.replace(line, "")
    con.executescript(schema)
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    old = service.create_objective("Old", "text", 7, 2.0)["id"]
    _run(old)
    assert _answer(old)["next_check_day"] == 2
