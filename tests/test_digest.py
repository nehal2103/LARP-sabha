"""Tests for scheduled research summaries: firing, recovery, coverage, and honest reports."""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest
import requests
from fastapi import HTTPException

from backend import api, config, db, digest, llm, scheduler, service, sources

WEEK = 7 * 86400


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "digest.db")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("SEARCH_PROVIDER", "auto")
    db.init_db()


@pytest.fixture
def papers(temp_db, monkeypatch):
    """Stand-in paper services. Tests edit the lists, or set a value to an exception."""
    found = {"OpenAlex": [_paper("Graph learning at scale")], "arXiv": [_paper("Graph learning for maps")], "calls": []}

    def fake(provider):
        def search(topic, start, end, limit):
            found["calls"].append((provider, start, end))
            if isinstance(found[provider], Exception):
                raise found[provider]
            return [{**p, "provider": provider} for p in found[provider]]

        return search

    monkeypatch.setattr(sources, "search_recent_openalex", fake("OpenAlex"))
    monkeypatch.setattr(sources, "search_recent_arxiv", fake("arXiv"))
    return found


def _paper(title, abstract="A study of graph learning methods.", url="https://example.org/p"):
    return {"title": title, "url": url, "abstract": abstract, "published": "2026-12-20"}


def _schedule(**kwargs):
    return digest.create_digest(**{"topic": "graph learning", "time_of_day": "09:00", "timezone": "UTC", **kwargs})


def _finish(limit=60):
    """Run every ready task, skipping over retry waits."""
    for _ in range(limit):
        db.execute("UPDATE tasks SET run_after=0")
        if not scheduler.step():
            return
    raise AssertionError("Tasks did not finish")


def _latest(digest_id):
    return digest.get_digest(digest_id)["runs"][0]


# --- starting runs ---------------------------------------------------------

def test_nothing_starts_before_its_time(papers):
    d = _schedule()
    assert digest.start_due_runs(d["next_run_at"] - 1) == 0
    assert digest.get_digest(d["id"])["runs"] == []


def test_due_run_completes_alone_and_schedules_the_next_week(papers):
    d = _schedule()
    assert digest.start_due_runs(d["next_run_at"]) == 1
    _finish()
    after = digest.get_digest(d["id"])
    run = after["runs"][0]
    assert run["status"] == "done" and run["trigger"] == "schedule" and run["full_coverage"]
    assert "Graph learning at scale" in run["report"] and "Graph learning for maps" in run["report"]
    assert after["next_run_at"] == d["next_run_at"] + WEEK
    assert after["metrics"]["manual_runs"]["total"] == 0


def test_two_workers_start_only_one_run(papers):
    d = _schedule()
    barrier, results = threading.Barrier(4), []

    def worker():
        barrier.wait()
        results.append(digest.start_due_runs(d["next_run_at"]))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [0, 0, 0, 1]
    assert len(digest.get_digest(d["id"])["runs"]) == 1


def test_missed_weeks_become_one_catch_up_run(papers):
    d = _schedule()
    now = d["next_run_at"] + 3 * WEEK + 3600
    assert digest.start_due_runs(now) == 1
    after = digest.get_digest(d["id"])
    assert after["runs"][0]["trigger"] == "catch_up"
    assert after["next_run_at"] == d["next_run_at"] + 4 * WEEK
    assert digest.start_due_runs(now) == 0


def test_next_slot_waits_for_a_run_in_progress(papers):
    d = _schedule()
    digest.start_due_runs(d["next_run_at"])
    later = d["next_run_at"] + WEEK
    assert digest.start_due_runs(later) == 0
    _finish()
    assert digest.start_due_runs(later) == 1


def test_pause_and_resume(papers):
    d = _schedule()
    digest.pause_digest(d["id"])
    assert digest.start_due_runs(d["next_run_at"] + WEEK) == 0
    resumed = digest.resume_digest(d["id"], now=d["next_run_at"] + 1)
    assert resumed["next_run_at"] == d["next_run_at"] + WEEK


def test_run_now_keeps_the_schedule_and_refuses_overlap(papers):
    d = _schedule()
    assert digest.run_now(d["id"])["next_run_at"] == d["next_run_at"]
    with pytest.raises(ValueError, match="already in progress"):
        digest.run_now(d["id"])


@pytest.mark.parametrize(
    "bad", [{"topic": "  "}, {"topic": "of the"}, {"timezone": "Nowhere"}, {"weekday": 7}, {"max_papers": 0}, {"time_of_day": "25:00"}]
)
def test_bad_schedules_are_rejected(temp_db, bad):
    with pytest.raises(ValueError):
        _schedule(**bad)


# --- crashes ---------------------------------------------------------------

