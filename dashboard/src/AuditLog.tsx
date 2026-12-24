import { motion } from "motion/react";
import { useState } from "react";
import { demo as send, usePoll, type Audit, type DemoState } from "./api";
import { eventName, time, title } from "./format";
import { Empty, Mark, spring } from "./parts";

const SHOWN = 200;

function summary(event: string, data: unknown): string {
  const d = (data ?? {}) as Record<string, any>;
  if (event === "decision" && d.tool) return `${title(d.tool, d.args ?? {})}: ${String(d.verdict).toLowerCase()}`;
  if (event === "tool_result") return `Result: ${d.status}`;
  if (event.startsWith("approval") && d.approver) return `By ${d.approver}`;
  if (event === "session_created") return String(d.goal ?? "");
  return "";
}

export function AuditLog({ demo, reload }: { demo: DemoState | null; reload: () => void }) {
  const { data, reload: refresh } = usePoll<Audit>("/v1/audit", 2000);
  const [busy, setBusy] = useState(false);
  if (!data) return <p className="quiet">Loading the audit log…</p>;
  if (!data.entries.length) return <Empty title="The log is empty">Every decision, approval and result is recorded here. Run a scene on the Live page to see it fill up.</Empty>;

  async function tamper() {
    setBusy(true);
    await send("tamper").catch(() => {});
    reload();
    await refresh();
    setBusy(false);
  }

  return (
    <>
      <motion.div key={String(data.chain_valid)} className={`banner ${data.chain_valid ? "good" : "bad"}`} role="status"
        initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }} transition={spring}>
        <Mark tone={data.chain_valid ? "good" : "bad"} />
        <div>
          <strong>{data.chain_valid ? "The log is intact" : "Someone changed the log"}</strong>
          <span>{data.chain_valid
            ? `All ${data.entries.length} entries match their recorded fingerprints.`
            : "At least one past entry was edited or removed after it was recorded."}</span>
        </div>
        {demo?.active && !demo.tampered && <button disabled={busy} onClick={tamper}>Secretly edit an entry</button>}
      </motion.div>
      {demo?.error && <p className="error" role="alert">{demo.error}</p>}
      <ol className="panel log" reversed>
        {data.entries.slice(-SHOWN).reverse().map((e) => (
          <li key={e.seq}>
            <details>
              <summary>
                <span className="quiet">{e.seq}</span>
                <strong>{eventName(e.event)}</strong>
                <span>{summary(e.event, e.data)}</span>
                <span className="quiet">{time(e.ts)}</span>
              </summary>
              <pre>{JSON.stringify(e.data, null, 2)}</pre>
              <p className="quiet">Fingerprint: <code>{e.hash}</code></p>
            </details>
          </li>
        ))}
      </ol>
      {data.entries.length > SHOWN && <p className="quiet">Showing the latest {SHOWN} of {data.entries.length} entries.</p>}
    </>
  );
}
