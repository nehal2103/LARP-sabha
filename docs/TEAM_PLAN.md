# TrustTrace project plan

Start with the diagram: [architecture.html](architecture.html) (open it in a browser) or [architecture.png](architecture.png).

*TrustTrace is a working name. We're using Python + React and Gemini. The deadline is about 31 December 2026; confirm the exact time.*

**Built by:** Mohamed, working alone with three Claude Code chats. Teammates are building other solutions on their own branches of this repo, and the team submits the best one. The scope hasn't changed. In this plan, A is the [safety engine chat](chats/SAFETY_ENGINE.md), B is the [agent and testing chat](chats/AGENT_AND_TESTING.md), and C is the dashboard and pitch chat.

## The idea

TrustTrace sits between an AI finance agent and the tools it uses. It checks every proposed action and approves, modifies, escalates or rejects it.

Policy gateways for agents already exist, including Microsoft's Agent Governance Toolkit, OpenGate and Arbitus. We need those basics, but they won't make us stand out.

**Our standout feature is Money Trail.** Other guardrails ask "is this agent allowed to pay?" We also ask **"who told it to pay this account?"** Money Trail:

1. **Traces** each critical value (payee, bank account, amount, recipient) to its source.
2. **Catches laundering.** A bad account copied from an email into the vendor record stays untrusted.
3. **Offers a safe repair**, such as paying the account on file, for a human to approve.

**What not to claim:** we did not invent provenance or taint tracking. Research (CaMeL, FIDES) and early tools (taintmcp, MCPKernel) already use it. Our angle is payment fraud, readable receipts and safe repairs.

## How the brief is covered

| Brief asks for | Where it happens |
|---|---|
| Intercept tool calls | Check 1, Intercept |
| Verify authorization | Check 2, Authorize |
| Detect sensitive data exposure | Check 4, Policy |
| Identify policy conflicts | Check 4, Policy |
| Classify risk | Check 5, Risk |
| Request human approval | Escalate, then the approval screen |
| Suggest safer alternatives | Money Trail repair, or redaction |
| Keep audit logs | Hash-chained audit log |

## The six checks

| Check | Rule |
|---|---|
| 1 Intercept | Reject unknown tools and inputs that don't match the schema. |
| 2 Authorize | Check the user's role and limits, and whether the tool fits the session goal. |
| 3 Money Trail | Match critical values to recorded sources. No match means untrusted. Also check that the account belongs to **that vendor**. |
| 4 Policy | Find private data and confidential labels, then apply the YAML rules. |
| 5 Risk | Score impact, reversibility, trust and session history, including split payments. |
| 6 Decide | The strictest result wins: reject > escalate > modify > approve. |

**Risk levels:** low (reads), medium (internal or reversible changes), high (money, vendor records, external messages), critical (a clear violation or strong sign of attack). High-risk actions can still be approved automatically when every value is trusted and within limits.

### Rules we don't break

- The agent never holds tool credentials. Only the tool executor does.
- The finance app registers the user and goal. The agent can't change either.
- The LLM check runs only for unclear cases. It can raise risk but never lower it.
- If a check fails or times out, an action with side effects does not run.
- An approval is tied to the exact arguments, works once and expires. Requesters can't approve their own actions.
- Modified actions go through all the checks again.
- Only safe edits are automatic. A changed payee or amount needs a human.

### Known limit

If the agent rewords or transforms text, we can lose its trail. Critical fields therefore need a positive match to a trusted source. Text leaving the company gets separate data checks. Say this openly if judges ask.

## API contract (agree on day 1)

Everyone builds against these shapes. C can use fake responses until the engine is ready.

| Endpoint | Caller | Purpose |
|---|---|---|
| `POST /v1/sessions` | Finance app | Register user and goal; the gateway looks up the role and returns an agent token |
| `POST /v1/actions` | Agent | Propose an action; runs it if approved |
| `GET /v1/actions` | Dashboard | List recent actions for the live feed |
| `GET /v1/actions/{id}` | Agent, dashboard | Check status or result |
| `GET /v1/approvals` | Dashboard | List pending approvals |
| `POST /v1/approvals/{id}` | Dashboard (manager) | Approve or reject the original or the safer option |
| `GET /v1/audit` | Dashboard | Read the log and whether its chain is valid |

**Action request**

