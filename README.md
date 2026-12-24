# TrustTrace

A safety layer that checks an AI finance agent's actions before they run. Start with the [project plan](docs/TEAM_PLAN.md) and the [architecture diagram](docs/architecture.png).

## Run the gateway (Windows)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m gateway.make_env
.venv\Scripts\python -m gateway
```

The gateway restarts itself when its code changes, which also resets the mock company data. Add `--no-reload` for demos. After editing `.env`, stop it with Ctrl+C and start it again.

Open http://127.0.0.1:8000/docs to try the API. Run the tests with `.venv\Scripts\python -m pytest`.

| Caller | Bearer token |
|---|---|
| Finance app | `TRUSTTRACE_APP_KEY` from `.env` |
| Dashboard | `TRUSTTRACE_DASHBOARD_KEY` from `.env` |
| Agent | the `agent_token` returned by `POST /v1/sessions` |

Demo users are `clerk1`, `manager1` and `viewer1`. The dashboard always acts as `manager1`.

## Run the dashboard

Create `.env` and start the gateway first. Then, in a second terminal:

```powershell
npm --prefix dashboard install
npm --prefix dashboard run dev
```

Open http://127.0.0.1:5173 and pick a scene on the Live page. That's the easiest way to demo TrustTrace:

- Each demo starts its own gateway with a throwaway database, so the main gateway isn't touched and doesn't need to be running.
- The agent's steps are replayed from `demo/recordings`, and each scene says whether they were scripted or recorded from Gemini. TrustTrace decides live.
- Running a finished scene again starts a clean demo. On the Audit log page, **Secretly edit an entry** shows that tampering is detected.

The dashboard's server adds the manager key to requests, so the key never reaches the browser. It accepts connections only from this computer. Don't expose it to a network, because anyone who can open it can approve actions.

The Benchmark page reads `evals/results/latest.json` and stays empty until the benchmark has run.

## Work in separate chats

- [Safety engine brief](docs/chats/SAFETY_ENGINE.md)
- [Agent and testing brief](docs/chats/AGENT_AND_TESTING.md)

## What works now

All six checks work: known tool, permission and goal, Money Trail, policy, risk, and the final decision. All four outcomes work too: approve, modify, escalate and reject. An optional Gemini check is off by default. Known gaps are listed in the [engine notes](docs/chats/status-engine.md).

The audit log detects edited or removed entries, except entries cut from the very end. Mock company data resets when the server restarts, but the database doesn't. Run only one server process.
