"""Tests that a recovery is counted only when the task really finished by itself."""

from __future__ import annotations

import pytest

from backend import db, llm, scheduler, service


@pytest.fixture
def oid(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "recovery.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    return service.create_objective("Paper", "sample paper", 7, 2.0)["id"]


def _metrics(oid):
    return service.get_readiness_report(oid)["metrics"]


def _run(oid):
    while scheduler.step(oid):
        pass


def _fail(*_args):
    raise llm.LLMError("outage")


def _skip_wait(oid):
    db.execute("UPDATE tasks SET run_after=0 WHERE objective_id=?", (oid,))


def test_nothing_failed_is_not_tested(oid):
    _run(oid)
    assert _metrics(oid)["recovery_rate"] is None
    report = service.format_report_markdown(service.get_readiness_report(oid))
    assert "**Recovered after a problem:** Not tested" in report


def test_retry_counts_only_after_the_task_finishes(oid, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(llm, "extract_concepts", _fail)
        scheduler.step(oid)
        _skip_wait(oid)
        scheduler.step(oid)
    waiting = _metrics(oid)
    assert waiting["recovery_rate"] is None and waiting["recovery_text"] == "In progress"
    _skip_wait(oid)
    _run(oid)
    done = _metrics(oid)
    # Two retries of one task are one recovery.
    assert done["retries"] == 2 and done["recovery_text"] == "1 of 1" and done["recovery_rate"] == 1.0


def test_restart_counts_only_after_the_task_finishes(oid):
    db.execute("UPDATE tasks SET status='running' WHERE objective_id=?", (oid,))
    scheduler.recover_interrupted(oid)
    assert _metrics(oid)["recovery_text"] == "In progress"
    _run(oid)
    assert _metrics(oid)["recovery_text"] == "1 of 1"


def test_backup_material_is_not_a_recovery(oid, monkeypatch):
    monkeypatch.setattr(llm, "extract_concepts", _fail)
    for _ in range(3):
        scheduler.step(oid)
        _skip_wait(oid)
    assert _metrics(oid)["recovery_text"] == "0 of 1"


def test_permanent_failure_and_manual_retry_are_not_recoveries(oid, monkeypatch):
    scheduler.step(oid)
    task = db.query_one("SELECT id FROM tasks WHERE objective_id=? AND kind='gather_sources'", (oid,))
    with monkeypatch.context() as m:
        m.setattr(scheduler.sources, "gather_open_sources", _fail)
        for _ in range(3):
            db.execute("UPDATE tasks SET run_after=9e12 WHERE id!=?", (task["id"],))
            db.execute("UPDATE tasks SET run_after=0 WHERE id=?", (task["id"],))
            scheduler.step(oid)
    assert _metrics(oid)["recovery_text"] == "0 of 1"
    service.retry_task(task["id"])
    _skip_wait(oid)
    _run(oid)
    assert _metrics(oid)["recovery_text"] == "0 of 1"


@pytest.mark.parametrize("fixed, expected", [(True, "1 of 1"), (False, "0 of 1")])
def test_rejected_quiz_question_recovers_only_if_replaced(oid, monkeypatch, fixed, expected):
    calls = []

    def verify(item, _source, _concept):
        calls.append(item)
        return {"supported": len(calls) > (1 if fixed else 3), "reason": "unsupported"}

    monkeypatch.setattr(llm, "verify_quiz_item", verify)
    _run(oid)
    assert _metrics(oid)["recovery_text"] == expected
