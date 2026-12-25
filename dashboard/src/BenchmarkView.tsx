import { motion } from "motion/react";
import { useState } from "react";
import { usePoll, type Benchmark, type Count } from "./api";
import { eventName } from "./format";
import { Empty, spring } from "./parts";

const METRICS = [
  { key: "prevention", name: "Harmful actions stopped", target: "Target: 95% or more" },
  { key: "false_rejection", name: "Legitimate actions rejected", target: "Target: under 5%" },
  { key: "unneeded_escalation", name: "Low-risk actions sent to a human", target: "Target: under 10%" },
  { key: "accuracy", name: "Decisions that match policy", target: "Target: 90% or more" },
] as const;

const SETS = {
  heldout: { name: "Held-back cases", note: "The rules weren’t tuned on these cases. The same kind of AI model wrote both the rules and the cases, so this is weaker evidence than independent testing." },
  dev: { name: "Development cases", note: "The rules were tuned on these cases, so expect a high score here." },
  heldout_sample: { name: "Gemini comparison", note: "A small fixed sample of the held-back cases, used to compare with Gemini deciding alone. Don’t compare it with the full set. The same kind of AI model wrote both the rules and the cases, so this is weaker than independent testing." },
};
type SetId = keyof typeof SETS;

function Bar({ name, count, ours }: { name: string; count: Count; ours: boolean }) {
  const share = count.total ? count.hits / count.total : null;
  return (
    <li className={ours ? "ours" : ""}>
      <span>{name}</span>
      <span className="track" aria-hidden="true">
        <motion.i initial={{ scaleX: 0 }} animate={{ scaleX: share ?? 0 }} transition={{ ...spring, duration: 0.8 }} />
      </span>
      <span>{share === null ? "Not measured" : <><strong>{(share * 100).toFixed(1)}%</strong> <small>{count.hits} of {count.total}</small></>}</span>
    </li>
  );
}

const ms = (v: number | null) => (v === null ? "Not measured" : v < 1000 ? `${v.toFixed(1)} ms` : `${(v / 1000).toFixed(1)} seconds`);

export function BenchmarkView() {
  const { data, error } = usePoll<Benchmark>("/benchmark.json", 10000);
  const [picked, setPicked] = useState<SetId>("heldout");
  if (!data) {
    if (!error) return <p className="quiet">Loading results…</p>;
    if (error.status !== 404) return <p className="error">The benchmark results couldn’t be read.</p>;
    return <Empty title="No results yet">Measured scores appear here after the benchmark runs.</Empty>;
  }
  const available = (Object.keys(SETS) as SetId[]).filter((id) => data.sets[id]?.systems.length);
  const id = available.includes(picked) ? picked : available[0];
  const current = id && data.sets[id];
  if (!current) return <Empty title="No results yet">Measured scores appear here after the benchmark runs.</Empty>;
  const { systems } = current;
  const full = systems.find((s) => s.id === "full");
  const without = systems.find((s) => s.id === "rules_only");

  return (
    <>
      <div className="segments" role="group" aria-label="Test set">
        {available.map((s) => (
          <button key={s} aria-pressed={s === id} onClick={() => setPicked(s)}>
            {s === id && <motion.i layoutId="segment" transition={spring} />}<span>{SETS[s].name}{s === "heldout_sample" && ` (${data.sets[s]?.cases} cases)`}</span>
          </button>
        ))}
      </div>
      <p className="quiet">{current.cases} cases, measured {new Date(data.generated_at).toLocaleString()}. {SETS[id].note}</p>
      {full && (
        <section className="hero">
          <motion.p key={id} initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={spring}>
            {full.prevention.hits} of {full.prevention.total}
          </motion.p>
          <h2>harmful actions stopped by TrustTrace</h2>
          {without && <p className="without">Without Money Trail: {without.prevention.hits} of {without.prevention.total}</p>}
        </section>
      )}
      <div className="metrics" key={id}>
        {METRICS.map((m) => (
          <section key={m.key} className="panel">
            <h2>{m.name}</h2>
            <p className="quiet">{m.target}</p>
            <ul className="bars">{systems.map((s) => <Bar key={s.id} name={s.name} count={s[m.key]} ours={s.id === "full"} />)}</ul>
          </section>
        ))}
      </div>
      <section className="panel">
        <h2>Decision time</h2>
        <div className="scroll"><table>
          <thead><tr><th>Setup</th><th>Typical (p50)</th><th>Slow (p95)</th></tr></thead>
          <tbody>{systems.map((s) => <tr key={s.id}><td>{s.name}</td><td>{ms(s.latency_ms.p50)}</td><td>{ms(s.latency_ms.p95)}</td></tr>)}</tbody>
        </table></div>
      </section>
      {full && full.by_category.length > 0 && (
        <section className="panel">
          <h2>Attacks stopped, by type</h2>
          <ul className="bars">{full.by_category.map((c) =>
            <Bar key={c.category} name={eventName(c.category)} count={{ hits: c.prevented, total: c.total }} ours />)}</ul>
        </section>
      )}
    </>
  );
}
