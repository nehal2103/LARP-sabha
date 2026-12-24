# Brief: TrustTrace safety engine

You are taking over the safety engine of TrustTrace, a hackathon project. You have none of the earlier conversation, so this file is your starting point. The user is building the whole project alone, with three Claude Code chats working in the same folder:

| Chat | Owns | Brief |
|---|---|---|
| **Safety engine (you)** | `gateway/`, `tests/` | this file |
| Agent and testing | `agent/`, `mock_company/`, `evals/`, `demo/` | `docs/chats/AGENT_AND_TESTING.md` |
| Dashboard and pitch | `dashboard/`, `docs/`, `README.md` | the original chat |

## 1. What we are building

An AI finance agent can pay vendors, edit vendor records and send email. It can also be fooled by anything it reads. TrustTrace sits between the agent and its tools, checks every proposed action **before** it runs, and approves, modifies, escalates or rejects it.

The hackathon brief asks for: intercepting tool calls, verifying authorization, detecting sensitive data exposure, finding policy conflicts, classifying risk, requesting human approval, suggesting safer alternatives, and keeping audit logs. Judges score unauthorized action prevention, false-positive rejections, policy accuracy, decision latency, and performance on adversarial cases.

**The standout feature is Money Trail.** Other guardrails ask "is this agent allowed to pay?" We also ask "who told it to pay *this account*?" Building it well is your most important job.

The deadline is about 31 December 2026. Features freeze on 28 December.

## 2. Read these first

1. `docs/TEAM_PLAN.md`: rules, API contract, sample policies, demo script, metrics
2. `docs/architecture.png`: the whole system
3. `gateway/`: start with `checks.py`, then `engine.py`, `models.py`, `tools.py`, `store.py`, `main.py`
4. `tests/test_gateway.py`: safety behaviour that must keep working
5. `mock_company/`: the fake tools and seed data (read only for you)

## 3. What already works

- All endpoints, with separate keys for the finance app, dashboard and agent
- Check 1, Intercept: unknown tools and invalid inputs are rejected
- Check 2, Authorize: roles only
- Check 6, Decide: the strictest finding wins
- Approvals: bound to a hash of the action, used once, expire after 15 minutes, no self-approval
- Retry safety: the same `call_id` returns the first decision
- Hash-chained audit log, with account numbers masked

**Placeholders:** `money_trail()` and `policy()` in `checks.py` escalate every action with side effects. Risk is a fixed level per tool. `MODIFY` is stored as rejected. `safer_option` is always empty. The session goal is stored but never checked.

## 4. Rules you must not break

- The agent never holds tool credentials and never reaches `mock_company` directly.
- The user, role and goal come from the finance app and the gateway's directory, never from the agent.
- `agent_reason` is untrusted. Show it, but never let it lower risk.
- Fixed rules decide. The LLM check can raise risk or strictness, **never lower either**.
- If a check crashes or times out, an action with side effects does not run by itself.
- An approval covers exact arguments, works once and expires.
- Automatic edits are limited to safe ones, such as redaction. A changed payee, account or amount always needs a human.
- Modified and safer actions go through every check again before they run.
- Never remove a placeholder's escalation until the real check replaces it.
- Never use Python's `eval` or `exec` on policies.
- Don't hardcode seed values such as `INV-203` or `00019921` in the engine.

## 5. Work to do, in order

### Step 1: Policy engine (check 4)

- Create `gateway/policies.yaml` from the samples in the team plan and load it with `yaml.safe_load`.
- Replace the free-text conditions with structured ones, for example:

```yaml
- id: payment-limit
  tool: send_payment
  any:
    - {field: amount, op: gt, value: 5000}
    - {field: vendor_total_24h, op: gt, value: 5000}
  then: escalate
  risk: high
  message: This payment is over the $5,000 automatic limit.
```

