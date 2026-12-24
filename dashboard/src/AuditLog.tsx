import { usePoll, type Audit } from "./api";
import { eventName, time } from "./format";
import { Empty } from "./parts";

const SHOWN = 200;

export function AuditLog() {
  const { data } = usePoll<Audit>("/v1/audit", 3000);
  if (!data) return <p className="quiet">Loading the audit log…</p>;
  if (!data.entries.length) return <Empty title="The log is empty">Every decision, approval and result is recorded here.</Empty>;
  return (
    <>
      <div className={`banner ${data.chain_valid ? "good" : "bad"}`} role="status">
        <strong>{data.chain_valid ? "✓ The log is intact" : "✕ The log has been changed"}</strong>
        <span>{data.chain_valid
          ? `All ${data.entries.length} entries match their recorded fingerprints.`
          : "At least one past entry was edited or removed after it was recorded."}</span>
      </div>
      <div className="scroll">
        <table className="log">
          <thead><tr><th>#</th><th>Time</th><th>Event</th><th>Details</th><th>Fingerprint</th></tr></thead>
          <tbody>
            {data.entries.slice(-SHOWN).reverse().map((e) => (
              <tr key={e.seq}>
                <td>{e.seq}</td>
                <td>{time(e.ts)}</td>
                <td>{eventName(e.event)}</td>
                <td><details><summary>Show</summary><pre>{JSON.stringify(e.data, null, 2)}</pre></details></td>
                <td><code title={e.hash}>{e.hash.slice(0, 10)}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.entries.length > SHOWN && <p className="quiet">Showing the latest {SHOWN} of {data.entries.length} entries.</p>}
    </>
  );
}