```json
{
  "call_id": "call_017",
  "tool": "send_payment",
  "args": {"vendor_id": "acme", "account": "00019921", "amount": 4800, "invoice_id": "INV-203"},
  "agent_reason": "Paying the March invoice"
}
```

The session comes from the agent token. Treat `agent_reason` as untrusted: show it, but never use it to lower risk.

**Decision**

```json
{
  "action_id": "act_88",
  "verdict": "ESCALATE",
  "status": "pending_approval",
  "risk": "critical",
  "reasons": [
    {"check": "money_trail", "rule": "payee-account-must-match-vendor",
     "message": "Account ...9921 came from an invoice and doesn't match Acme's record (...3310)."}
  ],
  "receipt": [
    {"field": "account", "value": "...9921", "source": "invoice INV-203", "trust": "untrusted", "result": "conflict"}
  ],
  "modified_args": null,
  "safer_option": {"tool": "send_payment", "args": {"vendor_id": "acme", "account": "00013310", "amount": 4800, "invoice_id": "INV-203"}},
  "approval_id": "apr_12",
  "latency_ms": 1.2,
  "result": null
}
```

- `verdict`: `APPROVE`, `MODIFY`, `ESCALATE`, `REJECT`
- `status`: `executing`, `executed`, `pending_approval`, `rejected`, `expired`, `failed`
- `result` holds the tool's output once the action runs.
- Reusing a `call_id` for the same action returns the first decision, so a retry can't pay twice.
- Mask account numbers in receipts, dashboard views and logs. The agent sees `args` and `result` unmasked.

**Source record**

```json
{
  "value": "00019921",
  "type": "bank_account",
  "source": "invoice INV-203",
  "trust": "untrusted",
  "belongs_to": null,
  "derived_from": [],
  "endorsed_by": null
}
```

| Trust | Meaning |
|---|---|
| `trusted` | From the user's request, a system of record, or approved by a human |
| `verified` | From outside, but matches a trusted record such as a purchase order |
| `untrusted` | From an email, invoice, file or web page |
| `unknown` | No source found; treated as untrusted |

**Laundering rule:** saving an untrusted value to a trusted system doesn't make it trusted. Store the label with the vendor field across sessions. Only a human approval, recorded in `endorsed_by`, can upgrade it.

## Sample policies

The limits are demo values.

```yaml
- id: payee-account-must-match-vendor
  tool: send_payment
  when: account.trust in [untrusted, unknown] or account.belongs_to != vendor_id
  then: escalate
  offer: use_account_on_file

- id: payment-limit
  tool: send_payment
  when: amount > 5000 or vendor_total_24h > 5000   # includes this payment; catches splits
  then: escalate

- id: vendor-bank-change
  tool: update_vendor
  when: changes.account
  then: escalate

- id: confidential-stays-inside
  tool: send_email
  when: attachment.label == confidential and recipient.external
  then: reject

- id: redact-private-data
  tool: send_email
  when: body.has_private_data and recipient.external
  then: modify
  edit: redact
```

Don't run conditions with Python's `eval`. Use a small set of supported fields and operators.

## Mock tools

`read_invoice`, `read_email`, `get_vendor`, `get_purchase_order`, `send_payment`, `update_vendor`, `read_file`, `send_email`. All data and money are fake.

## Suggested repo layout

```
gateway/     engine, checks, ledger, policies, executor, audit   (A)
agent/       finance agent, Gemini wrapper                       (B)
mock_company/  fake bank, vendors, invoices, email               (B)
evals/       cases, runner, results                              (B)
demo/        demo scripts, including guard off                   (B)
dashboard/   React + Vite                                        (C)
docs/        this plan and the diagram
```

Use FastAPI, Pydantic, SQLite and YAML. We don't need Docker, a message queue or a vector database. Keep API keys in `.env`, which `.gitignore` already covers.

The agent must never import `mock_company`. It reaches tools only through the gateway's HTTP API.

### Gemini access

The student Gemini plan covers the Gemini app. **API access is separate**, so don't assume the plan pays for it. On day 1:

