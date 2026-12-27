"""Tests for scheduler dependencies, crash/resume recovery, retries, fallback, and quiz verification."""

from __future__ import annotations

import json
import time

import pytest

from backend import db, llm, scheduler, service


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test_tutor.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()
    return tmp_path / "test_tutor.db"


def test_scheduler_enforces_dependencies_strictly(temp_db):
    obj = service.create_objective("Transformer Paper", "paper text", 7, 2.0)
    steps = 0
    while scheduler.step(obj["id"]):
        steps += 1
        assert steps < 50
    state = service.get_state(obj["id"])
    assert all(t["status"] == "done" for t in state["tasks"])
    report = service.get_readiness_report(obj["id"])
    assert report["metrics"]["scheduling_correctness_rate"] == 1.0
    assert report["metrics"]["autonomous_completion_rate"] == 1.0


def test_recover_interrupted_resumes_running_task(temp_db):
    obj = service.create_objective("Crash Demo", "paper text", 7, 2.0)
    task = db.query_one("SELECT * FROM tasks WHERE objective_id=?", (obj["id"],))
    assert task is not None
    # Simulate server crash mid-execution
    db.execute("UPDATE tasks SET status='running', run_after=? WHERE id=?", (time.time() + 999, task["id"]))

    recovered = scheduler.recover_interrupted(obj["id"])
    assert recovered == 1

    # Should now immediately be runnable and finish
    assert scheduler.step(obj["id"]) is True
    refreshed = db.query_one("SELECT * FROM tasks WHERE id=?", (task["id"],))
    assert refreshed["status"] == "done"
    rec = db.query("SELECT * FROM recovery_events WHERE objective_id=? AND kind='resume'", (obj["id"],))
    assert len(rec) == 1


def test_retry_backoff_then_fallback_on_extract(temp_db, monkeypatch):
    obj = service.create_objective("Retry Demo", "paper text", 7, 2.0)

    def always_fail(_paper):
        raise llm.LLMError("Simulated outage")

    monkeypatch.setattr(llm, "extract_concepts", always_fail)

    for expected_retry in (1, 2):
        assert scheduler.step(obj["id"]) is True
        t = db.query_one("SELECT * FROM tasks WHERE objective_id=? AND kind='extract'", (obj["id"],))
        assert t["status"] == "pending"
        assert t["retries"] == expected_retry
        assert t["run_after"] > time.time()
        # Fast-forward backoff timer for test determinism
        db.execute("UPDATE tasks SET run_after=0 WHERE id=?", (t["id"],))

    # 3rd failure hits max_retries -> deterministic fallback kicks in
    assert scheduler.step(obj["id"]) is True
    t = db.query_one("SELECT * FROM tasks WHERE objective_id=? AND kind='extract'", (obj["id"],))
    assert t["status"] == "done"
    assert t["used_fallback"] == 1
    concepts = db.query("SELECT * FROM concepts WHERE objective_id=?", (obj["id"],))
    assert len(concepts) >= 3


def test_skipped_concept_skips_pending_tasks(temp_db):
    obj = service.create_objective("Skip Demo", "paper text", 7, 2.0)
    # Run extract only
    assert scheduler.step(obj["id"]) is True
    db.execute("UPDATE concepts SET skipped=1 WHERE objective_id=? AND name='Positional encoding'", (obj["id"],))
    while scheduler.step(obj["id"]):
        pass
    pe_tasks = db.query(
        "SELECT status FROM tasks WHERE objective_id=? AND concept='Positional encoding'", (obj["id"],)
    )
    assert pe_tasks
    assert all(t["status"] == "skipped" for t in pe_tasks)


