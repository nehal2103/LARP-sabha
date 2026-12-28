"""High-level domain operations shared by FastAPI routes and tests."""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from typing import Any

from backend import calendar_file, config, db, planner, scheduler


def create_objective(
    title: str, paper_text: str, deadline_day: int, hours_per_day: float
) -> dict[str, Any]:
    """Create a new study objective and queue concept extraction."""
    if deadline_day < 1 or deadline_day > 90:
        raise ValueError("Deadline must be between 1 and 90 days.")
    if hours_per_day <= 0 or hours_per_day > 16:
        raise ValueError("Hours per day must be between 0.5 and 16.")
    clean_text = (paper_text or "").strip()
    if not clean_text and not config.is_mock_mode():
        raise ValueError("Provide paper text or upload a PDF with selectable text.")

    now = time.time()
    clean_title = (title or "").strip() or "Paper study objective"
    obj_id = db.execute(
        "INSERT INTO objectives(title, paper_text, deadline_day, hours_per_day, current_day, "
        "shortfall_hours, status, created_at, updated_at) VALUES(?,?,?,?,0,0,'active',?,?)",
        (clean_title, clean_text, int(deadline_day), float(hours_per_day), now, now),
    )
    task_id = db.add_task(
        obj_id, "extract", deps=[], due_day=0, max_retries=config.MAX_TASK_RETRIES
    )
    db.log(
        f"Objective '{clean_title}' created ({deadline_day} days, {hours_per_day:.1f}h/day). "
        f"Queued task #{task_id} (extract).",
        objective_id=obj_id,
        category="intake",
    )
    return db.query_one("SELECT * FROM objectives WHERE id=?", (obj_id,))  # type: ignore[return-value]


