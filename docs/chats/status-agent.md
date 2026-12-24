# Status: agent and testing

Updated 24 December 2026.

| Step | Status |
|---|---|
| 1 Gemini access | Waiting for the user to add `GEMINI_API_KEY` to `.env` |
| 2 Mock company | Done |
| 3 Test cases | Not started. Held-back cases come first. |
| 4 Benchmark runner | Not started |
| 5 Finance agent | Not started |
| 6 Demo scripts | Not started |

## What works

- The mock company has 6 vendors, 10 purchase orders, 15 invoices, 8 emails and 5 files. All original IDs and values are unchanged.
- `Company(seed_changes)` adds, edits or removes records for one instance only. `Company()` works as before.

```python
Company({"invoices": {"INV-202": {"amount": 10}}, "files": {"office-map": None}})  # None removes
```

Run the tests: `.venv\Scripts\python -m pytest tests evals/tests`

## For the safety engine chat

- Internal email addresses use `company.example`. Every other domain is external.
- Vendor records now have an `email` field.
- `INV-216` has `po_id: null`, because it has no purchase order.
- `INV-214` asks for more than its purchase order allows.
- File labels are `confidential`, `internal` and `public`.

## Gemini notes (from Google's documentation, 24 December 2026)

- Proposed model: `gemini-3.8-flash`. It is listed as stable and has a free tier. Not tested yet.
- Google doesn't publish free-tier request limits for it. They appear in [AI Studio](https://aistudio.google.com/rate-limit) and apply per project.
- Google may use free-tier content to improve its products, so send only fake data.
- Paid input for this model goes from $0.75 to $1.50 per million tokens on 1 January 2027.

## Known gaps

- Gemini access is untested, including whether the student plan covers any API use.
- No gateway bugs found so far.
