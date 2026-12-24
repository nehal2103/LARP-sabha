# Safety engine status

Updated 24 December 2026.

## What works

- **Step 1, policy engine: done.** Rules live in `gateway/policies.yaml`. The gateway refuses to start if the file is invalid.

| Rule | Outcome |
|---|---|
| Payment, or vendor's 24-hour total, over $5,000 | Escalate |
| Vendor bank account change | Escalate |
| Confidential file to an outsider | Reject |
| Internal file to an outsider | Escalate |
| Private data in an email to an outsider | Modify (redact) |

- A missing fact, such as an unknown file or label, escalates.
- The sample rule `payee-account-must-match-vendor` moves to Step 2, because it needs Money Trail.

**Still a placeholder:** Money Trail. It escalates every action with side effects, so normal payments still wait for a manager. An email that needs redaction also shows as `ESCALATE` for now.

## For the other chats

- No changes to `gateway/models.py`.
- `send_email` now rejects a subject over 500 characters or a body over 20,000.
- File labels the engine knows: `confidential`, `restricted`, `internal`, `public`. Any other label goes to a human.
- Only `company.example` counts as inside the company. Subdomains count as outside.

## Requests

None.

## Known gaps

- **Redaction isn't applied yet (Step 3).** The redacted text is computed but not returned or sent. If a manager approves such an email now, the original goes out.
- Private data detection uses patterns. Encoded or reworded data can get past it, and it doesn't scan file contents, so a wrongly labelled file isn't caught.
- Dashboard views and the audit log mask account numbers, but not card numbers written with spaces, salaries or secrets in an email body.
- The 24-hour total looks back 15 extra minutes to cover held payments, so it can count slightly too much.