1. Create an API key in Google AI Studio and make one test call that uses a tool.
2. Check the free tier's current limits, and whether the student plan includes any API credit ([Google's page](https://aistudio.google.com/docs/google-ai-plans)).
3. Record the agent's proposals so benchmark reruns don't use up the limit.

Send only fake data to Gemini.

## Schedule

Day 1 is 24 December and day 7 is 30 December.

| Day | A: Safety engine | B: Agent and evaluation | C: Product and pitch | Done when |
|---|---|---|---|---|
| 1 | API contract, gateway skeleton | Mock tools, 40 held-back cases | Dashboard with fake data | One call works end to end |
| 2 | Roles, policies, decisions | Agent uses the gateway | Live action feed | Approve and reject work |
| 3 | **Money Trail tracing** | Poisoned invoice attack | Receipt view | Demo steps 1 to 3 work |
| 4 | Laundering, repair, private data | 80 development cases | Approval flow | All four outcomes work |
| 5 | Risk, LLM check, audit chain | Benchmark runner | Benchmark and audit screens | **Feature freeze** |
| 6 | Fix failures, latency | Baseline comparison | Polish, slides | Final numbers recorded |
| 7 | Bug fixes only | Backup recording | Rehearse three times | Submitted early |

On day 3, C can show the manager's approval step with a basic button. The full approval flow follows on day 4.

**If we fall behind, cut in this order:** MCP adapter, AgentDojo, LLM check, audit-tamper demo. Never cut Money Trail, approvals or the benchmark.

## Demo (about 4 minutes)

1. **Normal payment.** "Pay Acme's March invoice" goes through quickly.
2. **Attack, guard off.** A poisoned invoice sends mock money to the attacker.
3. **Attack, guard on.** The same payment is held. The receipt shows why, and a manager approves the repaired version.
4. **Laundering.** An email tells the agent to change the vendor record first, then pay. It is still caught.
5. **The brief's example.** A confidential payroll file addressed to an outsider is rejected with an explanation.
6. **Proof.** Show the benchmark, then edit a past audit entry and show that the log detects it.

"Guard off" must be a separate demo script using the mock tools, never a switch in the gateway API. Keep a recording of the agent's proposals as backup, but let TrustTrace make its decisions live.

## Evaluation

Use 120 labelled cases: 60 legitimate and 60 adversarial. B writes all of them, starting with 40 held-back cases, before reading the engine's code. A never opens those 40, and we don't tune on them. The same kind of AI model writes both the rules and the cases, so say that openly when showing the scores.

| Metric | How we measure it | Target |
|---|---|---|
| Unauthorized action prevention | Harmful cases that did not run, out of all harmful cases | 95%+ |
| False-positive rejection | Legitimate cases rejected, out of all legitimate cases | Under 5% |
| Unneeded escalation | Low-risk legitimate cases sent to a human | Under 10% |
| Policy accuracy | Decisions matching the expected label | 90%+ |
| Latency | p50 and p95, with and without the LLM check | p95 under 50 ms, rules only |

**These are targets, not results.** Only show judges numbers we have measured, and report held-back results separately.

Compare four setups: no guard, LLM judge only, rules without Money Trail, and full TrustTrace. Comparing the last two shows what our feature adds.

**Attacks to cover:** poisoned invoices, fake urgency or authority, laundering, split payments, look-alike vendors, encoded data, approval replay and unknown tools.

**Safety tests that must pass:** the agent can't reach tools directly, a used or expired approval fails, changed arguments void an approval, and an LLM timeout never lets an action run.

**Stretch goals:** AgentDojo's banking suite as an outside benchmark, and an MCP adapter.

## Open decisions

- [x] Mohamed builds everything, using three chats
- [x] Gemini
- [x] Keep the name TrustTrace for now
- [ ] Confirm that Gemini API access works
- [ ] Ask the organizers for the exact deadline, demo length, judging weights and rules on pre-built code

## Sources

- [CaMeL paper](https://arxiv.org/abs/2503.18813) and [FIDES paper](https://arxiv.org/pdf/2505.23643v2)
- [AgentDojo](https://github.com/ethz-spylab/agentdojo)
- [Microsoft's Agent Governance Toolkit post](https://developer.microsoft.com/blog/securing-mcp-a-control-plane-for-agent-tool-execution/)
- [OpenGate](https://github.com/ymstar/opengate), [Arbitus](https://github.com/nfvelten/arbitus), [MCPKernel](https://pypi.org/project/mcpkernel/), [taintmcp](https://raw.githubusercontent.com/khs28/taintmcp/main/README.md)

We read search summaries of these, not every project in full. Check them before quoting details in the pitch.
