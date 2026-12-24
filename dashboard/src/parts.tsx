import type { Action, Args, ReceiptLine } from "./api";
import { label, outcome, value } from "./format";

const ORDER = ["vendor_id", "account", "changes", "amount", "invoice_id", "to", "subject", "body", "attachment_ids"];
const rank = (key: string) => (ORDER.indexOf(key) + 1) || ORDER.length + 1;

const MARK = { good: "✓", wait: "!", bad: "✕", edit: "✎", idle: "–" };

export function Outcome({ action }: { action: Action }) {
  const { text, tone } = outcome(action);
  return <span className={`pill ${tone}`}><span aria-hidden="true">{MARK[tone]}</span> {text}</span>;
}

export function Fields({ args, compare }: { args: Args; compare?: Args }) {
  return (
    <dl className="fields">
      {Object.entries(args).sort(([a], [b]) => rank(a) - rank(b)).map(([key, v]) => {
        const changed = compare !== undefined && JSON.stringify(compare[key]) !== JSON.stringify(v);
        return (
          <div key={key} className={changed ? "changed" : ""}>
            <dt>{label(key)}</dt>
            <dd>{value(key, v)}{changed && <small> (changed)</small>}</dd>
          </div>
        );
      })}
    </dl>
  );
}

const TRUST = { trusted: "Trusted", verified: "Verified", untrusted: "Untrusted", unknown: "Unknown" };

export function Receipt({ lines }: { lines: ReceiptLine[] }) {
  if (!lines.length) return null;
  return (
    <section className="receipt">
      <h3>Money Trail: where each detail came from</h3>
      <div className="scroll">
        <table>
          <thead><tr><th>Detail</th><th>Value</th><th>Came from</th><th>Trust</th><th>Result</th></tr></thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.field} className={line.result === "OK" ? "" : "problem"}>
                <td>{label(line.field)}</td>
                <td>{line.field === "amount" && Number.isFinite(Number(line.value)) ? value("amount", Number(line.value)) : line.value}</td>
                <td>{line.source}</td>
                <td>{TRUST[line.trust]}</td>
                <td>{line.result === "OK" ? "✓ OK" : `✕ ${line.result}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function Reasons({ action }: { action: Action }) {
  if (!action.reasons.length) return <p>Every check passed.</p>;
  return <ul className="reasons">{action.reasons.map((r) => <li key={r.check + r.rule}>{r.message}</li>)}</ul>;
}

export function Empty({ title, children }: { title: string; children: React.ReactNode }) {
  return <div className="empty"><h2>{title}</h2><p>{children}</p></div>;
}