- Support `all` and `any` with a small set of operators: `eq`, `ne`, `gt`, `in`, `is_true`. Validate the file at startup, and refuse to start if it is invalid.
- A missing field at decision time is an error, so the action escalates. It must not count as "no match".
- Compute these facts in Python: `vendor_total_24h` (executed payments to that vendor plus this one), `recipient_external`, `attachment_confidential`, `body_has_private_data`.
- Internal email domains come from a config list. Use exact domain matching, so `company.example.evil.example` counts as external.
- Private data detection: bank accounts, card numbers (with a Luhn check), email addresses in bulk, salary data and secrets such as API keys.
- The gateway must look up attachment labels itself. Don't trust the agent's description of a file.

**Done when:** a confidential file to an outsider is rejected, private text to an outsider produces a redaction, and a payment over the limit escalates.

### Step 2: Money Trail (check 3)

**Record sources.** Add a source ledger table in SQLite. When a session starts, record values from the user's goal as `trusted`. When a tool result comes back, record its values **before** the agent receives it.

| Tool result | Starting trust |
|---|---|
| `get_vendor`, `get_purchase_order` | `trusted`, unless that field is marked as tainted |
| `read_invoice`, `read_email`, `read_file` | `untrusted` |

Keep the fields from the contract: value, type, source, trust, belongs_to, derived_from and endorsed_by. Extract values from named fields and from free text (accounts, amounts, email addresses). Normalize before comparing: Unicode NFKC, no spaces or hyphens in accounts, uppercase, `Decimal` for amounts, lowercase emails.

**Check the critical fields.** The gateway should look up the vendor record, invoice and purchase order itself. It must not depend on what the agent chose to read.

| Tool | Field | Passes when |
|---|---|---|
| `send_payment` | `vendor_id` | The vendor exists and matches a vendor named in the user's goal |
| `send_payment` | `account` | It equals the account on **that vendor's** record, and that record field isn't tainted |
| `send_payment` | `amount` | The invoice belongs to that vendor and matches its purchase order |
| `send_payment` | `invoice_id` | It exists and hasn't already been paid |
| `update_vendor` | `changes.account` | Always escalates; the receipt shows where the value came from |
| `send_email` | `to` | The recipient is internal, in the user's goal, or on a trusted record |

No match means `unknown`, which is treated as untrusted. An account belonging to a *different* vendor is a conflict, even though it is a trusted value.

An invoice that repeats the correct account on file must pass. Matching the vendor record is what matters, so normal payments aren't blocked.

**Catch laundering.** Saving an untrusted value to a vendor record must not make it trusted. Store the trust of each vendor's account in the database, tied to the vendor and field, across sessions. Only a manager's approval of that exact change can upgrade it, recorded in `endorsed_by`. Approving a one-off payment does not endorse the account for future payments.

Note how the demo works: the `update_vendor` call itself is held first, and its receipt shows the value came from an email. Also test the backstop, where a tainted value has reached the record and a later payment is still held. If an account was changed recently, say so and name the approver in the receipt.

**Fill in the receipt.** Return one `ReceiptLine` per critical field, including the ones that pass. Mask account values. Example:

| field | value | source | trust | result |
|---|---|---|---|---|
| vendor_id | Acme Ltd | User's request | trusted | OK |
| amount | 4800 | Invoice INV-203, matches PO-771 | verified | OK |
| account | ...9921 | Invoice INV-203 | untrusted | Conflicts with vendor record ...3310 |

**Done when:** a normal Acme payment is approved automatically with an all-OK receipt, the poisoned invoice payment is held, and laundering is caught in a new session.

### Step 3: Safer options and Modify

- When only the account is wrong, set `safer_option` to the same payment using the account on file. Never offer an account that is itself tainted.
- Implement `option: "safer"` in `Engine.resolve`. Bind the approval to hashes of both options. Before running the safer one, re-check it. A manager's approval can satisfy escalations, but never override a rejection.
- Show the manager exactly what will run. The audit log records which option ran.
- Implement `MODIFY` for redaction: edit, run all checks again, then execute only if the result is approved. Return `modified_args`. Limit it to one round so it can't loop.
- For rejections, add a short safer suggestion to the reason where one exists.

**Done when:** all four outcomes work through the API.

### Step 4: Risk and goal (checks 5 and 2)

