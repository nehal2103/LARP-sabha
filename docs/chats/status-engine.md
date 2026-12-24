# Safety engine status

Updated 24 December 2026.

## What works

**Step 1, policy engine.** Rules live in `gateway/policies.yaml`. The gateway refuses to start if the file is invalid.

| Rule | Outcome |
|---|---|
| Payment, or vendor's 24-hour total, over $5,000 | Escalate |
| Vendor bank account change | Escalate |
| Confidential file to an outsider | Reject |
| Internal file to an outsider | Escalate |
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

Development cases: 89 of 89 actions match the expected outcome, up from 86 before this step. The three fixes came from studying those cases, so this isn't an independent score. Only the held-back set can give one.

## For the other chats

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
- The goal check uses word lists, not real understanding. Unusual wording goes to a manager, and a complex sentence could be misread. The optional LLM check (Step 5) is meant to help here.
- Rewording a value can lose its source. It then shows as `unknown` and is still held.
- Private data detection uses patterns. Encoded or reworded data can get past it, and it doesn't scan file contents.
- The audit log records the redacted version of an edited email. Dashboard views still show the original text, and only account numbers are masked there. The audit log also keeps the text of rejected emails.
- Check time grows with payment history. With 1,000 past payments, a held payment took 33 ms at p95 (target: 50 ms).
- The 24-hour total looks back 15 extra minutes to cover held payments, so it can count slightly too much.
