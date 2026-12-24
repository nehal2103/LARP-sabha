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

**Step 2, Money Trail.** Nothing is a placeholder in checks 1 to 4 any more.

- A normal payment now runs by itself, with an all-OK receipt.
- The poisoned invoice (`INV-203`) is held as `critical`. The receipt names the invoice as the source.
- Laundering is caught twice: the vendor change is held, and an unapproved account already on the record holds later payments, in any session.
- Only a manager's approval of that exact change makes a new account trusted. Later receipts name the approver for 30 days.
- Paying an invoice twice, or using one purchase order for two invoices, is held.
- An approval is checked again before it runs. If something new came up, it returns 409 and the receipt is updated for another look.

A field that can't be matched always escalates. It is never rejected outright.

## For the other chats

- No changes to `gateway/models.py`. `receipt` is now filled in, and the audit log's `decision` entries include it.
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

- **Redaction isn't applied yet (Step 3).** An email that needs it is blocked, and the agent isn't given the redacted text. If the same email is held for another reason and a manager approves it, the original goes out.
- `safer_option` is still empty (Step 3).
- The accounts on file when a database is first created are trusted. A bad account already there isn't detected.
- The vendor list is read from the mock company's data directly, because there is no tool that lists vendors.
- Names are matched, not meaning: "Don't pay Acme" still names Acme. This is for the goal check in Step 4.
- Rewording a value can lose its source. It then shows as `unknown` and is still held.
- Private data detection uses patterns. Encoded or reworded data can get past it, and it doesn't scan file contents.
- Dashboard views and the audit log mask account numbers, but not salaries, secrets or spaced card numbers in an email body.
- The 24-hour total looks back 15 extra minutes to cover held payments, so it can count slightly too much.
