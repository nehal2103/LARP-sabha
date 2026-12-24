# TrustTrace

A safety layer that checks an AI finance agent's actions before they run. Start with the [team plan](docs/TEAM_PLAN.md) and the [architecture diagram](docs/architecture.png).

## Run the gateway (Windows)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m gateway.make_env
.venv\Scripts\python -m gateway
```

Open http://127.0.0.1:8000/docs to try the API. Run the tests with `.venv\Scripts\python -m pytest`.

| Caller | Bearer token |
|---|---|
| Finance app | `TRUSTTRACE_APP_KEY` from `.env` |
| Dashboard | `TRUSTTRACE_DASHBOARD_KEY` from `.env` |
| Agent | the `agent_token` returned by `POST /v1/sessions` |

Demo users are `clerk1`, `manager1` and `viewer1`. The dashboard always acts as `manager1`.

**For the dashboard:** keep its key out of browser code. Have the Vite dev server proxy `/v1` to port 8000 and add the `Authorization` header there.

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