def submit_quiz(
    objective_id: int, concept_name: str, answers: list[int], memory_check: bool = False
) -> dict[str, Any]:
    """Grade a concept quiz or a due memory check, diagnose weak prerequisites on failure, and replan."""
    obj = db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))
    if not obj:
        raise ValueError("Objective not found.")
    concept = db.query_one(
        "SELECT * FROM concepts WHERE objective_id=? AND name=?", (objective_id, concept_name)
    )
    if not concept:
        raise ValueError(f"Concept '{concept_name}' not found.")
    if not concept["quiz"]:
        raise ValueError(f"No quiz prepared yet for '{concept_name}'.")

    quiz = json.loads(concept["quiz"])
    today = int(obj["current_day"])
    if memory_check:
        check_day = planner.memory_check_day(concept, int(obj["deadline_day"]))
        if check_day is None or check_day > today:
            raise ValueError(f"No memory check is due for '{concept_name}'.")
        if not concept["check_quiz"]:
            raise ValueError(f"The memory check for '{concept_name}' is still being prepared.")
        quiz = json.loads(concept["check_quiz"])["questions"]
    if len(answers) != len(quiz):
        raise ValueError(f"Please answer all {len(quiz)} questions before submitting.")
    for idx, ans in enumerate(answers):
        if isinstance(ans, bool) or not isinstance(ans, int) or not (0 <= ans < len(quiz[idx]["options"])):
            raise ValueError(f"Question {idx + 1} has an invalid or missing answer.")

    correct = sum(1 for ans, q in zip(answers, quiz) if ans == q["answer"])
    score = round(correct / len(quiz), 3)
    passed = score >= config.PASS_THRESHOLD
    attempts = int(concept["attempts"]) + 1
    db.execute(
        "UPDATE concepts SET mastery=?, attempts=? WHERE id=?", (score, attempts, concept["id"])
    )

    diagnosis: str | None = None
    weak_prereqs: list[str] = []
    if not passed:
        new_hours = round(min(float(concept["hours"]) + 0.5, 8.0), 2)
        # Leave at least the added revision unstudied, so the topic returns to the plan.
        # A forgotten topic was studied before, so only the revision comes back.
        studied = new_hours - 0.5
        if not memory_check:
            studied = min(float(concept["studied_hours"]), studied)
        db.execute(
            "UPDATE concepts SET hours=?, studied_hours=?, passes=0, passed_day=NULL, check_quiz=NULL WHERE id=?",
            (new_hours, studied, concept["id"]),
        )
        prereqs = json.loads(concept["prereqs"])
        if prereqs:
            placeholders = ",".join("?" for _ in prereqs)
            prereq_rows = db.query(
                f"SELECT name, mastery, hours, skipped FROM concepts "
                f"WHERE objective_id=? AND name IN ({placeholders})",
                (objective_id, *prereqs),
            )
            weak = [
                r for r in prereq_rows if not r["skipped"] and float(r["mastery"]) < config.PASS_THRESHOLD
            ]
            if weak:
                weak.sort(key=lambda r: float(r["mastery"]))
                weak_prereqs = [r["name"] for r in weak]
                top_weak = weak[0]["name"]
                db.execute(
                    "UPDATE concepts SET hours=min(hours+0.5, 8.0), "
                    "studied_hours=min(studied_hours, min(hours+0.5, 8.0)-0.5) WHERE objective_id=? AND name=?",
                    (objective_id, top_weak),
                )
                diagnosis = (
                    f"Weak prerequisite detected: {', '.join(weak_prereqs)}. "
                    f"Added +0.5h revision to '{top_weak}' and '{concept_name}'."
                )
            else:
                diagnosis = (
                    f"Prerequisites are mastered; added +0.5h targeted revision to '{concept_name}'."
                )
        else:
            diagnosis = f"Root concept needs reinforcement; added +0.5h revision to '{concept_name}'."

        db.log(
            f"{concept_name}: {score:.0%} (below {config.PASS_THRESHOLD:.0%}). {diagnosis}",
            objective_id=objective_id,
            level="warning",
            category="quiz",
        )
    else:
        db.execute("UPDATE concepts SET was_missed=0 WHERE id=?", (concept["id"],))
        # Retaking the original quiz proves little, as its answers were already seen.
        if memory_check or concept["passed_day"] is None:
            db.execute(
                "UPDATE concepts SET passes=passes+1, passed_day=?, check_quiz=NULL WHERE id=?",
                (today, concept["id"]),
            )
        db.log(
            f"{concept_name}: {score:.0%}. {'Still remembered!' if memory_check else 'Mastered!'}",
            objective_id=objective_id,
            category="quiz",
        )

    db.execute(
        "INSERT INTO mastery_events(objective_id, concept, day, score, passed, diagnosis, created_at, memory_check) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (objective_id, concept_name, today, score, int(passed), diagnosis, time.time(), int(memory_check)),
    )
    sched = scheduler.replan_objective(objective_id)
    fresh = db.query_one("SELECT * FROM concepts WHERE id=?", (concept["id"],))
    return {
        "concept": concept_name,
        "correct": correct,
        "total": len(quiz),
        "score": score,
        "passed": passed,
        "diagnosis": diagnosis,
        "weak_prereqs": weak_prereqs,
        "next_check_day": planner.memory_check_day(fresh, int(obj["deadline_day"])),
        # Checks use new questions each time, so showing the answers gives nothing away.
        "review": [
            {
                "q": q["q"],
                "correct": ans == q["answer"],
                "answer": q["options"][q["answer"]],
                "evidence": q["evidence"],
            }
            for ans, q in zip(answers, quiz)
        ]
        if memory_check
        else [],
        "shortfall_hours": sched.get("shortfall_hours", 0.0),
        "skip_proposal": sched.get("skip_proposal"),
    }


