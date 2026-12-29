# Architecture — Paper Prerequisite Tutor Agent (PS09)

An autonomous background task execution agent built with **FastAPI**, **SQLite (WAL)**, and **Streamlit**. It supports two integrated workflows on top of one shared background scheduler and database:

1. **Study Tutor** — turns an uploaded PDF or pasted paper into a prerequisite dependency graph, open learning sources, verified lessons/quizzes, spaced memory checks, calendar exports, and a readiness report.
2. **Scheduled Research Summary (Digests)** — runs recurring daily/weekly OpenAlex + arXiv searches, ranks and summarizes the top papers, compiles Markdown reports, and surfaces selected papers directly inside **Study Tutor**.

---

## System Overview

```mermaid
flowchart LR
    UI["Streamlit UI\n(frontend/app.py, digest_page.py)"] -->|HTTP JSON| API["FastAPI Backend\n(backend/api.py)"]
    API --> SVC["Domain Service\n(backend/service.py)"]
    API --> DIG["Digest Engine\n(backend/digest.py)"]
    API --> DB[("SQLite WAL\n(tutor.db)")]

    SCHED["BackgroundScheduler\n(backend/scheduler.py)"] -->|poll every 1s| DB
    SCHED --> SVC
    SCHED --> DIG
    SCHED --> PLAN["Planner\n(backend/planner.py)"]
    SCHED --> LLM["LLM Client\n(backend/llm.py)"]
    SCHED --> SRC["Source Search\n(backend/sources.py)"]
    SCHED --> CAL["Calendar Export\n(backend/calendar_file.py)"]

    LLM -->|OpenAI-compatible JSON| PROV["External LLM API\n(or Mock Mode)"]
    SRC -->|Open-access APIs| WEB["OpenAlex & arXiv"]
```

---

## Repository Layout

| Path | Responsibility |
|---|---|
| `backend/api.py` | FastAPI app, request validation (`Pydantic`), `lifespan` startup/shutdown, REST endpoints |
| `backend/service.py` | Study Tutor operations: objectives, quiz grading, memory checks, clock/deadline updates, approvals, readiness report |
| `backend/scheduler.py` | Autonomous background worker loop, dependency-gated task execution, retries, crash recovery |
| `backend/digest.py` | Scheduled Research Summary schedules, runs, task pipeline, Markdown reports, and `list_suggested_papers()` |
| `backend/schedule.py` | Real-clock timezone & recurring daily/weekly slot calculation for digests |
| `backend/planner.py` | Cycle removal, topological sorting, due-day scheduling, shortfall detection, leaf-concept skip proposals |
| `backend/llm.py` | OpenAI-compatible JSON client with untrusted-data wrapping, strict schema validation, retries/backoff, secret redaction, mock mode |
| `backend/sources.py` | OpenAlex + arXiv search with paywall filtering and relevance scoring |
| `backend/calendar_file.py` | Generates `.ics` study schedule files in `calendars/` after user approval |
| `backend/db.py` | SQLite WAL connection helper, schema initialization, task/log/approval/recovery helpers |
| `backend/config.py` | Environment config, retry/threshold constants, `is_mock_mode()`, `redact_secrets()` |
| `backend/run_worker.py` | Optional standalone worker entrypoint |
| `frontend/app.py` | Streamlit UI: mode switcher, Study Tutor tabs, Suggested Papers panel, live progress fragment |
| `frontend/digest_page.py` | Streamlit UI for creating, running, pausing/resuming, and inspecting scheduled digests |
| `frontend/look.py`, `frontend/style.css` | Theme switcher (`Auto` / `Light` / `Dark`) and styling |
| `docs/` | Design docs (`MEMORY_CHECKS_PLAN.md`, `SCHEDULED_DIGEST_PLAN.md`) |
| `backstudy/` | Legacy standalone PS09 starter prototype (unused by `backend/` and `frontend/`) |
| `tests/` | Automated test suite (`pytest -v`) |

---

## Core Workflows & Task Graphs

### 1. Study Tutor Pipeline

```mermaid
flowchart LR
    EXT["extract\n(LLM concepts + planner graph)"] --> GATH["gather_sources\n(OpenAlex + arXiv)"]
    GATH --> PREP["prepare_lesson\n(depends on prereq lessons)"]
    PREP --> VER["verify_quiz\n(checks against paper)"]
```

- **Intake (`POST /objectives`):** `service.create_objective()` saves the paper text, deadline, and daily study hours in `objectives`, then queues an `extract` task.
- **Graph building (`_handle_extract`):** `llm.extract_concepts()` extracts prerequisites; `planner.build_graph()` strips cycles and orders concepts topologically; `_save_graph_and_tasks()` inserts `concepts` and fans out `gather_sources → prepare_lesson → verify_quiz` tasks.
- **Adaptive replanning:** Failing a quiz (`POST /objectives/{id}/quiz`), advancing the simulated clock, or moving the deadline triggers `planner.compute_schedule()` to adjust revision hours and due days. If hours fall short, it opens a `skip_concept` approval for the lowest-priority leaf concept.
- **Memory checks:** After passing a concept quiz, spaced follow-up quizzes are scheduled (2 → 4 → 8 days, capped before the deadline) and prepared in the background.
- **Calendar export:** Once lessons are ready, the agent creates an approval request. Only after user approval does `backend/calendar_file.py` write `calendars/study_plan_<id>.ics`.