def test_quiz_verification_regenerates_unsupported_and_caps_retries(temp_db, monkeypatch):
    obj = service.create_objective("Verify Demo", "paper text", 7, 2.0)
    # Run extract first
    assert scheduler.step(obj["id"]) is True
    # Fail the very first verification check once (injected flag)
    db.set_flag("fail_next_verify", True)
    while scheduler.step(obj["id"]):
        pass
    report = service.get_readiness_report(obj["id"])
    assert report["metrics"]["quiz_regenerations"] == 1

    # Now test persistent unsupported question hits retry limit and is discarded
    oid = obj["id"]
    target = db.query_one("SELECT name FROM concepts WHERE objective_id=? LIMIT 1", (oid,))["name"]
    bad_quiz = [
        {"q": "Unsupported claim question", "options": ["A", "B", "C"], "answer": 0, "evidence": ""},
        {"q": "Supported question", "options": ["X", "Y"], "answer": 1, "evidence": "Valid evidence text here."},
    ]
    db.execute(
        "UPDATE concepts SET quiz=?, quiz_verified=0, quiz_flags='[]' WHERE objective_id=? AND name=?",
        (json.dumps(bad_quiz), oid, target),
    )
    db.execute(
        "UPDATE tasks SET status='pending', retries=0, run_after=0 WHERE objective_id=? AND kind='verify_quiz' AND concept=?",
        (oid, target),
    )

    def keep_unsupported(concept, source_text, failed_item, reason):
        return {"q": "Still unsupported claim", "options": ["A", "B"], "answer": 0, "evidence": ""}

    monkeypatch.setattr(llm, "regenerate_quiz_item", keep_unsupported)
    assert scheduler.step(oid) is True

    row = db.query_one("SELECT quiz, quiz_flags, quiz_verified FROM concepts WHERE objective_id=? AND name=?", (oid, target))
    kept = json.loads(row["quiz"])
    flags = json.loads(row["quiz_flags"])
    assert row["quiz_verified"] == 1
    assert len(kept) == 1
    assert any("discarded" in f.lower() for f in flags)


def test_verify_quiz_excludes_generated_lesson_and_requires_ground_truth(temp_db, monkeypatch):
    obj = service.create_objective("Non-Circular", "AUTHORITATIVE_PAPER_TEXT", 7, 2.0)
    oid = obj["id"]
    assert scheduler.step(oid) is True
    target = db.query_one("SELECT name FROM concepts WHERE objective_id=? LIMIT 1", (oid,))["name"]

    # Put a hallucinated sentinel ONLY inside the generated lesson
    db.execute(
        "UPDATE concepts SET lesson='HALLUCINATED_LESSON_SENTINEL', quiz=? WHERE objective_id=? AND name=?",
        (
            json.dumps([{"q": "Q1?", "options": ["A", "B"], "answer": 0, "evidence": "AUTHORITATIVE_PAPER_TEXT"}]),
            oid,
            target,
        ),
    )
    # Mark prerequisites/sources done so verify_quiz runs immediately
    db.execute(
        "UPDATE tasks SET status='done' WHERE objective_id=? AND kind!='verify_quiz'", (oid,)
    )
    db.execute(
        "UPDATE tasks SET status='skipped' WHERE objective_id=? AND kind='verify_quiz' AND concept!=?",
        (oid, target),
    )

    seen_sources: list[str] = []

    def spy_verify(item, source_text, concept):
        seen_sources.append(source_text)
        return {"supported": True, "reason": "checked"}

    monkeypatch.setattr(llm, "verify_quiz_item", spy_verify)
    assert scheduler.step(oid) is True
    assert seen_sources
    assert "AUTHORITATIVE_PAPER_TEXT" in seen_sources[0]
    assert "HALLUCINATED_LESSON_SENTINEL" not in seen_sources[0]

    # When paper text AND sources are both empty, quiz must stay unverified (never self-approved)
    obj2 = service.create_objective("No Sources", "", 7, 2.0)
    oid2 = obj2["id"]
    assert scheduler.step(oid2) is True
    t2 = db.query_one("SELECT name FROM concepts WHERE objective_id=? LIMIT 1", (oid2,))["name"]
    db.execute(
        "UPDATE concepts SET lesson='GENERATED_ONLY', quiz=? WHERE objective_id=? AND name=?",
        (json.dumps([{"q": "Q1?", "options": ["A", "B"], "answer": 0, "evidence": "some text"}]), oid2, t2),
    )
    db.execute("UPDATE tasks SET status='done' WHERE objective_id=? AND kind!='verify_quiz'", (oid2,))
    db.execute(
        "UPDATE tasks SET status='skipped' WHERE objective_id=? AND kind='verify_quiz' AND concept!=?",
        (oid2, t2),
    )
    assert scheduler.step(oid2) is True
    r2 = db.query_one("SELECT quiz_verified, quiz_flags FROM concepts WHERE objective_id=? AND name=?", (oid2, t2))
    assert r2["quiz_verified"] == 0
    assert json.loads(r2["quiz_flags"])