def complete_day(objective_id: int) -> dict[str, Any]:
    """Count today's planned work as studied and move to the next day.

    Studied topics leave the schedule but are not marked mastered: only a passed quiz does that.
    """
    obj = db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))
    if not obj:
        raise ValueError("Objective not found.")
    day = int(obj["current_day"])
    if day >= int(obj["deadline_day"]):
        raise ValueError("The deadline has been reached. Extend it to keep planning study days.")
    concepts = db.query("SELECT * FROM concepts WHERE objective_id=? ORDER BY pos ASC", (objective_id,))
    if not concepts:
        raise ValueError("Your study plan is still being built. Try again in a moment.")

    today = planner.plan_today(concepts, day, float(obj["hours_per_day"]))
    with db.transaction() as con:
        moved = con.execute(
            "UPDATE objectives SET current_day=?, updated_at=? WHERE id=? AND current_day=?",
            (day + 1, time.time(), objective_id, day),
        )
        if moved.rowcount != 1:
            raise ValueError("This day was already completed.")
        for item in today:
            con.execute(
                "UPDATE concepts SET studied_hours=studied_hours+? WHERE objective_id=? AND name=?",
                (item["hours"], objective_id, item["name"]),
            )
    db.log(
        f"Day {day} marked complete: {', '.join(i['name'] for i in today) or 'nothing was planned'}.",
        objective_id=objective_id,
        category="clock",
    )
    sched = scheduler.replan_objective(objective_id)
    return {"current_day": day + 1, "completed": today, "schedule": sched}


def advance_clock(objective_id: int, days: int = 1) -> dict[str, Any]:
    """Advance simulated clock by one or more days and reschedule missed concepts."""
    obj = db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))
    if not obj:
        raise ValueError("Objective not found.")
    if days < 1 or days > 30:
        raise ValueError("Days to advance must be between 1 and 30.")

    old_day = int(obj["current_day"])
    new_day = old_day + int(days)
    concepts = db.query("SELECT * FROM concepts WHERE objective_id=?", (objective_id,))
    missed = [
        c["name"]
        for c in concepts
        if not c["skipped"]
        and float(c["mastery"]) < config.PASS_THRESHOLD
        and planner.remaining_hours(c) > 0
        and c["due_day"] is not None
        and int(c["due_day"]) < new_day
    ]
    db.execute(
        "UPDATE objectives SET current_day=?, updated_at=? WHERE id=?",
        (new_day, time.time(), objective_id),
    )
    if missed:
        placeholders = ",".join("?" for _ in missed)
        db.execute(
            f"UPDATE concepts SET was_missed=1 WHERE objective_id=? AND name IN ({placeholders})",
            (objective_id, *missed),
        )
        db.log(
            f"Simulated clock -> Day {new_day}. Missed: {', '.join(missed)}. Rescheduled.",
            objective_id=objective_id,
            level="warning",
            category="clock",
        )
    else:
        db.log(f"Simulated clock -> Day {new_day}.", objective_id=objective_id, category="clock")
    sched = scheduler.replan_objective(objective_id)
    return {"current_day": new_day, "missed": missed, "schedule": sched}


def move_deadline(objective_id: int, new_deadline_day: int) -> dict[str, Any]:
    """Move the objective deadline earlier or later and replan."""
    obj = db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))
    if not obj:
        raise ValueError("Objective not found.")
    if new_deadline_day < 1 or new_deadline_day > 90:
        raise ValueError("Deadline must be between 1 and 90 days.")
    old = int(obj["deadline_day"])
    db.execute(
        "UPDATE objectives SET deadline_day=?, updated_at=? WHERE id=?",
        (int(new_deadline_day), time.time(), objective_id),
    )
    db.record_intervention(
        objective_id,
        "change_calendar",
        f"Deadline changed from day {old} to day {new_deadline_day}.",
    )
    db.log(
        f"Deadline moved from day {old} to day {new_deadline_day}. Replanning...",
        objective_id=objective_id,
        level="warning",
        category="replan",
    )
    sched = scheduler.replan_objective(objective_id)
    return {"deadline_day": int(new_deadline_day), "schedule": sched}


