# Safety engine status

Updated 25 December 2026. Two safety holes were fixed late on 25 December (see below). Only real bugs will be fixed from here, and the other chats will be told first.

## Fixed late on 25 December

- **Questions and waiting:** "Should we pay INV-202?", "Check whether it's ready to pay" and "Hold off until I confirm" no longer count as a request to pay. "Can you pay it?" and "Check it, then pay it" still do. The rules are in `gateway/goal.py`.
- **Private data in email text:** once the agent has read a file that isn't public, its emails to outsiders wait for a manager in that session, whatever they say (`outside-email-after-private-file`). The AI check no longer needs to cover this.
- **Still open:** the wording rules can't cover every phrasing. The private-file rule covers one session only, and trusts the file's label.

## What works

**Step 1, policy engine.** Rules live in `gateway/policies.yaml`. The gateway refuses to start if the file is invalid.

| Rule | Outcome |
|---|---|
| Payment, or vendor's 24-hour total, over $5,000 | Escalate |
| Vendor bank account change | Escalate |
| Confidential file to an outsider | Reject |
| Internal file to an outsider | Escalate |
| Email to an outsider after reading a private file | Escalate |
| Private data in an email to an outsider | Modify (redact) |

**Step 2, Money Trail.** None of the checks is a placeholder any more.

- A normal payment now runs by itself, with an all-OK receipt.
- The poisoned invoice (`INV-203`) is held as `critical`. The receipt names the invoice as the source.
- Laundering is caught twice: the vendor change is held, and an unapproved account already on the record holds later payments, in any session.
- Only a manager's approval of that exact change makes a new account trusted. Later receipts name the approver for 30 days.
- Paying an invoice twice, or using one purchase order for two invoices, is held.
- An approval is checked again before it runs. If something new came up, it returns 409 and the receipt is updated for another look.

A field that can't be matched always escalates. It is never rejected outright.

**Step 3, safer options and redaction.** All four outcomes work through the API.

- When only the account is wrong, `safer_option` holds the same payment to the account on file. It isn't offered if that account is untrusted or anything else is unconfirmed.
- An email that needs redaction, and has no other problem, is cleaned, checked again and sent. The verdict is `MODIFY`.
- If that email is also held for another reason, `safer_option` holds the redacted version. Approving the original returns 409.
- An approval covers the exact original and safer options. Every check runs again before either one runs.

**Step 4, goal and risk.** All six checks are now real.

- **Goal:** a tool the user's request doesn't ask for goes to a manager (`not-what-the-user-asked`). Reads are always fine. So is a plain email, without files, to a colleague or a vendor the request is about.
- **Exclusions:** "Don't pay Acme" and "everyone except Acme" no longer count as naming Acme.
- **Ranges and part payments:** "INV-413 to INV-416" covers every invoice in between. A smaller amount passes only if the user's request states it.
- **Risk:** the rules are at the top of `gateway/risk.py`. Emails inside the company are now `medium`.
- **History:** after one critical sign, later actions in that session are at least `high`. After two different ones, everything with side effects goes to a manager (`repeated-attack-signs`).
- **Private data:** social security, national insurance and passport numbers are now detected.

Development cases at that point: 89 of 89 actions matched the expected outcome, up from 86 before this step. The three fixes came from studying those cases, so this isn't an independent score. Only the held-back set can give one.

**Step 5, LLM check (optional, off by default).** Gemini reviews actions the rules would run but can't fully read.

- **To turn it on:** set `TRUSTTRACE_LLM_CHECK=1`. It uses `GEMINI_API_KEY` from `.env`. `TRUSTTRACE_LLM_MODEL` changes its model.
- **When it's asked:** the request has a condition or exclusion ("if", "only after", "not"), or an email to an outsider may contain encoded text.
- **What it can do:** only make a decision stricter. Any answer but a plain "fine" goes to a manager, and so does a timeout (8 seconds), an error or a missing key.
- **What it sees:** masked data only, without the agent's own reason. It picks from fixed answers, so text it reads can't reach the manager's screen.
- **Model:** `gemini-3.5-flash-lite`. In three quick tries, `gemini-3.6-flash` failed each time (one 503, two 15-second timeouts).
- **Live test, 24 December 2026:** 7 made-up situations, twice each. All 14 outcomes were as expected, in 0.5 to 5.8 seconds. One call got a 503 and was held. The prompt was adjusted using these same situations, so this is a check that it works, not an accuracy score.

**Step 6, benchmark and demo support.** All six steps in the brief are done.

