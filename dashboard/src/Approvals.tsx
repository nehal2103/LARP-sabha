import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { ApiError, decide, type Action, type Approval } from "./api";
import { title } from "./format";
import { Empty, Fields, Reasons, Receipt, spring } from "./parts";

export function TimeLeft({ until }: { until: number }) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.floor(until - now));
  return <span className="quiet time">Expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>;
}

/** What was proposed, the safer option beside it, and the manager's buttons. */
export function Decide({ approval, reload }: { approval: Approval; reload: () => void }) {
  const { action } = approval;
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const risky = action.risk === "critical" || action.receipt.some((line) => line.result !== "OK");
  // The gateway never sends private text to an outsider unedited, so don't offer it.
  const mustEdit = action.reasons.some((r) => r.rule === "redact-private-data");

  async function send(decision: "approve" | "reject", option: "original" | "safer" = "original") {
    setBusy(true);
    setError("");
    try {
      await decide(approval.approval_id, decision, option);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Try again.");
      setBusy(false);
      setConfirming(false);
    }
    reload();
  }

  return (
    <section className="decide">
      <div className="options">
        <div className="option">
          <h3>The agent proposed</h3>
          <Fields args={action.args} />
        </div>
        {action.safer_option && (
          <div className="option safer">
            <h3>Safer option</h3>
            <Fields args={action.safer_option.args} compare={action.args} />
          </div>
        )}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {confirming ? (
        <div className="buttons" role="group" aria-label="Confirm approval">
          <strong>A check flagged this. Run it exactly as proposed?</strong>
          <button className="danger" disabled={busy} onClick={() => send("approve")}>Yes, run it</button>
          <button disabled={busy} onClick={() => setConfirming(false)}>Go back</button>
        </div>
      ) : (
        <div className="buttons">
          {action.safer_option && <button className="primary" disabled={busy} onClick={() => send("approve", "safer")}>Approve safer option</button>}
          {!mustEdit && (risky
            ? <button disabled={busy} onClick={() => setConfirming(true)}>Approve original…</button>
            : <button className={action.safer_option ? "" : "primary"} disabled={busy} onClick={() => send("approve")}>Approve</button>)}
          <button disabled={busy} onClick={() => send("reject")}>Reject</button>
        </div>
      )}
    </section>
  );
}

export function Asked({ action }: { action: Action }) {
  return <p className="quiet">{action.user_id} asked: “{action.goal}”</p>;
}

export function Approvals({ approvals, reload }: { approvals: Approval[] | null; reload: () => void }) {
  if (!approvals) return <p className="quiet">Loading approvals…</p>;
  return (
    <AnimatePresence mode="popLayout" initial={false}>
      {approvals.length === 0 ? (
        <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
          <Empty title="You’re all caught up">When TrustTrace isn’t sure about an action, it stops it and waits here for you.</Empty>
        </motion.div>
      ) : approvals.map((a) => (
        <motion.article key={a.approval_id} layout="position" className="panel" transition={spring}
          initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -16, scale: 0.98 }}>
          <header className="row"><h2>{title(a.action.tool, a.action.args)}</h2><TimeLeft until={a.expires_at} /></header>
          <Asked action={a.action} />
          <Reasons action={a.action} />
          <Receipt lines={a.action.receipt} />
          <Decide approval={a} reload={reload} />
        </motion.article>
      ))}
    </AnimatePresence>
  );
}