@pytest.mark.parametrize("steps_before_crash", range(6))
def test_crash_during_any_step_resumes_without_duplicates(papers, steps_before_crash):
    d = _schedule()
    digest.start_due_runs(d["next_run_at"])
    for _ in range(steps_before_crash):
        assert scheduler.step()
    task = scheduler.next_runnable_task()
    assert db.claim_task(task["id"])  # the process dies here, mid-task
    assert scheduler.recover_interrupted() == 1
    _finish()
    run = _latest(d["id"])
    assert run["status"] == "done"
    assert [t["kind"] for t in run["tasks"]].count("compile_digest") == 1
    assert len(run["tasks"]) == 6
    assert digest.get_digest(d["id"])["metrics"]["recovered"] == {"good": 1, "total": 1}


def test_task_results_and_status_are_saved_together(papers, monkeypatch):
    d = _schedule()
    digest.start_due_runs(d["next_run_at"])
    scheduler.step(), scheduler.step()
    real_insert = digest._insert_task

    def crash_on_compile(con, run_id, kind, **kwargs):
        if kind == "compile_digest":
            raise sqlite3.OperationalError("disk problem")
        return real_insert(con, run_id, kind, **kwargs)

    monkeypatch.setattr(digest, "_insert_task", crash_on_compile)
    scheduler.step()
    assert db.query("SELECT * FROM digest_papers") == []
    assert len(_latest(d["id"])["tasks"]) == 3
    monkeypatch.setattr(digest, "_insert_task", real_insert)
    _finish()
    assert _latest(d["id"])["status"] == "done"


# --- source failures and coverage ------------------------------------------

def test_temporary_failure_waits_then_recovers(papers):
    d = _schedule()
    digest.start_due_runs(d["next_run_at"])
    good = papers["OpenAlex"]
    papers["OpenAlex"] = requests.ConnectionError("secret-email@example.org in url")
    scheduler.step()
    task = _latest(d["id"])["tasks"][0]
    row = db.query_one("SELECT * FROM tasks WHERE id=?", (task["id"],))
    assert row["status"] == "pending" and row["run_after"] > time.time()
    assert "secret-email" not in row["error"]
    papers["OpenAlex"] = good
    _finish()
    result = digest.get_digest(d["id"])
    assert result["runs"][0]["full_coverage"]
    assert result["metrics"]["recovered"] == {"good": 1, "total": 1}


def test_one_source_down_gives_partial_report_and_period_is_searched_again(papers):
    d = _schedule()
    good, papers["arXiv"] = papers["arXiv"], requests.Timeout()
    digest.start_due_runs(d["next_run_at"])
    _finish()
    first = _latest(d["id"])
    assert first["status"] == "done" and not first["full_coverage"]
    assert "Partial coverage" in first["report"] and "arXiv" in first["report"]
    assert digest.get_digest(d["id"])["metrics"]["recovered"] == {"good": 0, "total": 1}

    papers["arXiv"] = good
    digest.start_due_runs(d["next_run_at"] + WEEK)
    _finish()
    second = _latest(d["id"])
    assert second["window_start"] == first["window_start"]
    assert "Graph learning for maps" in second["report"]
    assert "Graph learning at scale" not in second["report"]


def test_all_sources_down_fails_instead_of_claiming_no_papers(papers):
    d = _schedule()
    good = dict(papers)
    papers["OpenAlex"] = papers["arXiv"] = requests.ConnectionError()
    digest.start_due_runs(d["next_run_at"])
    _finish()
    failed = _latest(d["id"])
    assert failed["status"] == "failed" and failed["report"] is None
    assert "No paper source could be reached" in failed["error"]

    papers.update(OpenAlex=good["OpenAlex"], arXiv=good["arXiv"])
    digest.start_due_runs(d["next_run_at"] + WEEK)
    _finish()
    assert _latest(d["id"])["window_start"] == failed["window_start"]
    assert digest.get_digest(d["id"])["metrics"]["completed"] == {"good": 1, "total": 2}


def test_papers_are_not_repeated_and_quiet_weeks_say_so(papers):
    d = _schedule()
    for week in (0, 1):
        digest.start_due_runs(d["next_run_at"] + week * WEEK)
        _finish()
    run = _latest(d["id"])
    assert "No new relevant papers were found" in run["report"]
    assert run["window_start"] == d["next_run_at"] - config.DIGEST_OVERLAP_DAYS * 86400


def test_same_paper_from_both_sources_appears_once(papers):
    papers["OpenAlex"] = [_paper("Graph Learning: A Survey", abstract="")]
    papers["arXiv"] = [_paper("Graph learning - a survey")]
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    rows = db.query("SELECT * FROM digest_papers")
    assert len(rows) == 1 and rows[0]["abstract"]


def test_irrelevant_papers_left_out_and_extra_ones_listed(papers):
    papers["OpenAlex"] = [_paper(f"Graph learning part {n}") for n in range(4)]
    papers["arXiv"] = [_paper("Cooking rice", abstract="Rice.")]
    d = _schedule(max_papers=2)
    digest.run_now(d["id"])
    _finish()
    report = _latest(d["id"])["report"]
    assert "Cooking" not in report
    assert report.split("## Also relevant")[1].count("Graph learning part") == 2


# --- AI use ----------------------------------------------------------------

