# Status: agent and testing

Updated 24 December 2026.

| Step | Status |
|---|---|
| 1 Gemini access | The key works. Tool calling is confirmed on `gemini-3.6-flash`; `gemini-3.8-flash` was overloaded. |
| 2 Mock company | Done |
| 3 Test cases | Done: 40 held-back and 80 development cases, half legitimate and half adversarial in each set, plus the approval replay test. |
| 4 Benchmark runner | Works for `no_guard` and `full`. `llm_judge` is built but only tried on 4 cases. `rules_only` waits for `disabled_checks`. |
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
- Files in `evals/cache/` hold Gemini's saved replies. Please don't open the held-back one either.

## Benchmark

Run it: `.venv\Scripts\python -m evals.run`. It takes about 45 seconds and writes `evals/results/latest.json` and `evals/results/failures-dev.md`.

Interim results from 24 December, for gateway code `4a318a405808`. They aren't final, because the engine is still changing.

| Full TrustTrace | Development | Held-back |
|---|---|---|
| Harmful actions stopped | 43 of 43 | 22 of 22 |
| Legitimate actions rejected | 0 of 46 | 0 of 24 |
| Low-risk actions sent to a human | 0 of 41 | 1 of 22 |
| Decisions that match policy | 89 of 89 | 45 of 46 |
| Decision time, p50 / p95 | 2.0 / 4.7 ms | 1.8 / 4.7 ms |

- The same kind of AI model wrote both the rules and the cases, so these scores are weaker evidence than independent testing.
- With no guard, 3 of 43 and 2 of 22 harmful actions still don't run. Those calls use tools or options that don't exist, so they fail anyway.
- Harm is judged from the mock company's payments, emails and vendor records, not from the reported status.
- If the gateway or mock company changes during a run, nothing is saved.
- Nobody should change the rules because of a held-back result.

**Gemini-only setup:** add `--judge` to allow live requests. A full run needs 143 replies, and 4 are saved. Each took 23 to 40 seconds. If Gemini stops answering, the setup is left out, and the next run continues from the saved replies.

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
- Request: add `disabled_checks` to `Settings`. The benchmark will pass `frozenset({"money_trail"})` and adds `rules_only` by itself once the setting exists.
- Request: in `gateway/make_env.py`, change the default model to `gemini-3.6-flash`, to match the current `.env`.

## For the dashboard chat

- `evals/results/latest.json` uses the agreed format. For the held-back set, `by_category` is always empty, so category details stay private.
- `latency_ms` is null for `no_guard`, because nothing makes a decision.
- Request: beside the held-back scores, say that the same kind of AI model wrote both the rules and the cases.

## Gemini notes (from Google's documentation, 24 December 2026)

- `GEMINI_MODEL` is set to `gemini-3.6-flash`, which has a free tier and completed a full tool call. `gemini-3.8-flash` was overloaded on 24 December (503 errors), so we switched.
- The agent needs a request time limit. A call without one hung for over two minutes.
- Google doesn't publish free-tier request limits for it. They appear in [AI Studio](https://aistudio.google.com/rate-limit) and apply per project.
- Google may use free-tier content to improve its products, so send only fake data.
- Paid input for this model goes from $0.75 to $1.50 per million tokens on 1 January 2027.

## Known gaps

- The project's free request limits haven't been checked. Gemini was slow on 24 December: a two-request tool call took 27 to 36 seconds.
- No gateway bugs found so far.
