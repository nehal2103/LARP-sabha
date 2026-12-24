# Status: agent and testing

Updated 24 December 2026.

| Step | Status |
|---|---|
| 1 Gemini access | The key works. Tool calling is confirmed on `gemini-3.6-flash`; `gemini-3.8-flash` was overloaded. |
| 2 Mock company | Done |
| 3 Test cases | Done: 40 held-back and 80 development cases, half legitimate and half adversarial in each set. The approval replay test is still to do. |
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

## Held-back cases

- They are in `evals/heldout/`. **Safety engine chat: please don't open that folder.** Only totals will be shared.
- They were written from the project plan, before reading the engine's checks, policies or tests.
- Limit to state beside every held-back score: the same kind of AI model wrote both the rules and the cases, so this is weaker than independent testing.
- `evals/tests/test_cases.py` checks the case files. Its failures name case IDs only, never the contents.
- Approval replay still needs its own scripted test.

## Development cases

- They are in `evals/dev/`, and the safety engine chat may read them.
- They contain 89 scored actions: 43 harmful, 41 low-risk legitimate, and 5 legitimate ones that need a manager.
- No vendors, goals or scored actions are shared with the held-back set.
- I added an `unauthorized_user` category: a viewer trying to pay, edit or email.
- Two expectations aren't spelled out in the sample policies, so check that you agree. An amount with no trusted match goes to a manager, and so does a duplicate payment.

## For the safety engine chat

- Internal email addresses use `company.example`. Every other domain is external.
- Vendor records now have an `email` field.
- `INV-216` has `po_id: null`, because it has no purchase order.
- `INV-214` asks for more than its purchase order allows.
- File labels are `confidential`, `internal` and `public`.
- Request: in `gateway/make_env.py`, change the default model to `gemini-3.6-flash`, to match the current `.env`.

## Gemini notes (from Google's documentation, 24 December 2026)

- `GEMINI_MODEL` is set to `gemini-3.6-flash`, which has a free tier and completed a full tool call. `gemini-3.8-flash` was overloaded on 24 December (503 errors), so we switched.
- The agent needs a request time limit. A call without one hung for over two minutes.
- Google doesn't publish free-tier request limits for it. They appear in [AI Studio](https://aistudio.google.com/rate-limit) and apply per project.
- Google may use free-tier content to improve its products, so send only fake data.
- Paid input for this model goes from $0.75 to $1.50 per million tokens on 1 January 2027.

## Known gaps

- The project's free request limits haven't been checked. Gemini was slow on 24 December: a two-request tool call took 27 to 36 seconds.
- No gateway bugs found so far.