### 2. Scheduled Research Summary (Digests) Pipeline

```mermaid
flowchart LR
    OA["search_openalex"] --> RANK["rank_papers"]
    AX["search_arxiv"] --> RANK
    RANK --> SUM["summarize_paper (x N)"]
    SUM --> COMP["compile_digest\n(Markdown report)"]
```

- **Recurring real-clock scheduling:** Every scheduler poll (`1.0s`), `digest.start_due_runs()` checks `digests` where `status = 'active'` and `next_run_at <= now`, creates a `digest_runs` row, and advances `next_run_at` to the next daily/weekly slot. It keeps running on schedule until paused.
- **Paper selection:** Each source returns up to `DIGEST_SEARCH_LIMIT` (12) candidates in `lookback_days` (1–60). `rank_papers` keeps up to `max_papers` (1–10) above `DIGEST_MIN_RELEVANCE` (0.5).
- **Atomic commits:** Each digest task commits its results in the same SQLite transaction that marks the task `done`.

### 3. Digest → Study Tutor Integration

- `backend/digest.py` exposes `list_suggested_papers(limit=10)`, returning the latest unique `decision = 'selected'` papers from `digest_papers` joined with `digests.topic`.
- `GET /digests/papers` serves those papers to `frontend/app.py`.
- The **Study tutor** page displays them inside a **Suggested papers from Scheduled Research Summary** expander. Clicking **Study this paper** calls `POST /objectives` with the paper's title, abstract/summary, and the sidebar's deadline and daily study hours.

---

## Database Schema (`tutor.db`, SQLite WAL)

| Group | Tables | Purpose |
|---|---|---|
| Study Tutor | `objectives`, `concepts`, `sources`, `mastery_events` | Study plans, prerequisite DAG, open-access references, quiz/memory-check history |
| Execution & Audit | `tasks`, `approvals`, `interventions`, `recovery_events`, `logs` | Dependency-gated queue, retries, human-in-the-loop gates, crash recovery, event log |
| Research Digests | `digests`, `digest_runs`, `digest_papers` | Recurring schedules, run history/reports, ranked and summarized papers |

---

## Key API Endpoints (`backend/api.py`)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/state` | Current objective, concepts, tasks, sources, approvals, logs |
| `POST` | `/objectives` | Create study objective and queue `extract` |
| `POST` | `/objectives/{id}/quiz` | Submit quiz / memory check and trigger replanning |
| `POST` | `/objectives/{id}/clock/advance` | Advance simulated day clock |
| `POST` | `/objectives/{id}/day/complete` | Mark current simulated day complete |
| `POST` | `/objectives/{id}/deadline` | Update deadline and replan |
| `POST` | `/objectives/{id}/approvals` | Create approval request |
| `POST` | `/approvals/{id}/decide` | Approve or reject skip / missing source / calendar export |
| `POST` | `/tasks/{id}/retry` | Manually retry a failed task |
| `GET` | `/digests` | List scheduled digests, runs, and metrics |
| `POST` | `/digests` | Create a scheduled research digest |
| `GET` | `/digests/papers` | List latest selected papers for Study Tutor integration |
| `POST` | `/digests/{id}/run` | Trigger a manual digest run immediately |
| `POST` | `/digests/{id}/pause` · `/resume` | Pause or resume a scheduled digest |
| `GET` | `/digests/runs/{run_id}/report.md` | Download Markdown report for a digest run |
| `POST` | `/scheduler/step` | Execute one scheduler pass manually |
| `GET` | `/report` · `/report.md` | Readiness report (JSON / Markdown) |

---

## Reliability, Safety & Fault Tolerance

- **Crash recovery:** On FastAPI startup (`lifespan`), any tasks left in `running` state are reset to `pending`, logged in `recovery_events`, and resumed automatically.
- **Transient error retries:** `llm.ask_json()` retries up to 3 attempts with backoff (`1.5s`, `3.0s`) on `429`, `5xx` (including `503`), timeouts, and network errors. Scheduler tasks also retry with backoff up to `MAX_TASK_RETRIES` / `DIGEST_RETRY_DELAYS`.
- **Prompt injection defense:** External paper text and web snippets are wrapped in `<untrusted_data source="...">...</untrusted_data>` tags inside `llm.wrap_untrusted()`.
- **Secret protection:** API keys are loaded from `.env` (never stored in SQLite) and redacted from error logs via `config.redact_secrets()`.
- **Human-in-the-loop approvals:** Skipping concepts, continuing without open sources, and saving `.ics` calendar files all require explicit approval.
- **Offline mock mode:** If `LLM_API_KEY` is empty, the app runs deterministically with sample concepts, quizzes, and abstract-quoted digest reports.