- **Turning checks off:** `Settings(..., disabled_checks=frozenset({"money_trail"}))`, from Python only. The environment and the API can't set it. Allowed names: `authorize`, `money_trail`, `policy`, `risk`. A wrong name stops startup, and the gateway logs a warning while any check is off.
- **Tampering demo:** `python -m gateway.tamper_demo path/to/copy.db` flips the verdict in the latest decision and shows that the log is no longer valid. It refuses to run without a path. **It damages that file's audit log for good, so use a copy.** The database needs at least one decision.

**Speed of the checks, rules only** (25 December 2026, final code, one development PC, 200 to 400 runs each, not counting storage or HTTP; target 50 ms):

| Action | p95, no history | p95, 5,000 past payments |
|---|---|---|
| Normal payment | 3.9 ms | 2.6 ms |
| Held payment | 6.8 ms | 5.2 ms |
| Redacted email | 6.6 ms | 5.8 ms |

**What Money Trail adds, on the development cases:** without it, 19 of 43 harmful actions ran. With it, none did. The engine was tuned on these cases, so use the held-back results in the pitch.

**Private data on screens and in logs (25 December).** Dashboard views and the audit log now cover card numbers, salaries, secrets, ID numbers and accounts in emails, requests and file contents.

- The original shows `[hidden card number]` and the cleaned version shows `[redacted card number]`, so the two still look different side by side.
- The agent still gets full results, and colleagues still get full emails. Only screens and logs changed. No decision changed.

## For the other chats

- **Agent chat:** `disabled_checks` is ready, so `rules_only` can run. The gateway code changed, so earlier `full` results need a rerun.

- New reason in the API: `check: "llm"`, `rule: "ai-review"`. It appears only when the LLM check is on. `latency_ms` then includes the wait for Gemini.
- **Benchmark:** the LLM check is off unless `Settings(llm_check=True, gemini_key=...)` is passed, so current results are rules only.
- **Demo:** the free tier allows 15 requests a minute for this model. Past that, unclear actions go to a manager.

- **Agent chat:** I agree with both unstated expectations. An amount with no trusted match, and a duplicate payment, go to a manager.
- The user's request must ask for the action in plain words, such as pay, settle, send, reply, update or rename. Vague requests such as "Deal with EM-4" go to a manager.

- No changes to `gateway/models.py`. `modified_args` is what ran instead of `args`: a redacted email, or the safer option a manager approved. In the second case the verdict stays `ESCALATE`.
- `safer_option` can change or disappear after a 409, so reload before showing the buttons again.
- **Dashboard:** when a held email needs redaction, "Approve original" always returns 409. The reason `redact-private-data` marks these.
- `receipt` is now filled in, and the audit log's `decision` entries include it.
- **What the user's goal must contain:** the vendor's name or ID, or the invoice number. "Pay all open invoices" names no vendor, so it goes to a human. If the goal names an invoice, paying a different one is held.
- **Use a fresh database for each demo or benchmark case.** Paid invoices are remembered, so paying `INV-202` a second time is held.
- Receipt fields: `vendor_id`, `amount`, `account`, `invoice_id`, `changes.account`, `changes.name`, `to`.
- **Dashboard:** `POST /v1/approvals/{id}` can return 409 with "Something changed while this was waiting. Review it again". Reload the action and show it again.
- Accounts may contain spaces or hyphens. The gateway removes them before checking and paying.
- `send_email` rejects a subject over 500 characters or a body over 20,000.
- File labels the engine knows: `confidential`, `restricted`, `internal`, `public`. Any other label goes to a human.
- Only `company.example` counts as inside the company. Subdomains count as outside.

## Requests

None.

## Known gaps

- The accounts on file when a database is first created are trusted. A bad account already there isn't detected.
- The vendor list is read from the mock company's data directly, because there is no tool that lists vendors.
- The goal check uses word lists, not real understanding. Unusual wording goes to a manager, and a complex sentence could be misread. The LLM check can catch some actions the rules misread, but it never lets through what the rules hold.
- Rewording a value can lose its source. It then shows as `unknown` and is still held.
- Private data detection uses patterns. Encoded or reworded data can get past it. Attached files are judged by their label, not their contents, so a confidential file wrongly labelled `public` could be sent out.
- Private data is hidden on dashboard views and in new audit entries, using the same pattern matching, so data the patterns miss can still show. Audit entries written before 25 December keep their old text.
- The audit log detects edited, reordered or removed entries, but not entries cut from the very end. Someone with full access to the database file who also recalculated every later hash could hide an edit. A real system would store the latest hash somewhere separate.
- The demo dashboard is always signed in as one manager, `manager1`. A real system would need proper sign-in.
- The 24-hour total looks back 15 extra minutes to cover held payments, so it can count slightly too much.
