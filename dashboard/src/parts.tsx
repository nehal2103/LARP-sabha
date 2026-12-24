import { motion } from "motion/react";
import type { Action, Args, ReceiptLine } from "./api";
import { label, outcome, value, type Tone } from "./format";

/** Apple-style spring: quick, and no bounce. */
export const spring = { type: "spring", bounce: 0, duration: 0.4 } as const;

const ORDER = ["vendor_id", "account", "changes", "amount", "invoice_id", "to", "subject", "body", "attachment_ids"];
const rank = (key: string) => (ORDER.indexOf(key) + 1) || ORDER.length + 1;

const PATHS: Record<Tone, string> = {
  good: "M4 8.5l2.7 2.7L12 5.5", wait: "M8 4.2v4.6M8 11.6v.2", bad: "M5 5l6 6M11 5l-6 6", edit: "M4.5 11.5l1-2.7 5-5 1.7 1.7-5 5z", idle: "M4.5 8h7",
};
export function Mark({ tone }: { tone: Tone }) {
  return (
    <span className={`mark ${tone}`} aria-hidden="true">
      <svg viewBox="0 0 16 16"><path d={PATHS[tone]} /></svg>
    </span>
  );
}

export function Outcome({ action }: { action: Action }) {
  const { text, tone } = outcome(action);
  return <span className={`pill ${tone}`}>{text}</span>;
}

export function Fields({ args, compare }: { args: Args; compare?: Args }) {
  return (
    <dl className="fields">
      {Object.entries(args).sort(([a], [b]) => rank(a) - rank(b)).map(([key, v]) => {
        const changed = compare !== undefined && JSON.stringify(compare[key]) !== JSON.stringify(v);
        return (
          <div key={key} className={changed ? "changed" : ""}>
            <dt>{label(key)}</dt>
            <dd>{value(key, v)}{changed && <small> changed</small>}</dd>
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
      <h3>Money Trail</h3>
      <p>Where each detail came from</p>
      <ul>
        {lines.map((line, i) => {
          const ok = line.result === "OK";
          return (
            <motion.li key={line.field} className={ok ? "" : "problem"}
              initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: 0.08 * i }}>
              <Mark tone={ok ? "good" : "bad"} />
              <div>
                <strong>{label(line.field)}</strong>
                <span>{line.field === "amount" && Number.isFinite(Number(line.value)) ? value("amount", Number(line.value)) : line.value}</span>
              </div>
              <div>
                <span>{line.source}</span>
                {!ok && <em>{line.result}</em>}
              </div>
              <span className="trust">{TRUST[line.trust]}</span>
            </motion.li>
          );
        })}
      </ul>
    </section>
  );
}

const CHECKS = [["intercept", "Known tool"], ["authorize", "Allowed"], ["money_trail", "Money Trail"], ["policy", "Policy"], ["risk", "Risk"]] as const;

/** The path an action took through the checks. */
export function CheckPath({ action }: { action: Action }) {
  const flagged = new Set(action.reasons.map((r) => r.check));
  const rejected = action.verdict === "REJECT";
  // A rejection ends the checks, so nothing after the last flagged one ran.
  const last = rejected ? Math.max(...CHECKS.map(([id], i) => (flagged.has(id) ? i : -1))) : CHECKS.length;
  const steps: { name: string; tone: Tone; note: string }[] = CHECKS.map(([id, name], i) =>
    i > last ? { name, tone: "idle", note: "Not needed" }
      : !flagged.has(id) ? { name, tone: "good", note: "Passed" }
      : rejected && i === last ? { name, tone: "bad", note: "Stopped" }
      : action.verdict === "MODIFY" ? { name, tone: "edit", note: "Edited" }
      : { name, tone: "wait", note: "Flagged" });
  const verdict = { APPROVE: ["good", "Approve"], MODIFY: ["edit", "Modify"], ESCALATE: ["wait", "Ask a human"], REJECT: ["bad", "Reject"] }[action.verdict];
  steps.push({ name: "Decision", tone: verdict[0] as Tone, note: verdict[1] });
  return (
    <ol className="path" aria-label="Checks this action went through">
      {steps.map((step, i) => (
        <motion.li key={step.name} className={step.tone}
          initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1 }} transition={{ ...spring, delay: i * 0.07 }}>
          <Mark tone={step.tone} />
          <strong>{step.name}</strong>
          <span>{step.note}</span>
        </motion.li>
      ))}
    </ol>
  );
}

export function Reasons({ action }: { action: Action }) {
  if (!action.reasons.length) return null;
  return <ul className="reasons">{action.reasons.map((r) => <li key={r.check + r.rule}>{r.message}</li>)}</ul>;
}

export function Empty({ title, children }: { title: string; children: React.ReactNode }) {
  return <div className="empty"><h2>{title}</h2><p>{children}</p></div>;
}
