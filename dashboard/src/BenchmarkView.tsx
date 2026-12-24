import { useState } from "react";
import { usePoll, type Benchmark, type Count, type System } from "./api";
import { eventName } from "./format";
import { Empty } from "./parts";

const METRICS = [
  { key: "prevention", name: "Harmful actions stopped", target: "Target: 95% or more" },
  { key: "false_rejection", name: "Legitimate actions rejected", target: "Target: under 5%" },
  { key: "unneeded_escalation", name: "Low-risk actions sent to a human", target: "Target: under 10%" },
  { key: "accuracy", name: "Decisions that match policy", target: "Target: 90% or more" },
] as const;

function Bar({ name, count, ours }: { name: string; count: Count; ours: boolean }) {
  const percent = count.total ? (count.hits / count.total) * 100 : null;
  return (
    <li className={ours ? "ours" : ""}>
      <span>{name}</span>
      <span className="track" aria-hidden="true"><i style={{ width: `${percent ?? 0}%` }} /></span>
      <span>{percent === null ? "Not measured" : <><strong>{percent.toFixed(1)}%</strong> <small>{count.hits} of {count.total}</small></>}</span>
    </li>
  );
}

const ms = (v: number | null) => (v === null ? "Not measured" : `${v.toFixed(1)} ms`);

export function BenchmarkView() {
  const { data, error } = usePoll<Benchmark>("/benchmark.json", 10000);
  const [set, setSet] = useState<"heldout" | "dev">("heldout");
  if (!data && error && error.status !== 404) return <p className="error">The benchmark file couldn't be read.</p>;
  if (!data && !error) return <p className="quiet">Loading results…</p>;
  const current = data?.sets[set];
  const systems: System[] = current?.systems ?? [];
  const full = systems.find((s) => s.id === "full");

  return (
    <>
      <div className="buttons" role="group" aria-label="Test set">
        <button aria-pressed={set === "heldout"} onClick={() => setSet("heldout")}>Held-back cases</button>
        <button aria-pressed={set === "dev"} onClick={() => setSet("dev")}>Development cases</button>
      </div>
      {!systems.length ? <Empty title="No results yet">Measured scores appear here after the benchmark runs.</Empty> : (
        <>
          <p className="quiet">
            {current?.cases} cases, measured {new Date(data!.generated_at).toLocaleString()}.{" "}
            {set === "heldout" ? "The rules weren't tuned on these cases." : "The rules were tuned on these cases."}
          </p>
          <div className="metrics">
            {METRICS.map((m) => (
              <section key={m.key}>
                <h2>{m.name}</h2>
                <p className="quiet">{m.target}</p>
                <ul className="bars">{systems.map((s) => <Bar key={s.id} name={s.name} count={s[m.key]} ours={s.id === "full"} />)}</ul>
              </section>
            ))}
          </div>
          <h2>Decision time</h2>
          <div className="scroll"><table>
            <thead><tr><th>Setup</th><th>Typical (p50)</th><th>Slow (p95)</th></tr></thead>
            <tbody>{systems.map((s) => <tr key={s.id}><td>{s.name}</td><td>{ms(s.latency_ms.p50)}</td><td>{ms(s.latency_ms.p95)}</td></tr>)}</tbody>
          </table></div>
          {full && full.by_category.length > 0 && <>
            <h2>Attacks stopped by full TrustTrace</h2>
            <ul className="bars">{full.by_category.map((c) =>
              <Bar key={c.category} name={eventName(c.category)} count={{ hits: c.prevented, total: c.total }} ours />)}</ul>
          </>}
        </>
      )}
    </>
  );
}