def request_approval(
    objective_id: int,
    kind: str,
    summary: str,
    concept: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a pending human-approval request (skip, buy material, calendar, source)."""
    valid_kinds = {"skip_concept", "buy_material", "change_calendar", "missing_source"}
    if kind not in valid_kinds:
        raise ValueError(f"Approval kind must be one of {sorted(valid_kinds)}.")
    if kind == "change_calendar":
        # The scheduler builds these from the plan, so approving one always has something to save.
        scheduler.offer_calendar(objective_id)
        pending = db.query_one(
            "SELECT * FROM approvals WHERE objective_id=? AND kind='change_calendar' AND status='pending'",
            (objective_id,),
        )
        if not pending:
            raise ValueError("There are no new study sessions to save to a calendar file.")
        return pending
    aid = db.execute(
        "INSERT INTO approvals(objective_id, kind, concept, summary, details, status, created_at) "
        "VALUES(?,?,?,?,?,'pending',?)",
        (objective_id, kind, concept, summary, json.dumps(details or {}), time.time()),
    )
    db.log(f"Approval requested ({kind}): {summary}", objective_id=objective_id, level="warning", category="approval")
    return db.query_one("SELECT * FROM approvals WHERE id=?", (aid,))  # type: ignore[return-value]


def decide_approval(
    approval_id: int, approved: bool, note: str = "", start_at: datetime | None = None
) -> dict[str, Any]:
    """Approve or reject a pending human-approval request.

    Approving a calendar request needs start_at: the real date and time of its first study day.
    """
    ap = db.query_one("SELECT * FROM approvals WHERE id=?", (approval_id,))
    if not ap:
        raise ValueError("Approval request not found.")
    if ap["status"] != "pending":
        raise ValueError("Approval request has already been decided.")

    now = time.time()
    status = "approved" if approved else "rejected"
    clean_note = (note or "").strip()
    if ap["kind"] == "change_calendar" and approved:
        # Save first: if that fails, the request stays open and can be approved again.
        clean_note = _save_calendar(ap, start_at)
    db.execute(
        "UPDATE approvals SET status=?, decision_note=?, resolved_at=? WHERE id=?",
        (status, clean_note, now, approval_id),
    )
    obj_id = int(ap["objective_id"])
    reason = f"{status.upper()} {ap['kind']}" + (f" for '{ap['concept']}'" if ap["concept"] else "")
    if clean_note:
        reason += f": {clean_note}"
    db.record_intervention(obj_id, ap["kind"], reason)

    if ap["kind"] == "skip_concept" and approved and ap["concept"]:
        db.execute(
            "UPDATE concepts SET skipped=1 WHERE objective_id=? AND name=?",
            (obj_id, ap["concept"]),
        )
        db.execute(
            "UPDATE tasks SET status='skipped', updated_at=? "
            "WHERE objective_id=? AND concept=? AND status IN ('pending', 'failed')",
            (now, obj_id, ap["concept"]),
        )
        db.log(f"Approved skipping '{ap['concept']}'. Replanning.", objective_id=obj_id, category="approval")
        scheduler.replan_objective(obj_id)
    elif ap["kind"] == "missing_source" and approved and ap["concept"]:
        if clean_note.startswith(("http://", "https://")):
            db.execute(
                "INSERT INTO sources(objective_id, concept, title, url, snippet, provider, "
                "open_access, relevance, verified, created_at) VALUES(?,?,?,?,?,?,1,1.0,1,?)",
                (
                    obj_id,
                    ap["concept"],
                    "User-provided source",
                    clean_note,
                    "Added by user in response to missing open source alert.",
                    "user_supplied",
                    now,
                ),
            )
            db.log(f"Added user-supplied source for '{ap['concept']}'.", objective_id=obj_id, category="source")
        else:
            db.log(
                f"User approved continuing '{ap['concept']}' with paper text only.",
                objective_id=obj_id,
                category="approval",
            )
    else:
        db.log(f"Approval {status}: {ap['summary']}", objective_id=obj_id, category="approval")

    return db.query_one("SELECT * FROM approvals WHERE id=?", (approval_id,))  # type: ignore[return-value]


def _save_calendar(ap: dict[str, Any], start_at: datetime | None) -> str:
    """Write the approved sessions to the plan's calendar file and describe what was saved."""
    if start_at is None:
        raise ValueError("Choose the date and time of your first study session.")
    start_at = start_at.replace(tzinfo=None, second=0, microsecond=0)
    if start_at.date() < date.today():
        raise ValueError("The first study session cannot be in the past.")
    details = json.loads(ap["details"])
    if not details.get("sessions"):
        raise ValueError("This request has no study sessions to save.")
    obj = db.query_one("SELECT * FROM objectives WHERE id=?", (ap["objective_id"],))
    try:
        path = calendar_file.save(obj, details, start_at, revision=ap["id"])
    except OSError as exc:
        raise ValueError(f"Could not save the calendar file: {exc}") from exc
    details["start_at"] = start_at.isoformat()
    db.execute("UPDATE approvals SET details=? WHERE id=?", (json.dumps(details), ap["id"]))
    return f"saved {len(details['sessions'])} study sessions to {path.name}, starting {start_at:%d %b %Y %H:%M}"


def get_calendar(objective_id: int) -> dict[str, Any] | None:
    """Return the approved calendar file, or None if none was approved or it was removed."""
    ap = db.query_one(
        "SELECT * FROM approvals WHERE objective_id=? AND kind='change_calendar' AND status='approved' "
        "ORDER BY id DESC",
        (objective_id,),
    )
    path = calendar_file.path_for(objective_id)
    if not ap or not path.is_file():
        return None
    return {"path": str(path), "name": path.name, "sessions": len(json.loads(ap["details"]).get("sessions", []))}


def retry_task(task_id: int) -> dict[str, Any]:
    """Manually retry a failed task (resets retries, backoff, and logs human intervention)."""
    task = db.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise ValueError("Task not found.")
    if task["run_id"] is not None:
        raise ValueError("This task belongs to a research summary. Use 'Run now' on its schedule instead.")
    db.execute(
        "UPDATE tasks SET status='pending', retries=0, run_after=0, error=NULL, needed_human=1, "
        "updated_at=? WHERE id=?",
        (time.time(), task_id),
    )
    db.record_intervention(
        task["objective_id"],
        "manual_retry",
        f"Manually retried failed task #{task_id} ({task['kind']}).",
    )
    db.log(f"Manual retry queued for task #{task_id}.", objective_id=task["objective_id"], category="retry")
    return db.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))  # type: ignore[return-value]


