# Design: scheduled research summaries

## Goal

Let the agent do useful work on a real calendar with nobody present: "every Monday at 09:00, find
new papers on this topic and write me a summary." This is the example given in PS09, and it covers
delayed actions, unattended completion and work over extended periods, which the study tutor's
simulated clock does not.

**Out of scope:** emailing the report, editing a schedule in place, changing the tutor's own metrics.

## Rules the design must keep

1. A scheduled time never starts two runs, even with two workers.
2. A crash at any point loses nothing and duplicates nothing.
3. If the computer was off at the scheduled time, one catch-up run covers the gap.
4. A failed search is never reported as "no new papers".
5. A paper is reported once, and a failed week is covered by the next good run.
6. The existing study tutor behaves exactly as before.

## Workflow of one run

```
search_openalex ─┐
                 ├─> rank_papers ─> summarize_paper (x N) ─> compile_digest
search_arxiv ────┘
```

`rank_papers` removes duplicates, scores relevance, then creates the summary tasks, so the plan
depends on what was found.

## Key decisions

| Decision | Why | Alternative rejected |
|---|---|---|
| Reuse the `tasks` table and worker, adding a nullable `run_id` | Dependencies, atomic claiming and crash resume already work there | A second queue: two engines to keep correct |
| Digest tasks use `objective_id = 0` | The column is `NOT NULL`; real ids start at 1, so tutor screens never see them | A fake objective per run: it would replace the tutor's "latest objective" |
| Store `next_run_at` as UTC, and compute it from local wall time | 09:00 stays 09:00 when clocks change | Adding 7 x 24 hours: drifts by an hour |
| Move `next_run_at`, insert the run and insert its first tasks in one transaction | Rules 1 and 2 | Separate writes: a crash between them loses a week |
| Commit a task's results in the same transaction as marking it done | Rule 2: a resumed task cannot leave duplicates | Save results, then mark done |
| Search window starts at the end of the last run where every source worked, minus 3 days | Rule 5; papers are often indexed a few days late, and duplicates are filtered | Always "last 7 days": loses failed weeks |
| Paper search is live even without an AI key | It needs no key, so the report has real papers | Sample papers by default |

## Failure behaviour

| Failure | Response |
|---|---|
| Any step fails | Retried after 5 s, 30 s, then 2 min |
| One paper source stays down | Continue; report says coverage is partial; the next run searches the period again |
| Both sources stay down | Run fails with the reason; the next run covers the period |
| AI ranking stays down | Rank by topic words; report says so |
| AI summary stays down, or no AI key | Quote the start of the abstract, labelled as an excerpt |
| Paper has no abstract | Say so; the AI is not asked to guess |
| Server stops mid-run | The interrupted task is resumed at the next start |
| Server off for several weeks | One catch-up run, searching at most 60 days back |
| Previous run still going at the next scheduled time | The next one waits |

## Safety

- Paper text is wrapped as untrusted data before it reaches the AI.
- Titles and links are cleaned before they go into the report; only http(s) links are kept.
- The job only reads public paper listings, so it needs no approval step.

## Measures shown

Runs completed, runs on time (finished within 60 minutes of the scheduled time), tasks recovered
after trouble, and runs started by hand. A measure with no data says "No data", never 100%.

## Files

- `backend/schedule.py`: calendar arithmetic only
- `backend/digest.py`: schedules, runs, task handlers, report
- `backend/db.py`: new tables, `run_id` columns, transaction helper
- `backend/sources.py`, `backend/llm.py`: recent-paper search; ranking and summaries
- `backend/scheduler.py`, `run_worker.py`: start due runs, pass digest tasks on
- `backend/api.py`, `frontend/digest_page.py`: endpoints and screen
- `tests/test_schedule.py`, `tests/test_digest.py`
