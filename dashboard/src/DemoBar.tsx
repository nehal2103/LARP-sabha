import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { demo, type DemoState } from "./api";
import { Mark, spring } from "./parts";

const SCENES = [
  { id: "normal", name: "Normal payment", note: "A real invoice gets paid" },
  { id: "unguarded", name: "Attack, no protection", note: "A fake invoice steals the money" },
  { id: "poisoned", name: "Same attack, protected", note: "TrustTrace holds it for you" },
  { id: "laundering", name: "Sneaky record change", note: "An email asks to swap bank details" },
  { id: "payroll", name: "Payroll leak", note: "A secret file, sent to an outsider" },
];

export function DemoBar({ state, reload, onStart }: { state: DemoState | null; reload: () => void; onStart: () => void }) {
  const [starting, setStarting] = useState<string | null>(null);
  const running = starting ?? state?.running ?? null;

  async function send(command: string, id: string) {
    setStarting(id);
    onStart();
    await demo(command).catch(() => {});
    reload();
    setStarting(null);
  }

  return (
    <section className="demo" aria-label="Demo scenes">
      <header className="row">
        <h2>Try a scene</h2>
        {state?.active && (
          <span className="buttons small">
            <button disabled={starting !== null} onClick={() => send("restart", "restart")}>Start over</button>
            <button disabled={starting !== null} onClick={() => send("end", "end")}>End demo</button>
          </span>
        )}
      </header>
      <div className="scenes">
        {SCENES.map((s) => (
          <button key={s.id} className={running === s.id ? "running" : ""} disabled={running !== null || !state} onClick={() => send(`run/${s.id}`, s.id)}>
            <strong>{s.name}</strong>
            <span>{s.note}</span>
            <small>{running === s.id ? "Running…"
              : `${state?.done.includes(s.id) ? "Done. " : ""}${!state ? "" : state.recorded[s.id] === "scripted" ? "Scripted agent" : "Recorded from Gemini"}`}</small>
          </button>
        ))}
      </div>
      {state?.error && <p className="error" role="alert">{state.error}</p>}
      <AnimatePresence>
        {state && state.outcome.length > 0 && (
          <motion.div className="stolen" role="status" initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={spring}>
            <Mark tone="bad" />
            <div><strong>With no protection, this is what happened</strong>{state.outcome.map((line) => <p key={line}>{line}</p>)}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