@pytest.fixture
def ai(papers, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key-123")
    state = {"prompts": [], "fail": None}

    def answer(prompt):
        state["prompts"].append(prompt)
        if state["fail"] and state["fail"] in prompt:
            raise llm.LLMError("AI is down")
        if "Score from" in prompt:
            count = prompt.count("\nTitle: ")
            return {"scores": [{"id": i, "score": 0.9, "reason": "On topic"} for i in range(count)]}
        if "Summarize the paper" in prompt:
            return {"summary": "An AI summary."}
        return {"overview": "An AI overview."}

    monkeypatch.setattr(llm, "ask_json", answer)
    return state


def test_ai_report(ai):
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    report = _latest(d["id"])["report"]
    assert "An AI overview." in report and "An AI summary." in report and "ranked by AI" in report
    assert len(ai["prompts"]) == 4


@pytest.mark.parametrize(
    "stage, expected",
    [("Score from", "without AI"), ("Summarize the paper", "From the abstract"), ("claim a trend", "An AI summary.")],
)
def test_ai_outage_still_gives_a_labelled_report(ai, stage, expected):
    ai["fail"] = stage
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    run = _latest(d["id"])
    assert run["status"] == "done" and expected in run["report"]


def test_paper_without_abstract_is_never_sent_for_summary(ai, papers):
    papers["OpenAlex"], papers["arXiv"] = [_paper("Graph learning", abstract="")], []
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    assert "No abstract was available" in _latest(d["id"])["report"]
    assert not any("Summarize the paper" in p for p in ai["prompts"])


@pytest.mark.parametrize(
    "scores", [None, [], [{"id": 0, "score": 0.5}], [{"id": 0, "score": 5}, {"id": 1, "score": 0.1}]]
)
def test_incomplete_or_invalid_ranking_is_rejected(ai, monkeypatch, scores):
    monkeypatch.setattr(llm, "ask_json", lambda _prompt: {"scores": scores})
    with pytest.raises(llm.LLMError):
        llm.rank_papers("graph learning", [_paper("A"), _paper("B")])


# --- safety, isolation, API ------------------------------------------------

def test_outside_text_cannot_inject_markup_or_links(papers):
    papers["arXiv"] = []
    papers["OpenAlex"] = [
        _paper("Graph learning <script>x</script> [click](http://evil.example)", url="https://example.org/a) [b](c")
    ]
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    report = _latest(d["id"])["report"]
    assert "<script>" not in report and r"\[click\](http" in report and "[b](c" not in report


def test_study_tutor_is_unaffected(papers):
    obj = service.create_objective("Paper", "text", 7, 2.0)
    before = service.get_state()["objective"]["id"]
    d = _schedule()
    digest.run_now(d["id"])
    _finish()
    state = service.get_state()
    assert state["objective"]["id"] == before == obj["id"]
    assert all(t["run_id"] is None for t in state["tasks"])
    assert _latest(d["id"])["status"] == "done"


def test_tutor_retry_refuses_digest_tasks(papers):
    digest.run_now(_schedule()["id"])
    with pytest.raises(ValueError, match="research summary"):
        service.retry_task(db.query_one("SELECT id FROM tasks")["id"])


def test_older_database_is_upgraded_in_place(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    db.init_db()
    con = sqlite3.connect(db.DB_PATH)
    con.execute("ALTER TABLE tasks DROP COLUMN run_id")
    con.execute("ALTER TABLE logs DROP COLUMN run_id")
    con.execute("INSERT INTO tasks(objective_id, kind, created_at, updated_at) VALUES(1, 'extract', 0, 0)")
    con.commit()
    con.close()
    db.init_db()
    assert db.query_one("SELECT * FROM tasks")["run_id"] is None
    db.log("works")


def test_metrics_say_nothing_tested_before_any_run(temp_db):
    assert all(v["total"] == 0 for v in _schedule()["metrics"].values())


def test_late_run_is_not_counted_on_time(papers):
    d = _schedule()
    db.execute("UPDATE digests SET next_run_at=?", (time.time() - 2 * 3600,))
    digest.start_due_runs()
    _finish()
    assert digest.get_digest(d["id"])["metrics"]["on_time"] == {"good": 0, "total": 1}


def test_api_lifecycle(papers):
    made = api.create_digest(api.DigestCreate(topic="graph learning", timezone="Asia/Kolkata"))
    did = made["id"]
    assert made["schedule_text"] == "Every Monday at 09:00 (Asia/Kolkata)"
    api.run_digest_now(did)
    _finish()
    run_id = api.list_digests()["digests"][0]["runs"][0]["id"]
    assert api.get_digest_report(run_id).startswith("# Research summary")
    assert api.pause_digest(did)["status"] == "paused"
    assert api.resume_digest(did)["status"] == "active"
    for status, call in (
        (400, lambda: api.create_digest(api.DigestCreate(topic="maps", time="99:00"))),
        (400, lambda: api.run_digest_now(999)),
        (404, lambda: api.get_digest_report(999)),
    ):
        with pytest.raises(HTTPException) as error:
            call()
        assert error.value.status_code == status
