# Pitch guide

**Slides:** [TrustTrace pitch](https://claude.ai/artifact/VZL19TxzugjKqxjvsrzG8Z). The words to say are in the speaker notes under each slide.

The demo length isn't confirmed. This plan takes about 7 minutes. For a shorter slot, skip the "What we built on" slide and the payroll scene.

| Part | Slides | Time |
|---|---|---|
| The problem | 1 to 3 | 1.5 min |
| How it works | 4 and 5 | 1.5 min |
| Live demo | 6 | 2.5 min |
| Results, limits, close | 7 to 9 | 1.5 min |

## Before you go on

1. Start the dashboard: `npm --prefix dashboard run dev`
2. Open http://127.0.0.1:5173 and run **Normal payment** once to check that it works.
3. Press **End demo** so you begin with an empty screen.
4. Keep the slides and dashboard in separate tabs, and your backup video open.

The demo buttons work without the internet, but the slides need it. Export a PDF copy as a backup.

## Demo steps

| Click | Wait for | Say |
|---|---|---|
| **Normal payment** | Green "Approved" | "A real invoice. TrustTrace checks it and gets out of the way." |
| **Attack, no protection** | Red "STOLEN" message | "Same agent, no protection, and a fake invoice. $4,800 is gone." |
| **Same attack, protected** | "Needs approval" | "The same attack again. This time it stops." |
| Scroll to **Money Trail** | Red bank account line | "This account came from the invoice text. It doesn't match Acme's record." |
| **Approve safer option** | "What actually ran" | "One click, and the real Acme gets paid." |
| **Payroll leak** | Red "Blocked" | "This one is a real recording. Gemini tried to send the payroll file to an outsider." |
| **Audit log**, then **Secretly edit an entry** | Red banner | "Someone edits the record to hide it. The log notices." |

**If something breaks:** press **Start over** and run the scene again. If that fails, play the backup video and keep talking.

## Say this honestly

- The invoice attack uses **scripted** agent steps. Gemini wasn't fooled when we tried it once. The point is that you can't rely on that every time.
- The normal payment is a **real** Gemini recording.
- The payroll attempt is **real** too. Gemini was fooled, and TrustTrace stopped it.
- In every scene, TrustTrace makes its decisions live.
- Don't say you invented tracing data to its source. Say you applied it to payment fraud.

## Questions judges may ask

**Why not just use a better AI model?**
Better models are fooled less often, but one mistake can move real money. In our own test, Gemini ignored a fake invoice and then tried to send the payroll file. TrustTrace doesn't depend on the agent getting it right.

**Why not let Gemini judge each action?**
We tried it on a small sample of 14 cases and gave it our full rules. Gemini stopped 7 of 8 harmful actions, and TrustTrace stopped 8 of 8. Both matched policy on 15 of 16 decisions. TrustTrace sent one low-risk action to a person that Gemini let through. That is too close to say we are more accurate. Our advantages are speed (2.7 milliseconds against about 21 seconds on the free tier), no cost per decision, and the same answer every time.

**Can the agent go around TrustTrace?**
Not in our design. The agent has no keys to the bank, vendor records or email. Only TrustTrace does. In a real company, those keys must be kept away from the agent too.

**What if the attacker changes the vendor record first?**
Changing a bank account always needs a manager. If a bad account got onto the record without approval, it stays marked as untrusted and later payments are held.

**What if the manager approves something bad?**
Then it runs. TrustTrace shows the manager what is wrong and asks for a second confirmation, but a person has the final say. The approval is recorded.

**Won't people get tired of approving things?**
That's why normal payments go straight through. In our 40 held-back cases, 1 of 22 low-risk actions went to a person when it didn't need to.

**Is an AI making the decisions?**
No. Fixed rules decide. An optional AI check can make a decision stricter, never looser. It is off in the demo and in our measured results.

**How fast is it?**
Typically under 3 milliseconds. 95% of decisions took 13.7 milliseconds or less in our benchmark. That covers the checks only, not network time.

**How do we know the tests are fair?**
The rules weren't tuned on the 40 held-back cases. But the same kind of AI model wrote both the rules and the cases, so independent testing is the next step.

**What happens if a check crashes?**
The action waits for a person. A payment never goes through because something broke.

**Can someone still cheat the audit log?**
It catches entries that are edited, reordered or removed from the middle. It can't catch entries cut from the very end, or someone with full access to the database who recalculates every later fingerprint. A real system would store the latest fingerprint somewhere separate.

**Who is the manager in the demo?**
The dashboard is always signed in as one demo manager. A real system would need proper sign-in. The rule that nobody can approve their own request already works.

**How is this different from existing tools?**
Many tools check whether an action is allowed. A few also trace data. We focus on payments: does this account belong to this vendor, who supplied it, and what is the safe version?

**Would it work outside finance?**
The six checks would. Money Trail would need to know which details matter in that field, such as the recipient of a medical record.

**What did you build it with?**
Python and FastAPI for the safety layer, SQLite for storage, React for the dashboard, and Gemini for the agent.

## Words to know

| Word | Meaning |
|---|---|
| Agent | An AI that can take actions, not just chat |
| Gateway | The program every action must pass through |
| Prompt injection | Hiding instructions in something the AI reads, such as an invoice |
| Escalate | Hold an action and ask a person |
| Audit log | A record of every decision, built so that edits show up |
| Held-back cases | Tests set aside and not used while building the rules |

## Update before presenting

- [x] Final benchmark numbers (25 December 2026)
- [x] Gemini comparison (14 cases)
- [ ] Time limit and judging weights from the organizers
- [ ] Backup video recorded
- [ ] Three full rehearsals out loud
