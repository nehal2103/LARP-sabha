# Demo video brief: Paper Prep Tutor

Status: **script approved.** Voice: Emma (en-US-EmmaNeural).

## The product

- **Name:** Paper Prep Tutor
- **Built for:** LearningPanda AI Agents Hackathon, PS09 (Autonomous Background Task Execution Agent)
- **Audience:** hackathon judges
- **What makes it different:** passing a quiz isn't the end. The agent comes back days later with new questions,
  and a forgotten topic returns to the plan before the deadline.
- **Length:** under 2:00, aiming for 1:45 to 1:55

## Rules

- Claim only what is listed as verified below. Never fake a result or invent metrics, users or quotes.
- Never show, print or commit keys, `.env` contents, personal data, local paths or the Windows username.
- Do not change the app's source. All work stays in `demo-video/`. Commit nothing unless asked.
- Never film the study tutor in sample mode ("[Mock", "[Sample check", or the "Sample mode" line on screen),
  or lessons marked "(Fallback Guide)". Never edit those labels out.
- Stop only processes started for this video.

Do not claim that the app syncs with a calendar (it saves a file to import), works while the backend is off
(it carries on when restarted), measures memory, saves a stated amount of time, or improves grades.
When days are skipped with "Mark today complete", caption it "Days fast-forwarded for the demo".

## Running the copy used for filming

From `demo-video/app-copy` (its own `tutor.db`, separate from the real one):

    python -m uvicorn backend.api:app --port 8030

Then open http://127.0.0.1:8030. One command runs the page and the agent. Views: `#/today`, `#/learn/<id>`,
`#/report`, `#/research`.

## What works

| Feature | State |
|---|---|
| Prerequisite map and day-by-day plan | Verified on screen (sample mode) |
| Background preparation with live progress | Verified on screen (sample mode) |
| Quiz, pass and fail results | Verified on screen (sample mode) |
| Calendar approval writes an .ics file | Verified; not yet imported into a calendar app |
| Memory check: due, failed, topic back in the plan | Verified on screen (sample mode) |
| Research report with real papers | Verified on screen, live OpenAlex and arXiv |
| Scheduled research run and recovery | Verified live on 28 Dec 2026: started by itself, backend killed mid-search, restarted, finished on time, "1 of 1" recovered |
| Quiz questions rewritten or removed when unsupported | Verified by automated tests, not seen on screen |
| Real AI lessons and quizzes | Verified on 28 Dec 2026 with `gemini-helium`: lessons follow the paper and quiz evidence is quoted from it |

## Look

White, off-white, gray and black only. Red, green and yellow appear only on small status icons.

| Use | Light | Dark |
|---|---|---|
| Background | `#f6f6f4` | `#0f0f0f` |
| Cards | `#ffffff` | `#1a1a1a` |
| Text and buttons | `#111111` | `#f5f5f3` |
| Secondary text | `#666664` | `#a3a3a0` |
| Soft fill | `#ebebe8` | `#2a2a2a` |
| Green, yellow, red icons | `#1d8748`, `#b07d00`, `#c8322b` | `#4fbd7f`, `#e3b63f`, `#f0716a` |

- **Font:** Segoe UI, as in the app on Windows. Headlines weight 650, letter spacing -0.038em, line height 1.02.
- **Shapes:** cards 22px corners, buttons fully rounded, soft shadows. Background: a very soft off-white to white gradient.
- **Motion:** one main movement per scene, settling smoothly with no bounce. Light mode, with one light-to-dark moment in scene 9.
- **Shots:** crop to the part that matters; text must be readable on a phone. Captions sit in a clear band at the bottom.

## Demo data

- Paper: "Reflexion: Language Agents with Verbal Reinforcement Learning" (arXiv 2303.11366, CC BY 4.0).
  Credit in scene 9: "Demo paper: Reflexion, Shinn et al., 2023, CC BY 4.0". Never show the authors' email addresses
- 7 days, 4 hours a day. The model used for filming is `gemini-3.1-flash-lite`
- Research topic: "language agents that learn from feedback"

## Scenes

| id | Target | Headline | Narration | Screenshot needed | Animation |
|---|---|---|---|---|---|
| 1 hook | 14s | Seven days. One hard paper. | You have seven days to present a research paper. You open it, and every page assumes something you haven't learned yet. Where do you start? And will you still remember it on the day? | None. Drawn: a simple figure, a paper, seven day blocks | The seven blocks fill in one by one |
| 2 solution | 9s | Meet Paper Prep Tutor | Meet Paper Prep Tutor. Give it a paper and a deadline, and an AI agent prepares what you need to learn. | New plan form with the PDF added | The PDF drops into the form |
| 3 plan | 13s | Learn things in the right order | First it finds the ideas behind the paper, and maps which ones come first. Then it plans each day around your hours and your deadline. | Map with one topic's path lit; The days ahead | Slide from the map to the days |
| 4 lessons | 14s | Quizzes checked against the paper | In the background, it finds open references, writes lessons and builds quizzes. Every quiz question is checked against the paper. If one isn't supported, it's rewritten or removed. | Live progress; a lesson; a question with "Checked against the paper" | Slow zoom to the green tick |
| 5 research | 10s | New papers, on schedule | It can also watch a topic on a schedule, and report on new papers from OpenAlex and arXiv. | Finished run marked "ran on schedule", and its report | Slow scroll down the report |
| 6 recovery | 11s | Interrupted? It carries on. | If the server stops halfway, the agent carries on when it's back. And it only counts a recovery once the task is really finished. | "Reconnecting" message, then "5 of 5" | Highlight on "5 of 5" |
| 7 approval | 9s | It asks first | It asks before it acts. Approve your plan, and your study sessions are saved to a calendar file. | Approval card; "Calendar file saved" | Card changes to saved |
| 8 difference | 19s | It checks that you still remember | Here's what makes it different. Passing a quiz once doesn't mean you'll remember it. So days later, the agent comes back with new questions. If you've forgotten, the topic returns to your plan, with extra revision. | Memory check due; "This one has faded"; topic back under Study today | Follow the topic through the three shots |
| 9 close | 9s | Paper Prep Tutor | Paper Prep Tutor. From a paper you don't understand, to a talk you're ready to give. | Today view in light, then dark | Light fades to dark, then the name |

Scene lengths come from the measured voice clips, not from this table.

## Filming order

Each step changes the app, so the order matters: form, progress, plan and map, lesson and quiz, approval,
pass two quizzes, two days forward, memory check failed, topic returned, report. Research and recovery are
separate and can be filmed at any time. Back up `tutor.db` with the backend stopped before the approval step.