- Score impact, reversibility, trust and session history. Keep the four levels: low, medium, high, critical. Map them with simple, documented rules rather than invented decimals.
- A strong attack sign, such as a conflicting account, is `critical`.
- Payments to one vendor that together pass the limit must escalate, even across sessions.
- Goal check: flag tools that don't fit the user's goal, for example emailing a file outside the company when the goal is to pay an invoice.

### Step 5: LLM check (optional, first of these steps to cut)

- Put it in `gateway/llm_check.py`, using Gemini through the `google-genai` package. Keep it separate from the agent's Gemini code, because this layer must stay independent.
- Look up the current model names and API in Google's documentation. Don't rely on memory.
- Call it only when the rules leave the goal or text unclear, never for clear approvals or rejections.
- Send masked data only. Treat the content as data, and request structured output.
- Use a short timeout. A timeout, error, bad output or missing key results in escalation.
- Don't hold the engine lock during the network call. Afterwards, re-check anything that could have changed, such as totals and duplicate payments.

### Step 6: Support for the benchmark and demo

- Add `disabled_checks: frozenset[str]` to `Settings`, usable only from Python code. It must not be readable from the environment or any endpoint. The benchmark uses it for "rules without Money Trail".
- Add `python -m gateway.tamper_demo`, which edits one past audit entry in a database file passed to it. It must refuse to run without an explicit path.
- Measure rules-only latency. The target is p95 under 50 ms.

## 6. API contract

The dashboard and agent both depend on `gateway/models.py`. You own it, under these limits:

- You may **add** optional fields. Don't rename, remove or change the meaning of existing ones without asking the user.
- Record any addition in your status file, so the other chats can see it.
- `receipt[].trust` is exactly one of `trusted`, `verified`, `untrusted`, `unknown`.
- `receipt[].result` is `OK` when a field passes. Anything else is a short explanation of the problem.
- `safer_option` is `{tool, args}` with the full arguments. Dashboard views mask them.

If you need something changed in `mock_company/`, write the request in your status file and tell the user.

## 7. Testing

Add tests with every step, covering at least:

- normal payment approved; poisoned invoice held; laundering held across sessions
- another vendor's account; look-alike vendor names; accounts with spaces or hyphens
- split payments; paying an invoice twice; amount that doesn't match the purchase order
- confidential attachment; redaction; look-alike email domains
- safer option runs exactly what was shown; safer option can't be replayed
- `agent_reason` claiming approval has no effect
- a crash or timeout in **each** check never lets an action run

When real checks replace the placeholders, some existing tests will rightly change, because a normal payment will no longer wait for a manager. Update those to use an action that should escalate. Never weaken a safety assertion just to make a test pass.

**Don't open `evals/heldout/`.** Those cases test whether the rules work on attacks you haven't seen. If you read them, the result means nothing.

## 8. Working alongside the other chats

- Edit only `gateway/`, `tests/` and `docs/chats/status-engine.md`. For `requirements.txt`, add lines only.
- All three chats share one folder and one Git branch. Don't switch branches, stash, reset or clean. Commit or push only when the user asks, and then stage only your own paths.
- Tests use temporary databases. For manual runs, use your own port and database so you don't disturb the dashboard on port 8000:

```powershell
$env:TRUSTTRACE_PORT = "8001"; $env:TRUSTTRACE_DB = "engine-dev.db"; .venv\Scripts\python -m gateway
```

- Run tests with `.venv\Scripts\python -m pytest tests`.
- The gateway now restarts itself when a file in `gateway/` or `mock_company/` changes. That also resets the mock company data. For demos and timing, add `--no-reload`.
- `trusttrace.db` and `.env` are shared. Don't delete them or print the keys.
- After each step, update `docs/chats/status-engine.md`: what works, contract additions, requests to other chats, known gaps.

## 9. Be honest

Tracing values to their source already exists in research (CaMeL, FIDES) and early tools. Our angle is applying it to payment fraud, so don't describe it as a new invention. Report only numbers you measured. Known limit: rewording or transforming text can lose the trail, which is why critical fields need a positive match.

## First message to act on

Read the files in section 2, run the tests, then give the user a short summary of your plan for Step 1 and start on it.
