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

Open http://127.0.0.1:5173. Add `?sample` to the address to see every screen with made-up data.

The dashboard's server adds the manager key to requests, so the key never reaches the browser. It accepts connections only from this computer. Don't expose it to a network, because anyone who can open it can approve actions.

The Benchmark page reads `evals/results/latest.json` and stays empty until the benchmark has run.

## Work in separate chats

- [Safety engine brief](docs/chats/SAFETY_ENGINE.md)
- [Agent and testing brief](docs/chats/AGENT_AND_TESTING.md)

## What works now

| Check | Status |
|---|---|
| 1 Intercept | Works |
| 2 Authorize | Checks roles. Limits and goal matching are still to do. |
| 3 Money Trail | Placeholder (day 3) |
| 4 Policy | Placeholder (day 2) |
| 5 Risk | Uses a fixed risk level per tool |
| 6 Decide | Works; Modify and safer options come on day 4 |

Until checks 3 and 4 are built, **every payment, vendor change and email waits for a manager**. Approvals and the audit log already work.

The audit log detects edited or removed entries, except entries cut from the very end. Mock company data resets when the server restarts, but the database doesn't. Run only one server process.
