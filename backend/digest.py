"""Scheduled research summaries: recurring schedules, their runs, and the tasks inside a run.

One run is a small task graph executed by the shared background worker:

    search_openalex + search_arxiv -> rank_papers -> summarize_paper (x N) -> compile_digest

Each task's results are committed in the same transaction that marks the task done, so a crash
can only ever cause a task to be repeated in full, never half-applied. See
docs/SCHEDULED_DIGEST_PLAN.md for the reasoning.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import requests

from backend import config, db, llm, schedule, sources

DAY_SECONDS = 24 * 60 * 60
SEARCH_PROVIDERS = {"search_openalex": "OpenAlex", "search_arxiv": "arXiv"}

Commit = Callable[[sqlite3.Connection], None]
Result = tuple[dict[str, Any], Commit | None]


class RunFailed(RuntimeError):
    """The run cannot produce an honest report, so retrying this task would not help."""


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------

def create_digest(
    topic: str,
    time_of_day: str,
    timezone: str,
    weekday: int | None = 0,
    lookback_days: int = 7,
    max_papers: int = 5,
    now: float | None = None,
) -> dict[str, Any]:
    """Save a recurring research summary. weekday None means every day."""
    now = time.time() if now is None else now
    clean_topic = " ".join((topic or "").split())
    if not sources.topic_terms(clean_topic) or len(clean_topic) > 200:
        raise ValueError("Enter a topic of up to 200 characters.")
    if weekday is not None and not 0 <= weekday <= 6:
        raise ValueError("Weekday must be 0 (Monday) to 6 (Sunday).")
    if not 1 <= lookback_days <= config.DIGEST_MAX_WINDOW_DAYS:
        raise ValueError(f"Look back between 1 and {config.DIGEST_MAX_WINDOW_DAYS} days.")
    if not 1 <= max_papers <= 10:
        raise ValueError("Choose between 1 and 10 papers per report.")
    hour, minute = schedule.parse_time(time_of_day)
    zone = str(schedule.get_zone(timezone))
    next_run_at = schedule.next_run_after(now, weekday, hour, minute, zone)

    digest_id = db.execute(
        "INSERT INTO digests(topic, weekday, hour, minute, timezone, lookback_days, max_papers, "
        "next_run_at, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (clean_topic, weekday, hour, minute, zone, lookback_days, max_papers, next_run_at, now),
    )
    return get_digest(digest_id)


def pause_digest(digest_id: int) -> dict[str, Any]:
    """Stop future runs. A run already in progress is allowed to finish."""
    _require_digest(digest_id)
    db.execute("UPDATE digests SET status='paused', next_run_at=NULL WHERE id=?", (digest_id,))
    return get_digest(digest_id)


def resume_digest(digest_id: int, now: float | None = None) -> dict[str, Any]:
    digest = _require_digest(digest_id)
    if digest["status"] == "paused":
        db.execute(
            "UPDATE digests SET status='active', next_run_at=? WHERE id=? AND status='paused'",
            (_next_slot(digest, time.time() if now is None else now), digest_id),
        )
    return get_digest(digest_id)


def _require_digest(digest_id: int) -> dict[str, Any]:
    digest = db.query_one("SELECT * FROM digests WHERE id=?", (digest_id,))
    if not digest:
        raise ValueError("Research summary not found.")
    return digest


def _next_slot(digest: dict[str, Any], after: float) -> float:
    return schedule.next_run_after(
        after, digest["weekday"], digest["hour"], digest["minute"], digest["timezone"]
    )


# ---------------------------------------------------------------------------
# Starting runs
# ---------------------------------------------------------------------------

def start_due_runs(now: float | None = None) -> int:
    """Start one run for every schedule whose time has come. Safe with several workers."""
    now = time.time() if now is None else now
    due = db.query("SELECT * FROM digests WHERE status='active' AND next_run_at<=?", (now,))
    started = 0
    for digest in due:
        slot = float(digest["next_run_at"])
        late = now - slot > config.DIGEST_CATCH_UP_AFTER_SECONDS
        with db.transaction() as con:
            if _has_active_run(con, digest["id"]):
                continue  # Stays due, so it starts once the current run ends.
            claimed = con.execute(
                "UPDATE digests SET next_run_at=? WHERE id=? AND status='active' AND next_run_at=?",
                (_next_slot(digest, now), digest["id"], slot),
            )
            if claimed.rowcount != 1:
                continue  # Another worker took this slot.
            run_id = _insert_run(con, digest, "catch_up" if late else "schedule", slot, now)
        started += 1
        note = " It was missed while the worker was unavailable, so this run catches up." if late else ""
        db.log(f"Scheduled run started for '{digest['topic']}'.{note}", category="digest", run_id=run_id)
    return started


def run_now(digest_id: int, now: float | None = None) -> dict[str, Any]:
    """Start a run by hand without changing the schedule."""
    now = time.time() if now is None else now
    digest = _require_digest(digest_id)
    with db.transaction() as con:
        if _has_active_run(con, digest_id):
            raise ValueError("A run is already in progress for this topic.")
        run_id = _insert_run(con, digest, "manual", now, now)
    db.log(f"Run started by hand for '{digest['topic']}'.", category="digest", run_id=run_id)
    return get_digest(digest_id)


def _has_active_run(con: sqlite3.Connection, digest_id: int) -> bool:
    row = con.execute(
        "SELECT 1 FROM digest_runs WHERE digest_id=? AND status='running'", (digest_id,)
    ).fetchone()
    return row is not None


def _insert_run(
    con: sqlite3.Connection, digest: dict[str, Any], trigger: str, slot: float, now: float
) -> int:
    # Continue from the last run where every source answered, so a failed week is not lost.
    covered_until = con.execute(
        "SELECT MAX(window_end) FROM digest_runs WHERE digest_id=? AND status='done' AND full_coverage=1",
        (digest["id"],),
    ).fetchone()[0]
    if covered_until is None:
        first = con.execute(
            "SELECT MIN(window_start) FROM digest_runs WHERE digest_id=?", (digest["id"],)
        ).fetchone()[0]
        window_start = now - digest["lookback_days"] * DAY_SECONDS
        if first is not None:
            window_start = min(window_start, first)
    else:
        window_start = covered_until - config.DIGEST_OVERLAP_DAYS * DAY_SECONDS
    window_start = max(window_start, now - config.DIGEST_MAX_WINDOW_DAYS * DAY_SECONDS)

    run_id = con.execute(
        "INSERT INTO digest_runs(digest_id, trigger, scheduled_for, window_start, window_end, "
        "deadline_at, started_at) VALUES(?,?,?,?,?,?,?)",
        (digest["id"], trigger, slot, window_start, now, slot + config.DIGEST_DEADLINE_SECONDS, now),
    ).lastrowid
    searches = [_insert_task(con, run_id, kind) for kind in SEARCH_PROVIDERS]
    _insert_task(con, run_id, "rank_papers", deps=searches)
    return int(run_id)


def _insert_task(
    con: sqlite3.Connection, run_id: int, kind: str, deps: list[int] | None = None, paper_key: str | None = None
) -> int:
    now = time.time()
    cur = con.execute(
        "INSERT INTO tasks(objective_id, run_id, kind, concept, deps, max_retries, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (
            db.NO_OBJECTIVE,
            run_id,
            kind,
            paper_key,
            json.dumps(deps or []),
            len(config.DIGEST_RETRY_DELAYS) + 1,
            now,
            now,
        ),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# Task handlers. Each returns (output, commit). `fallback` is None on a normal attempt, or the
# last error once retries are used up, when the handler must do its best without the failing part.
# Handlers must not call db.* inside `commit`: it already holds the write lock.
# ---------------------------------------------------------------------------

def _search(task: dict[str, Any], run: dict[str, Any], digest: dict[str, Any], fallback: str | None) -> Result:
    provider = SEARCH_PROVIDERS[task["kind"]]
    if fallback is not None:
        return {"papers": [], "unavailable": fallback}, None
    if db.pop_flag("fail_next_source", False):
        raise RuntimeError(f"Injected {provider} failure (demo).")

    start, end = schedule.utc_date(run["window_start"]), schedule.utc_date(run["window_end"])
    if not live_search():
        papers = sources.sample_recent_papers(digest["topic"], provider, end)
    elif provider == "OpenAlex":
        papers = sources.search_recent_openalex(digest["topic"], start, end, config.DIGEST_SEARCH_LIMIT)
    else:
        papers = sources.search_recent_arxiv(digest["topic"], start, end, config.DIGEST_SEARCH_LIMIT)
    db.log(f"{provider}: found {len(papers)} paper(s) from {start} to {end}.", category="digest", run_id=run["id"])
    return {"papers": papers}, None


def live_search() -> bool:
    """Paper search needs no key, so digests use it unless sample data was asked for explicitly."""
    return config.search_setting() != "mock"


def _paper_key(title: str) -> str:
    return re.sub(r"\W+", "", title.casefold()) or title


def _keyword_relevance(topic: str, paper: dict[str, Any]) -> dict[str, Any]:
    terms = sources.topic_terms(topic)
    title = paper["title"].casefold()
    text = f"{title} {paper['abstract'].casefold()}"
    in_title = sum(term in title for term in terms)
    in_text = sum(term in text for term in terms)
    score = (0.7 * in_text + 0.3 * in_title) / len(terms)
    return {"score": round(score, 2), "reason": f"Contains {in_text} of {len(terms)} topic words."}


def _rank(task: dict[str, Any], run: dict[str, Any], digest: dict[str, Any], fallback: str | None) -> Result:
    searches = _search_outputs(run["id"])
    down = [name for name, out in searches.items() if "unavailable" in out]
    if len(down) == len(searches):
        reasons = "; ".join(f"{name}: {searches[name]['unavailable']}" for name in down)
        raise RunFailed(f"No paper source could be reached ({reasons}). The next run will cover this period.")

    seen = {
        row["paper_key"]
        for row in db.query(
            "SELECT p.paper_key FROM digest_papers p JOIN digest_runs r ON r.id=p.run_id "
            "WHERE p.digest_id=? AND r.status='done'",
            (digest["id"],),
        )
    }
    candidates: dict[str, dict[str, Any]] = {}
    for out in searches.values():
        for position, paper in enumerate(out["papers"]):
            key = _paper_key(paper["title"])
            if key in seen:
                continue
            known = candidates.get(key)
            if known is None or (paper["abstract"] and not known["abstract"]):
                candidates[key] = {**paper, "key": key, "position": position}
    papers = list(candidates.values())

    use_ai = bool(papers) and fallback is None and not config.is_mock_mode()
    scores = (
        llm.rank_papers(digest["topic"], papers)
        if use_ai
        else [_keyword_relevance(digest["topic"], p) for p in papers]
    )
    for paper, scored in zip(papers, scores, strict=True):
        paper["score"], paper["reason"] = scored["score"], scored["reason"]
    papers.sort(key=lambda p: (-p["score"], p["position"]))
    relevant = [p for p in papers if p["score"] >= config.DIGEST_MIN_RELEVANCE]
    selected = {p["key"] for p in relevant[: digest["max_papers"]]}
    also = {p["key"] for p in relevant} - selected

    def commit(con: sqlite3.Connection) -> None:
        summary_tasks = []
        for p in papers:
            decision = "selected" if p["key"] in selected else "also_relevant" if p["key"] in also else "rejected"
            con.execute(
                "INSERT INTO digest_papers(run_id, digest_id, paper_key, title, url, abstract, published, "
                "provider, relevance, reason, decision) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run["id"], digest["id"], p["key"], p["title"], p["url"], p["abstract"],
                    p["published"], p["provider"], p["score"], p["reason"], decision,
                ),
            )
            if decision == "selected":
                summary_tasks.append(
                    _insert_task(con, run["id"], "summarize_paper", deps=[task["id"]], paper_key=p["key"])
                )
        _insert_task(con, run["id"], "compile_digest", deps=summary_tasks or [task["id"]])

    db.log(
        f"{len(papers)} new paper(s) checked, {len(selected)} chosen for the report.",
        category="digest",
        run_id=run["id"],
    )
    return {"checked": len(papers), "selected": len(selected), "ranked_by": "ai" if use_ai else "topic words"}, commit


def _search_outputs(run_id: int) -> dict[str, dict[str, Any]]:
    rows = db.query(
        "SELECT kind, output FROM tasks WHERE run_id=? AND kind IN ('search_openalex', 'search_arxiv') ORDER BY id",
        (run_id,),
    )
    return {SEARCH_PROVIDERS[r["kind"]]: json.loads(r["output"]) for r in rows}


def _excerpt(abstract: str, max_chars: int = 350) -> str:
    text = " ".join(abstract.split())
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "..."


def _summarize(task: dict[str, Any], run: dict[str, Any], digest: dict[str, Any], fallback: str | None) -> Result:
    paper = db.query_one(
        "SELECT * FROM digest_papers WHERE run_id=? AND paper_key=?", (run["id"], task["concept"])
    )
    if not paper["abstract"]:
        kind, summary = "none", "No abstract was available, so this paper was not summarized."
    elif fallback is not None or config.is_mock_mode():
        kind, summary = "excerpt", _excerpt(paper["abstract"])
    else:
        kind, summary = "ai", llm.summarize_paper(digest["topic"], paper["title"], paper["abstract"])

    def commit(con: sqlite3.Connection) -> None:
        con.execute(
            "UPDATE digest_papers SET summary=?, summary_kind=? WHERE id=?", (summary, kind, paper["id"])
        )

    return {"summary_kind": kind}, commit


def _compile(task: dict[str, Any], run: dict[str, Any], digest: dict[str, Any], fallback: str | None) -> Result:
    papers = db.query("SELECT * FROM digest_papers WHERE run_id=? ORDER BY relevance DESC, id", (run["id"],))
    ai_summaries = [p["summary"] for p in papers if p["summary_kind"] == "ai"]
    overview = None
    if len(ai_summaries) >= 2 and fallback is None:
        overview = llm.summarize_digest(digest["topic"], ai_summaries)
    down = [name for name, out in _search_outputs(run["id"]).items() if "unavailable" in out]
    rank_output = json.loads(
        db.query_one("SELECT output FROM tasks WHERE run_id=? AND kind='rank_papers'", (run["id"],))["output"]
    )
    report = render_report(digest, run, papers, overview, down, rank_output["ranked_by"])

    def commit(con: sqlite3.Connection) -> None:
        con.execute(
            "UPDATE digest_runs SET status='done', report=?, full_coverage=?, finished_at=? WHERE id=?",
            (report, int(not down), time.time(), run["id"]),
        )

    return {"papers": sum(p["decision"] == "selected" for p in papers)}, commit


HANDLERS = {
    "search_openalex": _search,
    "search_arxiv": _search,
    "rank_papers": _rank,
    "summarize_paper": _summarize,
    "compile_digest": _compile,
}


# ---------------------------------------------------------------------------
# Running one task
# ---------------------------------------------------------------------------

def execute_task(task: dict[str, Any]) -> None:
    """Run one claimed digest task, then finish, retry, fall back, or fail its run."""
    run = db.query_one("SELECT * FROM digest_runs WHERE id=?", (task["run_id"],))
    digest = db.query_one("SELECT * FROM digests WHERE id=?", (run["digest_id"],)) if run else None
    if not run or not digest or run["status"] != "running":
        db.execute("UPDATE tasks SET status='skipped', updated_at=? WHERE id=?", (time.time(), task["id"]))
        return
    try:
        _attempt(task, run, digest, fallback=None)
        return
    except RunFailed as exc:
        _fail_run(task, run, str(exc))
        return
    except Exception as exc:
        error = _describe_error(exc)

    attempts = int(task["retries"]) + 1
    if attempts < int(task["max_retries"]):
        delay = config.DIGEST_RETRY_DELAYS[min(attempts, len(config.DIGEST_RETRY_DELAYS)) - 1]
        db.execute(
            "UPDATE tasks SET status='pending', retries=?, run_after=?, error=?, updated_at=? WHERE id=?",
            (attempts, time.time() + delay, error, time.time(), task["id"]),
        )
        db.log(
            f"{task['kind']} failed ({error}). Trying again in {delay}s.",
            level="warning", category="retry", run_id=run["id"],
        )
        return

    task["retries"] = attempts
    try:
        _attempt(task, run, digest, fallback=error)
        db.log(
            f"{task['kind']} still failing after {attempts} attempts; continued without it ({error}).",
            level="warning", category="fallback", run_id=run["id"],
        )
    except Exception as exc:
        _fail_run(task, run, _describe_error(exc))


def _attempt(task: dict[str, Any], run: dict[str, Any], digest: dict[str, Any], fallback: str | None) -> None:
    output, commit = HANDLERS[task["kind"]](task, run, digest, fallback)
    with db.transaction() as con:
        if commit:
            commit(con)
        con.execute(
            "UPDATE tasks SET status='done', output=?, used_fallback=?, retries=?, error=?, updated_at=? WHERE id=?",
            (json.dumps(output), int(fallback is not None), task["retries"], fallback, time.time(), task["id"]),
        )


def _fail_run(task: dict[str, Any], run: dict[str, Any], error: str) -> None:
    now = time.time()
    with db.transaction() as con:
        con.execute(
            "UPDATE tasks SET status='failed', error=?, updated_at=? WHERE id=?", (error, now, task["id"])
        )
        con.execute(
            "UPDATE tasks SET status='skipped', updated_at=? WHERE run_id=? AND status='pending'", (now, run["id"])
        )
        con.execute(
            "UPDATE digest_runs SET status='failed', error=?, finished_at=? WHERE id=?", (error, now, run["id"])
        )
    db.log(f"Run failed: {error}", level="error", category="digest", run_id=run["id"])


def _describe_error(exc: Exception) -> str:
    # Network errors quote the full request address, which can include the contact email.
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"the service answered with HTTP {exc.response.status_code}"
    if isinstance(exc, requests.Timeout):
        return "the service took too long to answer"
    if isinstance(exc, requests.RequestException):
        return "the service could not be reached"
    return config.redact_secrets(str(exc)) or type(exc).__name__


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _plain(text: str) -> str:
    """Make outside text safe to place in Markdown: no tags, links or formatting."""
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", html.unescape(text or ""))
    return re.sub(r"([\\`*_\[\]<>#|$~])", r"\\\1", " ".join(text.split()))


def _link(paper: dict[str, Any]) -> str:
    return f"[{_plain(paper['title'])}]({quote(paper['url'], safe=':/?&=%#+,;@~.-_')})"


def render_report(
    digest: dict[str, Any],
    run: dict[str, Any],
    papers: list[dict[str, Any]],
    overview: str | None,
    sources_down: list[str],
    ranked_by: str,
) -> str:
    selected = [p for p in papers if p["decision"] == "selected"]
    also = [p for p in papers if p["decision"] == "also_relevant"]
    lines = [
        f"# Research summary: {_plain(digest['topic'])}",
        "",
        f"- **Period searched:** {schedule.utc_date(run['window_start'])} to {schedule.utc_date(run['window_end'])}",
        f"- **New papers checked:** {len(papers)}",
        f"- **In this report:** {len(selected)}",
        "",
    ]
    if sources_down:
        lines += [
            f"> **Partial coverage:** {', '.join(sources_down)} could not be reached. "
            "The next run will search this period again.",
            "",
        ]
    if not live_search():
        lines += ["> **Sample data:** these are not real papers (`SEARCH_PROVIDER=mock`).", ""]
    if overview:
        lines += ["## Overview", "", _plain(overview), ""]
    if not selected:
        lines += ["No new relevant papers were found in this period.", ""]
    else:
        lines += ["## Papers", ""]
    for number, p in enumerate(selected, 1):
        label = "**From the abstract:** " if p["summary_kind"] == "excerpt" else ""
        lines += [
            f"### {number}. {_link(p)}",
            "",
            f"{p['provider']} | published {_plain(p['published']) or 'date unknown'} | relevance {p['relevance']:.0%}",
            "",
            f"{label}{_plain(p['summary'])}",
            "",
            f"Why it was chosen: {_plain(p['reason'])}",
            "",
        ]
    if also:
        lines += ["## Also relevant", ""] + [f"- {_link(p)}" for p in also] + [""]
    lines += [
        "---",
        "",
        f"Papers were ranked by {'AI' if ranked_by == 'ai' else 'matching topic words, without AI'}. "
        "Everything here is based on titles and abstracts, not full papers.",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Reading state
# ---------------------------------------------------------------------------

def list_digests() -> list[dict[str, Any]]:
    return [get_digest(row["id"]) for row in db.query("SELECT id FROM digests ORDER BY id DESC")]


def get_digest(digest_id: int, run_limit: int = 10) -> dict[str, Any]:
    digest = _require_digest(digest_id)
    zone = digest["timezone"]
    day = "Every day" if digest["weekday"] is None else f"Every {schedule.WEEKDAYS[digest['weekday']]}"
    digest["schedule_text"] = f"{day} at {digest['hour']:02d}:{digest['minute']:02d} ({zone})"
    digest["next_run_local"] = schedule.format_local(digest["next_run_at"], zone)
    digest["runs"] = db.query(
        "SELECT * FROM digest_runs WHERE digest_id=? ORDER BY id DESC LIMIT ?", (digest_id, run_limit)
    )
    for run in digest["runs"]:
        run["full_coverage"] = bool(run["full_coverage"])
        run["scheduled_local"] = schedule.format_local(run["scheduled_for"], zone)
        run["finished_local"] = schedule.format_local(run["finished_at"], zone)
        run["tasks"] = db.query(
            "SELECT id, kind, status, retries, used_fallback, error FROM tasks WHERE run_id=? ORDER BY id",
            (run["id"],),
        )
        run["logs"] = db.query(
            "SELECT at, level, message FROM logs WHERE run_id=? ORDER BY id DESC LIMIT 30", (run["id"],)
        )
    digest["metrics"] = _metrics(digest_id)
    return digest


def get_report(run_id: int) -> str:
    run = db.query_one("SELECT report FROM digest_runs WHERE id=?", (run_id,))
    if not run or not run["report"]:
        raise ValueError("This run has no report.")
    return run["report"]


def list_suggested_papers(limit: int = 10) -> list[dict[str, Any]]:
    """Return the most recent unique papers selected by scheduled research digests."""
    rows = db.query(
        """
        SELECT p.id, p.run_id, p.digest_id, d.topic, p.paper_key, p.title, p.url,
               p.abstract, p.published, p.provider, p.relevance, p.reason, p.summary
        FROM digest_papers p
        JOIN digests d ON d.id = p.digest_id
        WHERE p.decision = 'selected'
        ORDER BY p.id DESC
        LIMIT ?
        """,
        (max(limit * 3, 20),),
    )
    seen: set[str] = set()
    papers: list[dict[str, Any]] = []
    for row in rows:
        key = row["paper_key"]
        if key in seen:
            continue
        seen.add(key)
        papers.append(row)
        if len(papers) >= limit:
            break
    return papers


def _metrics(digest_id: int) -> dict[str, dict[str, int]]:
    """Counts as {good, total}. A total of 0 means no data yet, not 100%."""
    runs = db.query("SELECT * FROM digest_runs WHERE digest_id=? AND status!='running'", (digest_id,))
    timed = [r for r in runs if r["trigger"] != "manual"]
    # A task had trouble if it was retried or was interrupted by a restart.
    troubled = db.query(
        "SELECT t.status, t.used_fallback FROM tasks t JOIN digest_runs r ON r.id=t.run_id "
        "WHERE r.digest_id=? AND t.status IN ('done', 'failed') AND (t.retries>0 OR t.status='failed' "
        "OR EXISTS (SELECT 1 FROM recovery_events e WHERE e.task_id=t.id))",
        (digest_id,),
    )
    manual = db.query_one(
        "SELECT COUNT(*) AS n FROM digest_runs WHERE digest_id=? AND trigger='manual'", (digest_id,)
    )["n"]
    return {
        "completed": {"good": sum(r["status"] == "done" for r in runs), "total": len(runs)},
        "on_time": {
            "good": sum(r["status"] == "done" and r["finished_at"] <= r["deadline_at"] for r in timed),
            "total": len(timed),
        },
        "recovered": {
            "good": sum(t["status"] == "done" and not t["used_fallback"] for t in troubled),
            "total": len(troubled),
        },
        "manual_runs": {"good": manual, "total": manual},
    }