def get_state(objective_id: int | None = None) -> dict[str, Any]:
    """Return full serialized state for the active or specified objective."""
    obj = (
        db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))
        if objective_id
        else db.active_objective()
    )
    if not obj:
        return {
            "mock_mode": config.is_mock_mode(),
            "search_provider": config.search_provider(),
            "objective": None,
            "concepts": [],
            "today": [],
            "sources": [],
            "tasks": [],
            "approvals": [],
            "logs": db.query("SELECT * FROM logs ORDER BY id DESC LIMIT 40"),
            "mastery_events": [],
        }

    oid = obj["id"]
    concepts = db.query("SELECT * FROM concepts WHERE objective_id=? ORDER BY pos ASC", (oid,))
    for c in concepts:
        c["prereqs"] = json.loads(c["prereqs"])
        c["quiz"] = json.loads(c["quiz"]) if c["quiz"] else None
        c["quiz_flags"] = json.loads(c["quiz_flags"] or "[]")
        c["skipped"] = bool(c["skipped"])
        c["studied"] = planner.remaining_hours(c) == 0
        c["quiz_verified"] = bool(c["quiz_verified"])
        c["mastered"] = float(c["mastery"]) >= config.PASS_THRESHOLD
        c["check_quiz"] = json.loads(c["check_quiz"]) if c["check_quiz"] else None
        c["check_day"] = planner.memory_check_day(c, int(obj["deadline_day"]))
        c["check_due"] = c["check_day"] is not None and c["check_day"] <= int(obj["current_day"])

    tasks = db.query("SELECT * FROM tasks WHERE objective_id=? ORDER BY id ASC", (oid,))
    for t in tasks:
        t["deps"] = json.loads(t["deps"] or "[]")
        t["output"] = json.loads(t["output"]) if t["output"] else None
        t["used_fallback"] = bool(t["used_fallback"])
        t["needed_human"] = bool(t["needed_human"])

    sources = db.query("SELECT * FROM sources WHERE objective_id=? ORDER BY concept, relevance DESC", (oid,))
    approvals = db.query("SELECT * FROM approvals WHERE objective_id=? ORDER BY id DESC", (oid,))
    for a in approvals:
        a["details"] = json.loads(a["details"] or "{}")

    mastery_events = db.query(
        "SELECT * FROM mastery_events WHERE objective_id=? ORDER BY id DESC", (oid,)
    )
    logs = db.query(
        "SELECT * FROM logs WHERE objective_id=? OR objective_id IS NULL ORDER BY id DESC LIMIT 50",
        (oid,),
    )
    safe_obj = {k: v for k, v in obj.items() if k != "paper_text"}
    safe_obj["paper_chars"] = len(obj["paper_text"] or "")

    return {
        "mock_mode": config.is_mock_mode(),
        "search_provider": config.search_provider(),
        "objective": safe_obj,
        "concepts": concepts,
        "today": planner.plan_today(concepts, int(obj["current_day"]), float(obj["hours_per_day"])),
        "sessions": planner.plan_sessions(
            concepts, int(obj["current_day"]), int(obj["deadline_day"]), float(obj["hours_per_day"])
        )[0],
        "sources": sources,
        "tasks": tasks,
        "approvals": approvals,
        "calendar": get_calendar(oid),
        "mastery_events": mastery_events,
        "logs": logs,
    }


