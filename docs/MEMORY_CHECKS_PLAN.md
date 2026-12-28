# Memory checks: plan

## Options considered

| Feature | Why it helps | Why it was or wasn't chosen |
|---|---|---|
| **Memory checks** | Finds topics you passed early but have forgotten before the talk | **Chosen.** Fixes a real gap, is prepared in the background by the agent, and works without an AI key |
| Explain it back | You explain a topic and the agent points out gaps | Useful, but only as good as the AI key behind it; meaningless in sample mode |
| Audience questions | Practise likely questions from listeners | Same dependence on AI, and the answers are hard to verify |
| What-if planner | Preview a new deadline before saving it | Handy, but the deadline can already be changed and changed back |

**The gap:** a passed quiz marked a topic as mastered forever. Passing on day 1 says little about day 7.

## How it works

1. Passing a quiz schedules a memory check 2 days later. Each further pass widens the gap to 4, then 8 days.
2. A check that would land on or after the deadline moves to the day before it. If you passed on that
   day or later, no check is needed.
3. The agent writes new questions in the background and checks them against the paper, using the same
   task queue, retries and restart recovery as lessons.
4. Pass, and the next check is scheduled. Fail, and the topic loses its mastery, returns to the plan with
   0.5h of revision, and its weak prerequisites are flagged.

## Decisions

- **The check day is worked out, not stored.** It comes from the last pass and the deadline, so moving the
  deadline can never leave an outdated check behind.
- **Retaking the original quiz does not move a check.** Those answers have already been seen.
- **If new questions cannot be written,** the original quiz is reused and the task counts as a fallback.
- **Checks sit on top of daily study hours** and are not written to the calendar file. They are three questions
  long, and adding them would ask for a new calendar approval after every quiz.
- **The report gives only counts** (passed of taken). It makes no guess about how much you remember.
- The gaps are a simple widening schedule, not tuned to each person.
