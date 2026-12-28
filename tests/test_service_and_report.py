"""End-to-end tests for replanning, diagnosis, approvals, simulated clock, and readiness report."""

from __future__ import annotations

import json

import pytest

from backend import db, scheduler, service


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test_service.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    db.init_db()


def _run_all(obj_id: int) -> None:
    for _ in range(100):
        if not scheduler.step(obj_id):
            break


def test_failed_quiz_diagnoses_weak_prerequisite_and_replans(temp_db):
    obj = service.create_objective("E2E Paper", "sample paper", 7, 2.0)
    oid = obj["id"]
    _run_all(oid)

    # Reject wrong answer count
    with pytest.raises(ValueError):
        service.submit_quiz(oid, "Attention mechanism", [0])

    # Fail Attention mechanism while prerequisites are still unmastered (0%)
    attn = db.query_one("SELECT quiz, hours FROM concepts WHERE objective_id=? AND name='Attention mechanism'", (oid,))
    quiz = json.loads(attn["quiz"])
    wrong_answers = [(q["answer"] + 1) % len(q["options"]) for q in quiz]

    res = service.submit_quiz(oid, "Attention mechanism", wrong_answers)
    assert res["passed"] is False
    assert res["weak_prereqs"]
    assert "Weak prerequisite" in res["diagnosis"]

    attn_after = db.query_one("SELECT hours FROM concepts WHERE objective_id=? AND name='Attention mechanism'", (oid,))
    assert attn_after["hours"] == attn["hours"] + 0.5


def test_move_deadline_earlier_protects_main_topic_and_skips_optional_leaf(temp_db):
    obj = service.create_objective("Tight Deadline", "sample paper", 7, 2.0)
    oid = obj["id"]
    _run_all(oid)

    # In the mock graph, Transformer architecture (importance 5) is the only leaf:
    # the agent must REFUSE to propose skipping the paper's main topic!
    moved = service.move_deadline(oid, 2)
    assert moved["schedule"]["shortfall_hours"] > 0
    assert moved["schedule"]["skip_proposal"] is None
    assert moved["schedule"]["skip_blocked_reason"] is not None
    assert db.query_one(
        "SELECT * FROM approvals WHERE objective_id=? AND kind='skip_concept' AND status='pending'",
        (oid,),
    ) is None

    # When a minor, short optional leaf exists (importance 2, 1.0h), it IS proposed for approval
    db.execute(
        "INSERT INTO concepts(objective_id, name, pos, prereqs, importance, hours) "
        "VALUES(?, 'Optional historical note', 99, '[]', 2, 1.0)",
        (oid,),
    )
    sched = service.scheduler.replan_objective(oid)
    assert sched["skip_proposal"] == "Optional historical note"

    ap = db.query_one(
        "SELECT * FROM approvals WHERE objective_id=? AND kind='skip_concept' AND status='pending'",
        (oid,),
    )
    assert ap is not None
    # Concept must NOT be skipped before approval
    c_before = db.query_one("SELECT skipped FROM concepts WHERE objective_id=? AND name=?", (oid, ap["concept"]))
    assert c_before["skipped"] == 0

    service.decide_approval(ap["id"], approved=True, note="Low priority for Friday talk")
    c_after = db.query_one("SELECT skipped FROM concepts WHERE objective_id=? AND name=?", (oid, ap["concept"]))
    assert c_after["skipped"] == 1


def test_simulated_clock_and_readiness_report_metrics(temp_db):
    obj = service.create_objective("Clock & Report", "sample paper", 7, 2.0)
    oid = obj["id"]
    _run_all(oid)

    # Pass all quizzes for active concepts
    for c in db.query("SELECT name, quiz FROM concepts WHERE objective_id=? AND skipped=0", (oid,)):
        quiz = json.loads(c["quiz"])
        res = service.submit_quiz(oid, c["name"], [q["answer"] for q in quiz])
        assert res["passed"] is True
    _run_all(oid)  # passing a quiz queues its memory check

    # Advance clock by 2 days (no missed concepts since all are mastered)
    clk = service.advance_clock(oid, days=2)
    assert clk["current_day"] == 2
    assert clk["missed"] == []

    report = service.get_readiness_report(oid)
    assert report["verdict"] == "Ready to present"
    assert report["readiness_score"] == 1.0
    m = report["metrics"]
    assert m["autonomous_completion_rate"] == 1.0
    assert m["scheduling_correctness_rate"] == 1.0
    assert m["deadline_adherence_rate"] == 1.0
    assert m["recovery_rate"] is None  # no interruptions happened yet -> N/A, not fake 100%

    md = service.format_report_markdown(report)
    assert "Ready to present" in md
    assert "Readiness Summary" in md
    assert "PS09" not in md


def test_report_flags_zero_mastery_and_tracks_overdue_concepts(temp_db):
    obj = service.create_objective("Honest Metrics", "sample paper", 7, 2.0)
    oid = obj["id"]
    _run_all(oid)

    report = service.get_readiness_report(oid)
    assert report["mastered_count"] == 0
    assert report["student_mastery_rate"] == 0.0
    assert report["metrics"]["autonomous_completion_rate"] == 1.0
    assert report["metrics"]["recovery_rate"] is None
    assert report["summary_note"] is not None
    assert "0/6" in report["summary_note"]

    # Advance simulated clock past early due days without mastering anything
    service.advance_clock(oid, days=2)
    later = service.get_readiness_report(oid)
    assert later["overdue_concepts"]
    assert later["metrics"]["study_deadline_adherence_rate"] == 0.0


def test_missing_source_approval_accepts_user_url(temp_db):
    obj = service.create_objective("Source Fallback", "sample paper", 7, 2.0)
    oid = obj["id"]
    assert scheduler.step(oid) is True  # extract
    db.set_flag("fail_next_source", True)
    assert scheduler.step(oid) is True  # gather_sources fails open check -> requests user help

    ap = db.query_one("SELECT * FROM approvals WHERE objective_id=? AND kind='missing_source'", (oid,))
    assert ap is not None
    service.decide_approval(ap["id"], approved=True, note="https://arxiv.org/abs/1706.03762")

    saved = db.query(
        "SELECT * FROM sources WHERE objective_id=? AND concept=? AND provider='user_supplied'",
        (oid, ap["concept"]),
    )
    assert len(saved) == 1
    assert saved[0]["url"] == "https://arxiv.org/abs/1706.03762"