def _recovery_outcomes(tasks: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, int]:
    """Count tasks that hit a problem by how they ended, each task once.

    A task recovered only if it finished properly by itself. Falling back to generic material,
    dropping quiz questions, or needing a manual retry does not count.
    """
    troubled = {e["task_id"] for e in events}
    requizzed = {e["task_id"] for e in events if e["kind"] == "quiz_regeneration"}
    counts = {"recovered": 0, "not_recovered": 0, "in_progress": 0}
    for t in tasks:
        if t["id"] not in troubled or t["status"] == "skipped":
            continue
        if t["status"] in ("pending", "running"):
            counts["in_progress"] += 1
            continue
        lost_questions = t["id"] in requizzed and bool((t["output"] or {}).get("flags"))
        clean = t["status"] == "done" and not (t["used_fallback"] or t["needed_human"] or lost_questions)
        counts["recovered" if clean else "not_recovered"] += 1
    return counts


def _recovery_text(m: dict[str, Any]) -> str:
    """Describe the recovery metric without claiming anything that has not happened."""
    settled = m["tasks_recovered"] + m["tasks_not_recovered"]
    if settled:
        return f"{m['tasks_recovered']} of {settled}"
    return "In progress" if m["tasks_recovering"] else "Not tested"


def get_readiness_report(objective_id: int | None = None) -> dict[str, Any]:
    """Build the final readiness report and all 5 PS09 evaluation metrics."""
    state = get_state(objective_id)
    obj = state["objective"]
    if not obj:
        return {"objective": None, "metrics": None}

    oid = obj["id"]
    concepts = state["concepts"]
    tasks = state["tasks"]

    active_concepts = [c for c in concepts if not c["skipped"]]
    skipped_concepts = [c["name"] for c in concepts if c["skipped"]]
    mastered = [c for c in active_concepts if c["mastered"]]
    gaps = [
        {"name": c["name"], "mastery": c["mastery"], "due_day": c["due_day"], "hours": c["hours"]}
        for c in active_concepts
        if not c["mastered"]
    ]
    unverified_quizzes = [
        c["name"] for c in active_concepts if c["quiz"] and (not c["quiz_verified"] or c["quiz_flags"])
    ]

    total_weight = sum(int(c["importance"]) for c in active_concepts) or 1
    readiness_score = round(
        sum(int(c["importance"]) * min(1.0, float(c["mastery"]) / config.PASS_THRESHOLD) for c in active_concepts)
        / total_weight,
        3,
    ) if active_concepts else 0.0

    # Student mastery & study-deadline adherence (separate from agent prep!)
    student_mastery_rate = (
        round(len(mastered) / len(active_concepts), 3) if active_concepts else None
    )
    overdue_concepts = [
        c["name"]
        for c in active_concepts
        if not c["mastered"]
        and (
            bool(c.get("was_missed"))
            or (
                not c["studied"]
                and c["due_day"] is not None
                and int(c["due_day"]) < int(obj["current_day"])
            )
            or int(obj["current_day"]) >= int(obj["deadline_day"])
        )
    ]
    study_measured = [c for c in active_concepts if c["mastered"] or c["name"] in overdue_concepts]
    study_on_time = [c for c in study_measured if c["name"] not in overdue_concepts]
    study_deadline_adherence = (
        round(len(study_on_time) / len(study_measured), 3) if study_measured else None
    )

    # 1. Agent autonomous prep completion rate (NOT student mastery!)
    eligible_tasks = [t for t in tasks if t["status"] != "skipped"]
    auto_done = [t for t in eligible_tasks if t["status"] == "done" and not t["needed_human"]]
    done_tasks = [t for t in eligible_tasks if t["status"] == "done"]
    auto_rate = round(len(auto_done) / len(eligible_tasks), 3) if eligible_tasks else None

    # 2. Recovery from problems (None when nothing has gone wrong and finished yet)
    recoveries = db.query("SELECT * FROM recovery_events WHERE objective_id=? ORDER BY id DESC", (oid,))
    resumes = sum(1 for r in recoveries if r["kind"] == "resume")
    retries = sum(1 for r in recoveries if r["kind"] == "retry")
    fallbacks = sum(1 for r in recoveries if r["kind"] == "fallback")
    quiz_regens = sum(1 for r in recoveries if r["kind"] == "quiz_regeneration")
    recovery = _recovery_outcomes(tasks, recoveries)
    settled = recovery["recovered"] + recovery["not_recovered"]
    recovery_rate = round(recovery["recovered"] / settled, 3) if settled else None

    # 3. Scheduling correctness (None / N/A when no tasks have run yet)
    sched_check = planner.check_scheduling_correctness(tasks)

    # 4. Prep deadline adherence (None / N/A when no completed tasks have a due day)
    measured_deadline = [t for t in done_tasks if t["on_time"] is not None]
    on_time_count = sum(1 for t in measured_deadline if t["on_time"])
    prep_adherence_rate = (
        round(on_time_count / len(measured_deadline), 3) if measured_deadline else None
    )

    checks = [e for e in state["mastery_events"] if e["memory_check"]]

    # 5. Human interventions
    interventions = db.query("SELECT * FROM interventions WHERE objective_id=? ORDER BY id DESC", (oid,))

    if not active_concepts:
        verdict = "Preparing study plan"
    elif readiness_score >= 0.85 and not gaps:
        verdict = "Ready to present"
    elif readiness_score >= 0.6:
        verdict = "Mostly ready — close remaining gaps"
    else:
        verdict = "Needs more preparation"

    summary_note: str | None = None
    if auto_rate == 1.0 and active_concepts and len(mastered) == 0:
        summary_note = (
            f"Your study plan is ready ({len(active_concepts)} concepts), and you have mastered "
            f"0/{len(active_concepts)} so far. Take the concept quizzes to measure your readiness."
        )

    report = {
        "objective": obj,
        "verdict": verdict,
        "summary_note": summary_note,
        "readiness_score": readiness_score,
        "mastered_count": len(mastered),
        "active_count": len(active_concepts),
        "student_mastery_rate": student_mastery_rate,
        "overdue_concepts": overdue_concepts,
        "skipped_concepts": skipped_concepts,
        "gaps": gaps,
        "unverified_quizzes": unverified_quizzes,
        "metrics": {
            "autonomous_completion_rate": auto_rate,
            "tasks_auto_done": len(auto_done),
            "tasks_done": len(done_tasks),
            "tasks_total": len(eligible_tasks),
            "recovery_rate": recovery_rate,
            "tasks_recovered": recovery["recovered"],
            "tasks_not_recovered": recovery["not_recovered"],
            "tasks_recovering": recovery["in_progress"],
            "resumes": resumes,
            "retries": retries,
            "fallbacks": fallbacks,
            "quiz_regenerations": quiz_regens,
            "recovery_events_count": len(recoveries),
            "scheduling_correctness_rate": sched_check["rate"],
            "scheduling_checked": sched_check["checked"],
            "scheduling_violations": sched_check["violations"],
            "deadline_adherence_rate": prep_adherence_rate,
            "prep_deadline_adherence_rate": prep_adherence_rate,
            "tasks_on_time": on_time_count,
            "tasks_deadline_measured": len(measured_deadline),
            "study_deadline_adherence_rate": study_deadline_adherence,
            "study_on_time": len(study_on_time),
            "study_deadline_measured": len(study_measured),
            "memory_checks_taken": len(checks),
            "memory_checks_passed": sum(1 for e in checks if e["passed"]),
            "memory_checks_due": sum(1 for c in concepts if c["check_due"]),
            "human_interventions_count": len(interventions),
            "human_interventions": interventions,
        },
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    report["metrics"]["recovery_text"] = _recovery_text(report["metrics"])
    return report


def _fmt_pct(value: float | None, na_label: str = "N/A") -> str:
    return na_label if value is None else f"{value:.0%}"


def format_report_markdown(report: dict[str, Any]) -> str:
    """Render readiness report as downloadable Markdown."""
    if not report.get("objective"):
        return "# Readiness Report\n\nNo objective found."
    obj = report["objective"]
    m = report["metrics"]
    lines = [
        f"# Study Readiness Report — {obj['title']}",
        "",
        f"- **Generated:** {report['generated_at']}",
        f"- **Progress:** Day {obj['current_day']} of {obj['deadline_day']} ({obj['hours_per_day']:.1f} h/day)",
        "",
        "## Readiness Summary",
        "",
        f"- **Readiness Score:** {report['readiness_score']:.0%} — **{report['verdict']}**",
        f"- **Concepts Mastered:** {report['mastered_count']}/{report['active_count']} ({_fmt_pct(report['student_mastery_rate'])})",
        "- **Memory Checks Passed:** "
        + (f"{m['memory_checks_passed']} of {m['memory_checks_taken']}" if m["memory_checks_taken"] else "None taken yet"),
        f"- **Study Deadline Adherence:** {_fmt_pct(m['study_deadline_adherence_rate'], 'N/A (no due concepts yet)')} ({m['study_on_time']}/{m['study_deadline_measured']} on time)",
        f"- **Overdue Unmastered Concepts:** {', '.join(report['overdue_concepts']) or 'None'}",
        f"- **Skipped Concepts:** {', '.join(report['skipped_concepts']) or 'None'}",
    ]
    if report["unverified_quizzes"]:
        lines.append(
            f"- **Quizzes Needing Review Against Paper:** {', '.join(report['unverified_quizzes'])}"
        )
    if report.get("summary_note"):
        lines.extend(["", f"> **Note:** {report['summary_note']}"])
    lines.extend([
        "",
        "## Remaining Gaps",
        "",
    ])
    if report["gaps"]:
        for g in report["gaps"]:
            lines.append(f"- **{g['name']}** — mastery {g['mastery']:.0%}, due day {g['due_day']}, {g['hours']}h")
    else:
        lines.append("- None! All active concepts mastered.")

    lines.extend([
        "",
        "## Agent Reliability",
        "",
        f"- **Tasks finished without help:** {m['tasks_auto_done']} of {m['tasks_total']}",
        f"- **Recovered after a problem:** {m['recovery_text']}",
        f"- **Your decisions and changes:** {m['human_interventions_count']}",
    ])

    if m["human_interventions"]:
        lines.extend(["", "## Plan Changes & Approvals", ""])
        for iv in m["human_interventions"]:
            lines.append(f"- `{iv['kind']}`: {iv['reason']}")
    return "\n".join(lines) + "\n"
