"""Autonomous background task scheduler with dependency enforcement, retries, and resume."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from backend import config, db, digest, llm, planner, sources


def recover_interrupted(objective_id: int | None = None) -> int:
    """Reset any tasks left in 'running' state after an unclean stop/restart."""
    if objective_id is not None:
        rows = db.query(
            "SELECT id, objective_id, kind, concept, run_id FROM tasks WHERE status='running' AND objective_id=?",
            (objective_id,),
        )
    else:
        rows = db.query("SELECT id, objective_id, kind, concept, run_id FROM tasks WHERE status='running'")

    now = time.time()
    for row in rows:
        db.execute(
            "UPDATE tasks SET status='pending', run_after=0, updated_at=? WHERE id=?",
            (now, row["id"]),
        )
        label = f"{row['kind']} ({row['concept']})" if row["concept"] else row["kind"]
        db.record_recovery(
            row["objective_id"],
            "resume",
            f"Resumed interrupted task #{row['id']}: {label}",
            task_id=row["id"],
        )
        db.log(
            f"Recovered interrupted task #{row['id']} ({label}) after restart.",
            objective_id=row["objective_id"],
            category="recovery",
            run_id=row["run_id"],
        )
    return len(rows)


def _sync_skipped_tasks(objective_id: int) -> None:
    """Mark pending tasks for skipped concepts as skipped so they do not burn API calls."""
    skipped_rows = db.query(
        "SELECT name FROM concepts WHERE objective_id=? AND skipped=1", (objective_id,)
    )
    for row in skipped_rows:
        db.execute(
            "UPDATE tasks SET status='skipped', updated_at=? "
            "WHERE objective_id=? AND concept=? AND status='pending'",
            (time.time(), objective_id, row["name"]),
        )


def _get_objective(objective_id: int) -> dict[str, Any] | None:
    return db.query_one("SELECT * FROM objectives WHERE id=?", (objective_id,))


def _get_concepts(objective_id: int) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM concepts WHERE objective_id=? ORDER BY pos ASC", (objective_id,)
    )
    for r in rows:
        r["prereqs"] = json.loads(r["prereqs"])
        r["quiz_flags"] = json.loads(r["quiz_flags"] or "[]")
    return rows


def replan_objective(objective_id: int) -> dict[str, Any]:
    """Recompute concept due days, sync task due days, and propose skips if infeasible."""
    obj = _get_objective(objective_id)
    if not obj:
        return {}
    concepts = _get_concepts(objective_id)
    sched = planner.compute_schedule(
        concepts,
        current_day=int(obj["current_day"]),
        deadline_day=int(obj["deadline_day"]),
        hours_per_day=float(obj["hours_per_day"]),
    )
    now = time.time()
    for name, due_day in sched["due_days"].items():
        db.execute(
            "UPDATE concepts SET due_day=? WHERE objective_id=? AND name=?",
            (due_day, objective_id, name),
        )
        db.execute(
            "UPDATE tasks SET due_day=?, updated_at=? "
            "WHERE objective_id=? AND concept=? AND status IN ('pending', 'running')",
            (due_day, now, objective_id, name),
        )
    db.execute(
        "UPDATE objectives SET shortfall_hours=?, updated_at=? WHERE id=?",
        (sched["shortfall_hours"], now, objective_id),
    )

    proposal = sched["skip_proposal"]
    # Clear stale pending skip proposals that are no longer recommended (e.g. core topics or shortfall resolved)
    stale_skips = db.query(
        "SELECT id, concept FROM approvals WHERE objective_id=? AND kind='skip_concept' AND status='pending'",
        (objective_id,),
    )
    for row in stale_skips:
        if row["concept"] != proposal:
            db.execute(
                "UPDATE approvals SET status='rejected', decision_note=?, resolved_at=? WHERE id=?",
                ("Superseded by replan (no longer a safe skip candidate).", now, row["id"]),
            )

    if proposal:
        existing = db.query_one(
            "SELECT id FROM approvals WHERE objective_id=? AND kind='skip_concept' "
            "AND concept=? AND status='pending'",
            (objective_id, proposal),
        )
        if not existing:
            summary = (
                f"Plan is short by {sched['shortfall_hours']:.1f}h. "
                f"Approve skipping '{proposal}' (lowest-priority optional leaf)?"
            )
            db.execute(
                "INSERT INTO approvals(objective_id, kind, concept, summary, details, status, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    objective_id,
                    "skip_concept",
                    proposal,
                    summary,
                    json.dumps({"shortfall_hours": sched["shortfall_hours"]}),
                    "pending",
                    now,
                ),
            )
            db.log(summary, objective_id=objective_id, level="warning", category="approval")
    elif sched.get("skip_blocked_reason"):
        db.log(
            f"Short by {sched['shortfall_hours']:.1f}h. {sched['skip_blocked_reason']}",
            objective_id=objective_id,
            level="warning",
            category="replan",
        )
    _sync_memory_checks(objective_id)
    offer_calendar(objective_id)
    return sched


def _sync_memory_checks(objective_id: int) -> None:
    """Queue background work for upcoming memory checks and drop checks no longer needed."""
    now = time.time()
    with db.transaction() as con:
        obj = con.execute("SELECT deadline_day FROM objectives WHERE id=?", (objective_id,)).fetchone()
        for c in con.execute("SELECT * FROM concepts WHERE objective_id=?", (objective_id,)).fetchall():
            day = planner.memory_check_day(dict(c), int(obj["deadline_day"]))
            args = (objective_id, c["name"])
            where = "WHERE objective_id=? AND concept=? AND kind='prepare_check'"
            if day is None:
                con.execute(
                    f"UPDATE tasks SET status='skipped', updated_at=? {where} AND status='pending'", (now, *args)
                )
                continue
            con.execute(f"UPDATE tasks SET due_day=? {where} AND status IN ('pending', 'running')", (day, *args))
            queued = con.execute(f"SELECT 1 FROM tasks {where} AND status IN ('pending', 'running')", args).fetchone()
            if not c["check_quiz"] and not queued:
                con.execute(
                    "INSERT INTO tasks(objective_id, kind, concept, status, due_day, max_retries, created_at, "
                    "updated_at) VALUES(?, 'prepare_check', ?, 'pending', ?, ?, ?, ?)",
                    (*args, day, config.MAX_TASK_RETRIES, now, now),
                )


def offer_calendar(objective_id: int) -> None:
    """Keep one pending request to save the current study sessions to a calendar file.

    Asks once lessons are ready, and again only if the plan differs from the last one decided on.
    """
    with db.transaction() as con:
        obj = con.execute("SELECT * FROM objectives WHERE id=?", (objective_id,)).fetchone()
        preparing = con.execute(
            "SELECT 1 FROM tasks WHERE objective_id=? AND status IN ('pending', 'running')", (objective_id,)
        ).fetchone()
        if not obj or preparing:
            return
        concepts = con.execute(
            "SELECT * FROM concepts WHERE objective_id=? ORDER BY pos ASC", (objective_id,)
        ).fetchall()
        day = int(obj["current_day"])
        sessions, unplaced = planner.plan_sessions(
            [dict(c) for c in concepts], day, int(obj["deadline_day"]), float(obj["hours_per_day"])
        )
        history = con.execute(
            "SELECT * FROM approvals WHERE objective_id=? AND kind='change_calendar' ORDER BY id", (objective_id,)
        ).fetchall()
        pending = next((a for a in history if a["status"] == "pending"), None)
        decided = [a for a in history if a["status"] in ("approved", "rejected")]
        saved = [json.loads(a["details"]) for a in decided if a["status"] == "approved"]
        seen = json.loads(decided[-1]["details"]).get("sessions", []) if decided else []

        now = time.time()
        if not sessions or sessions == [s for s in seen if s["day"] >= day]:
            if pending:
                con.execute(
                    "UPDATE approvals SET status='superseded', resolved_at=? WHERE id=?", (now, pending["id"])
                )
            return

        hours = sum(s["hours"] for s in sessions)
        count = f"{len(sessions)} study session{'s' if len(sessions) != 1 else ''} ({hours:g}h)"
        summary = (
            f"Your plan changed. Update the calendar file with {count}?"
            if saved
            else f"Your study plan is ready. Save {count} to a calendar file?"
        )
        if unplaced:
            summary += f" Another {unplaced:g}h does not fit before the deadline and is left out."
        details = {"first_day": day, "sessions": sessions, "unplaced_hours": unplaced}
        if saved and "start_at" in saved[-1]:
            start = datetime.fromisoformat(saved[-1]["start_at"]) + timedelta(days=day - saved[-1]["first_day"])
            details["suggested_start"] = start.isoformat()
        if pending:
            con.execute(
                "UPDATE approvals SET summary=?, details=? WHERE id=?",
                (summary, json.dumps(details), pending["id"]),
            )
        else:
            con.execute(
                "INSERT INTO approvals(objective_id, kind, summary, details, status, created_at) "
                "VALUES(?, 'change_calendar', ?, ?, 'pending', ?)",
                (objective_id, summary, json.dumps(details), now),
            )


def _handle_extract(task: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    raw_concepts = llm.extract_concepts(obj["paper_text"])
    ordered, removed_edges = planner.build_graph(raw_concepts)
    if not ordered:
        raise llm.LLMError("No valid concepts could be extracted.")
    _save_graph_and_tasks(task["id"], obj["id"], ordered, removed_edges)
    return {"concepts": len(ordered), "cycles_removed": len(removed_edges)}


def _save_graph_and_tasks(
    extract_task_id: int,
    objective_id: int,
    ordered: list[dict[str, Any]],
    removed_edges: list[tuple[str, str]],
) -> None:
    for pos, c in enumerate(ordered):
        db.execute(
            "INSERT OR IGNORE INTO concepts(objective_id, name, pos, prereqs, importance, hours) "
            "VALUES(?,?,?,?,?,?)",
            (
                objective_id,
                c["name"],
                pos,
                json.dumps(c["prereqs"]),
                int(c["importance"]),
                float(c["hours"]),
            ),
        )

    for prereq, concept in removed_edges:
        db.log(
            f"Removed cyclic dependency: '{prereq}' -> '{concept}'.",
            objective_id=objective_id,
            level="warning",
            category="graph",
        )

    lesson_task_ids: dict[str, int] = {}
    for c in ordered:
        src_id = db.add_task(
            objective_id,
            "gather_sources",
            concept=c["name"],
            deps=[extract_task_id],
            max_retries=config.MAX_TASK_RETRIES,
        )
        lesson_deps = [src_id] + [
            lesson_task_ids[p] for p in c["prereqs"] if p in lesson_task_ids
        ]
        lesson_id = db.add_task(
            objective_id,
            "prepare_lesson",
            concept=c["name"],
            deps=lesson_deps,
            max_retries=config.MAX_TASK_RETRIES,
        )
        lesson_task_ids[c["name"]] = lesson_id
        db.add_task(
            objective_id,
            "verify_quiz",
            concept=c["name"],
            deps=[lesson_id],
            max_retries=config.MAX_TASK_RETRIES,
        )

    replan_objective(objective_id)
    db.log(
        f"Built prerequisite graph with {len(ordered)} concepts and queued preparation tasks.",
        objective_id=objective_id,
        category="graph",
    )


def _handle_gather_sources(task: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    concept = task["concept"]
    result = sources.gather_open_sources(concept)
    now = time.time()
    for s in result["sources"]:
        db.execute(
            "INSERT INTO sources(objective_id, concept, title, url, snippet, provider, "
            "open_access, relevance, verified, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                obj["id"],
                concept,
                s["title"],
                s["url"],
                s["snippet"],
                s["provider"],
                int(s["open_access"]),
                float(s["relevance"]),
                int(s["verified"]),
                now,
            ),
        )
    if result["needs_user"]:
        summary = (
            f"No open learning source found for '{concept}'. "
            "Provide an open URL in the decision note or approve continuing with paper text only."
        )
        existing = db.query_one(
            "SELECT id FROM approvals WHERE objective_id=? AND kind='missing_source' "
            "AND concept=? AND status='pending'",
            (obj["id"], concept),
        )
        if not existing:
            db.execute(
                "INSERT INTO approvals(objective_id, kind, concept, summary, details, status, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    obj["id"],
                    "missing_source",
                    concept,
                    summary,
                    json.dumps({"paywalled_skipped": result["paywalled_skipped"], "note": result["note"]}),
                    "pending",
                    now,
                ),
            )
        db.log(result["note"], objective_id=obj["id"], level="warning", category="source")
    else:
        db.log(result["note"], objective_id=obj["id"], category="source")
    return {
        "found": len(result["sources"]),
        "paywalled_skipped": result["paywalled_skipped"],
        "needs_user": result["needs_user"],
    }


def _sources_text(objective_id: int, concept: str) -> str:
    rows = db.query(
        "SELECT title, url, snippet FROM sources WHERE objective_id=? AND concept=?",
        (objective_id, concept),
    )
    return "\n".join(f"- {r['title']} ({r['url']}): {r['snippet']}" for r in rows)


def _handle_prepare_lesson(task: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    concept = task["concept"]
    row = db.query_one(
        "SELECT skipped FROM concepts WHERE objective_id=? AND name=?", (obj["id"], concept)
    )
    if not row or row["skipped"]:
        return {"skipped": True}
    pack = llm.generate_study_pack(concept, obj["paper_text"], _sources_text(obj["id"], concept))
    db.execute(
        "UPDATE concepts SET lesson=?, quiz=?, quiz_verified=0, quiz_flags='[]', prepared_day=? "
        "WHERE objective_id=? AND name=?",
        (pack["lesson"], json.dumps(pack["quiz"]), int(obj["current_day"]), obj["id"], concept),
    )
    db.log(f"Study pack drafted for '{concept}'.", objective_id=obj["id"], category="lesson")
    return {"quiz_count": len(pack["quiz"])}


def _source_blob(obj: dict[str, Any], concept: str) -> str:
    """Paper text and verified open sources only.

    Never the generated lesson, so the agent cannot approve its own claims.
    """
    paper_excerpt = (obj["paper_text"] or "").strip()[:10000]
    sources_excerpt = _sources_text(obj["id"], concept).strip()
    return "\n\n".join(part for part in (paper_excerpt, sources_excerpt) if part)


def _verify_questions(
    task: dict[str, Any], obj: dict[str, Any], quiz: list[dict[str, Any]], source_blob: str
) -> tuple[list[dict[str, Any]], list[str], int]:
    """Keep supported questions, rewriting unsupported ones. Returns (kept, flags, rewrites)."""
    concept = task["concept"]
    verified_quiz: list[dict[str, Any]] = []
    flags: list[str] = []
    regenerations = 0

    for idx, item in enumerate(quiz):
        current = item
        ok = False
        last_reason = ""
        for attempt in range(config.MAX_QUIZ_REGEN + 1):
            verdict = llm.verify_quiz_item(current, source_blob, concept)
            if verdict["supported"]:
                ok = True
                break
            last_reason = verdict["reason"] or "Unsupported by paper or sources."
            if attempt < config.MAX_QUIZ_REGEN:
                regenerations += 1
                db.record_recovery(
                    obj["id"],
                    "quiz_regeneration",
                    f"Regenerated Q{idx + 1} for '{concept}' ({last_reason})",
                    task_id=task["id"],
                )
                db.log(
                    f"Quiz Q{idx + 1} for '{concept}' rejected ({last_reason}). Regenerating "
                    f"({attempt + 1}/{config.MAX_QUIZ_REGEN}).",
                    objective_id=obj["id"],
                    level="warning",
                    category="verify",
                )
                current = llm.regenerate_quiz_item(concept, source_blob, current, last_reason)
        if ok:
            verified_quiz.append(current)
        else:
            flags.append(f"Q{idx + 1} discarded after {config.MAX_QUIZ_REGEN} retries: {last_reason}")
            db.log(
                f"Discarded unsupported Q{idx + 1} for '{concept}' after retry limit.",
                objective_id=obj["id"],
                level="warning",
                category="verify",
            )
    return verified_quiz, flags, regenerations


def _handle_verify_quiz(task: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    concept = task["concept"]
    row = db.query_one(
        "SELECT quiz, skipped FROM concepts WHERE objective_id=? AND name=?",
        (obj["id"], concept),
    )
    if not row or row["skipped"] or not row["quiz"]:
        return {"skipped": True}

    quiz = json.loads(row["quiz"])
    source_blob = _source_blob(obj, concept)

    if not source_blob:
        flag = "No paper text or external sources available to independently verify quiz answers."
        db.execute(
            "UPDATE concepts SET quiz_verified=0, quiz_flags=? WHERE objective_id=? AND name=?",
            (json.dumps([flag]), obj["id"], concept),
        )
        db.log(f"Quiz for '{concept}' left unverified: {flag}", objective_id=obj["id"], level="warning", category="verify")
        return {"kept": len(quiz), "regenerated": 0, "verified": False, "flags": [flag]}

    verified_quiz, flags, regenerations = _verify_questions(task, obj, quiz, source_blob)

    all_verified = bool(verified_quiz)
    if not verified_quiz and quiz:
        # Leave unverified flag honestly instead of claiming verified against a fallback checklist
        verified_quiz = llm.fallback_study_pack(concept)["quiz"]
        flags.append("All generated questions lacked source support; replaced with unverified self-check.")

    db.execute(
        "UPDATE concepts SET quiz=?, quiz_verified=?, quiz_flags=? WHERE objective_id=? AND name=?",
        (json.dumps(verified_quiz), int(all_verified), json.dumps(flags), obj["id"], concept),
    )
    db.log(
        f"Checked quiz for '{concept}' against paper & sources: {len(verified_quiz)} kept, "
        f"{regenerations} regenerated.",
        objective_id=obj["id"],
        category="verify",
    )
    return {"kept": len(verified_quiz), "regenerated": regenerations, "verified": all_verified, "flags": flags}


def next_runnable_task(objective_id: int | None = None) -> dict[str, Any] | None:
    """Select the next pending task whose dependencies are all done/skipped."""
    if objective_id is not None:
        _sync_skipped_tasks(objective_id)
        pending = db.query(
            "SELECT * FROM tasks WHERE objective_id=? AND status='pending' AND run_after<=? "
            "ORDER BY COALESCE(due_day, 9999) ASC, id ASC",
            (objective_id, time.time()),
        )
        all_tasks = db.query("SELECT id, status FROM tasks WHERE objective_id=?", (objective_id,))
    else:
        for obj_row in db.query("SELECT id FROM objectives"):
            _sync_skipped_tasks(obj_row["id"])
        pending = db.query(
            "SELECT * FROM tasks WHERE status='pending' AND run_after<=? "
            "ORDER BY COALESCE(due_day, 9999) ASC, id ASC",
            (time.time(),),
        )
        all_tasks = db.query("SELECT id, status FROM tasks")

    finished = {t["id"] for t in all_tasks if t["status"] in ("done", "skipped")}
    for task in pending:
        deps = json.loads(task["deps"] or "[]")
        if set(deps) <= finished:
            return task
    return None


def _finish_task(
    task: dict[str, Any], obj: dict[str, Any], output: dict[str, Any], used_fallback: bool = False
) -> None:
    now = time.time()
    completed_day = int(obj["current_day"])
    due_day = task["due_day"]
    on_time = 1 if (due_day is None or completed_day <= int(due_day)) else 0
    db.execute(
        "UPDATE tasks SET status='done', completed_day=?, on_time=?, used_fallback=?, "
        "output=?, error=NULL, updated_at=? WHERE id=?",
        (completed_day, on_time, int(used_fallback), json.dumps(output), now, task["id"]),
    )


def _handle_prepare_check(task: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    """Write and verify new questions for an upcoming memory check."""
    concept = task["concept"]
    row = db.query_one("SELECT * FROM concepts WHERE objective_id=? AND name=?", (obj["id"], concept))
    if not row or row["skipped"] or row["passed_day"] is None:
        return {"skipped": True}
    seen = [q["q"] for q in json.loads(row["quiz"] or "[]")]
    quiz = llm.generate_memory_check(concept, obj["paper_text"], _sources_text(obj["id"], concept), seen)
    source_blob = _source_blob(obj, concept)
    flags: list[str] = []
    if source_blob:
        quiz, flags, _ = _verify_questions(task, obj, quiz, source_blob)
        if not quiz:
            raise llm.LLMError("No memory check question was supported by the paper or sources.")
    _save_check(obj["id"], concept, quiz, verified=bool(source_blob))
    db.log(f"Memory check ready for '{concept}'.", objective_id=obj["id"], category="memory")
    return {"quiz_count": len(quiz), "verified": bool(source_blob), "flags": flags}


def _save_check(objective_id: int, concept: str, questions: list[dict[str, Any]], verified: bool) -> None:
    # If the concept lost its mastery while this ran, the check is no longer wanted.
    db.execute(
        "UPDATE concepts SET check_quiz=? WHERE objective_id=? AND name=? AND passed_day IS NOT NULL",
        (json.dumps({"questions": questions, "verified": verified}), objective_id, concept),
    )


def _apply_fallback(task: dict[str, Any], obj: dict[str, Any], err_msg: str) -> bool:
    """Apply deterministic fallback when retries are exhausted, if available."""
    if task["kind"] == "extract":
        ordered, removed = planner.build_graph(llm.fallback_concepts())
        _save_graph_and_tasks(task["id"], obj["id"], ordered, removed)
        _finish_task(task, obj, {"fallback": True, "concepts": len(ordered)}, used_fallback=True)
        db.record_recovery(
            obj["id"],
            "fallback",
            f"Used fallback concept list for task #{task['id']} after error: {err_msg}",
            task_id=task["id"],
        )
        db.log(
            f"Task #{task['id']} exhausted retries; used fallback concept plan.",
            objective_id=obj["id"],
            level="warning",
            category="fallback",
        )
        return True

    if task["kind"] == "prepare_lesson":
        pack = llm.fallback_study_pack(task["concept"])
        db.execute(
            "UPDATE concepts SET lesson=?, quiz=?, quiz_verified=0, quiz_flags=?, prepared_day=? "
            "WHERE objective_id=? AND name=?",
            (
                pack["lesson"],
                json.dumps(pack["quiz"]),
                json.dumps(["Fallback study pack used after repeated AI errors."]),
                int(obj["current_day"]),
                obj["id"],
                task["concept"],
            ),
        )
        _finish_task(task, obj, {"fallback": True}, used_fallback=True)
        db.record_recovery(
            obj["id"],
            "fallback",
            f"Used fallback study pack for '{task['concept']}' after error: {err_msg}",
            task_id=task["id"],
        )
        db.log(
            f"Task #{task['id']} ({task['concept']}) exhausted retries; used fallback guide.",
            objective_id=obj["id"],
            level="warning",
            category="fallback",
        )
        return True

    if task["kind"] == "prepare_check":
        row = db.query_one(
            "SELECT quiz, quiz_verified FROM concepts WHERE objective_id=? AND name=?", (obj["id"], task["concept"])
        )
        _save_check(obj["id"], task["concept"], json.loads(row["quiz"]), verified=bool(row["quiz_verified"]))
        _finish_task(task, obj, {"fallback": True}, used_fallback=True)
        detail = f"Reused the original quiz as the memory check for '{task['concept']}' after error: {err_msg}"
        db.record_recovery(obj["id"], "fallback", detail, task_id=task["id"])
        db.log(detail, objective_id=obj["id"], level="warning", category="fallback")
        return True
    return False


def step(objective_id: int | None = None) -> bool:
    """Run at most one ready task. Returns True if a task was executed."""
    task = next_runnable_task(objective_id)
    if not task:
        return False
    if not db.claim_task(task["id"]):
        return False

    if task["run_id"] is not None:
        digest.execute_task(task)
        return True

    obj = _get_objective(task["objective_id"])
    if not obj:
        db.execute("UPDATE tasks SET status='skipped', updated_at=? WHERE id=?", (time.time(), task["id"]))
        return True

    try:
        if task["kind"] == "extract":
            out = _handle_extract(task, obj)
        elif task["kind"] == "gather_sources":
            out = _handle_gather_sources(task, obj)
        elif task["kind"] == "prepare_lesson":
            out = _handle_prepare_lesson(task, obj)
        elif task["kind"] == "verify_quiz":
            out = _handle_verify_quiz(task, obj)
        elif task["kind"] == "prepare_check":
            out = _handle_prepare_check(task, obj)
        else:
            raise ValueError(f"Unknown task kind: {task['kind']}")
        # Re-read objective in case handler changed day/shortfall
        fresh_obj = _get_objective(obj["id"]) or obj
        _finish_task(task, fresh_obj, out)
    except Exception as exc:
        err_msg = config.redact_secrets(str(exc))
        retries = int(task["retries"]) + 1
        max_retries = int(task["max_retries"])
        if retries < max_retries:
            backoff = min(2 ** retries, 10)
            db.execute(
                "UPDATE tasks SET status='pending', retries=?, run_after=?, error=?, updated_at=? "
                "WHERE id=?",
                (retries, time.time() + backoff, err_msg, time.time(), task["id"]),
            )
            db.record_recovery(
                obj["id"],
                "retry",
                f"Retrying task #{task['id']} ({retries}/{max_retries}) in {backoff}s: {err_msg}",
                task_id=task["id"],
            )
            db.log(
                f"Task #{task['id']} failed ({err_msg}). Retry {retries}/{max_retries} in {backoff}s.",
                objective_id=obj["id"],
                level="warning",
                category="retry",
            )
        else:
            if not _apply_fallback(task, obj, err_msg):
                db.execute(
                    "UPDATE tasks SET status='failed', retries=?, error=?, updated_at=? WHERE id=?",
                    (retries, err_msg, time.time(), task["id"]),
                )
                db.record_recovery(
                    obj["id"],
                    "failed",
                    f"Task #{task['id']} failed permanently: {err_msg}",
                    task_id=task["id"],
                )
                db.log(
                    f"Task #{task['id']} failed after {retries} attempts. Needs your attention.",
                    objective_id=obj["id"],
                    level="error",
                    category="error",
                )
    offer_calendar(obj["id"])
    return True


def tick() -> bool:
    """One pass of the worker loop: start any digest that is due, then run one ready task."""
    started = digest.start_due_runs()
    return step() or started > 0


class BackgroundScheduler:
    """Daemon thread running the scheduler loop cleanly inside the FastAPI server."""

    def __init__(self, poll_interval: float = 1.0) -> None:
        self.poll_interval = poll_interval
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        recover_interrupted()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tutor-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                worked = tick()
            except Exception as exc:
                db.log(f"Scheduler loop error: {config.redact_secrets(str(exc))}", level="error")
                worked = False
            self._stop_event.wait(0.4 if worked else self.poll_interval)
