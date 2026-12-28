# Paper Prerequisite Tutor Agent (PS09)

Autonomous Background Task Execution Agent that takes a research paper, deadline, and daily
study hours, extracts prerequisite concepts, builds a cycle-free dependency graph, finds open
learning material, schedules and prepares verified study packs in the background, adapts to
quiz results, and produces a readiness report with PS09 evaluation metrics.

## Architecture

- **Backend:** Python, FastAPI (`backend/api.py`) with background scheduler loop
- **State:** SQLite (`tutor.db`, WAL mode) — objectives, concepts, sources, tasks, mastery events, approvals, interventions, recovery events, logs
- **Planner:** Plain Python (`backend/planner.py`) — cycle removal, topological ordering, priority/dependency/hours scheduling, leaf skip proposals
- **LLM:** OpenAI-compatible JSON client (`backend/llm.py`) with strict schema validation, timeouts, untrusted-data delimiters, and deterministic mock mode
- **Sources:** OpenAlex + arXiv open-access search (`backend/sources.py`) with paywall skipping and relevance scoring (never invents URLs)
- **Frontend:** Streamlit (`frontend/app.py`) — graph, today's plan, study & quiz, task table, activity log, readiness report & metrics

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env      # macOS/Linux: cp .env.example .env
```

Leave `LLM_API_KEY` empty in `.env` for offline **mock mode**. Fill `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` for a live OpenAI-compatible provider.

### Run (two terminals)

Terminal 1 — FastAPI backend + autonomous scheduler:
```bash
python -m uvicorn backend.api:app --reload
```

Terminal 2 — Streamlit UI:
```bash
python -m streamlit run frontend/app.py
```

Optional standalone worker (if running separately from FastAPI):
```bash
python -m backend.run_worker
```

## Scheduled Research Summaries

Choose **Scheduled research summary** at the top of the page, enter a topic, and pick a day and time.
At that time the agent searches OpenAlex and arXiv, checks relevance, summarizes the best papers and
writes a report, with nobody present.

- It uses the real clock, not the tutor's simulated one. The backend must be running at that time;
  if it was off, one catch-up run starts when it comes back.
- Paper search works without an AI key. Without one, reports quote each abstract instead of
  summarizing it.
- To demo it live, schedule it two minutes ahead. **Run now** starts one immediately.
- Design and failure behaviour: [docs/SCHEDULED_DIGEST_PLAN.md](docs/SCHEDULED_DIGEST_PLAN.md).

## Memory Checks

Passing a quiz once does not mean you will remember it on the day. Two days after a pass (then 4, then 8,
and always before the deadline) the agent asks three new questions, prepared in the background and checked
against the paper. If you have forgotten a topic, it goes back into the plan with extra revision.
Options considered and design decisions: [docs/MEMORY_CHECKS_PLAN.md](docs/MEMORY_CHECKS_PLAN.md).

## Appearance

Pick **Auto**, **Light** or **Dark** at the top right. Auto follows your computer's setting. Colors are in
`.streamlit/config.toml` and `frontend/style.css`. Start the app from the project folder so they load.

## Calendar File

When the lessons are ready, the agent asks to save your study sessions to a calendar file. Nothing is
written until you pick a start date and time and press **Approve and save**. The file goes to
`calendars/study_plan_<id>.ics` and can be imported into Google Calendar, Outlook or Apple Calendar.
If the plan later changes, the agent asks again before updating the file.

## Reliability Numbers

The readiness report counts a task as recovered only once it has finished properly by itself after a
failure or restart. Backup material, dropped quiz questions and manual retries do not count. If nothing
has gone wrong, it says **Not tested**.

## Demo Walkthrough

1. Upload a paper (or leave blank in mock mode) and set a **7-day deadline** → **Start Objective**.
2. Watch the **prerequisite graph**, **open sources**, **schedule**, and **verified study packs** appear.
3. Click **Fail AI** / **Fail check** / **Simulate paywalled source** to see retries with backoff, quiz regeneration, and missing-source approval requests.
4. **Fail a quiz** to see weak-prerequisite diagnosis, added revision time, and replanning.
5. **Kill the FastAPI server** midway, restart it, and watch interrupted `running` tasks resume automatically.
6. **Advance the simulated clock** or **move the deadline earlier**, approve a skip, and download the **Readiness Report**.

## Tests

```bash
pytest -v
```
