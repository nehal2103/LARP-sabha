import { useEffect, useState } from "react";
import { decide, type Approval } from "./api";
import { title } from "./format";
import { Empty, Fields, Reasons, Receipt } from "./parts";

function TimeLeft({ until }: { until: number }) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.floor(until - now));
  return <span className="quiet">Expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>;
}

function Card({ approval, onDone }: { approval: Approval; onDone: (message: string) => void }) {
  const { action } = approval;
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const risky = action.risk === "critical" || action.receipt.some((line) => line.result !== "OK");

  async function send(decision: "approve" | "reject", option: "original" | "safer" = "original") {
    setBusy(true);
    setError("");
    try {
      const result = await decide(approval.approval_id, decision, option);
      const name = title(action.tool, action.args);
      onDone(decision === "reject" ? `Rejected: ${name}`
        : result.status === "executed" ? `Approved and run: ${name}` : `Approved, but it didn't run: ${name}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Try again.");
      setBusy(false);
      setConfirming(false);
    }
  }

  return (
    <article className="card">
      <header>
        <h2>{title(action.tool, action.args)}</h2>
        <TimeLeft until={approval.expires_at} />
      </header>
      <p className="quiet">{action.user_id} asked: “{action.goal}”</p>
      <Reasons action={action} />
      <Receipt lines={action.receipt} />
      <div className="options">
        <section>
          <h3>What the agent proposed</h3>
          <Fields args={action.args} />
        </section>
        {action.safer_option && (
          <section className="safer">
            <h3>Safer option</h3>
            <Fields args={action.safer_option.args} compare={action.args} />
          </section>
        )}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {confirming ? (
        <div className="buttons" role="group" aria-label="Confirm approval">
          <strong>This action failed a check. Run it exactly as proposed?</strong>
          <button className="danger" disabled={busy} onClick={() => send("approve")}>Yes, run it</button>
          <button disabled={busy} onClick={() => setConfirming(false)}>Go back</button>
        </div>
      ) : (
        <div className="buttons">
          {action.safer_option && <button className="primary" disabled={busy} onClick={() => send("approve", "safer")}>Approve safer option</button>}
          {risky
            ? <button disabled={busy} onClick={() => setConfirming(true)}>Approve original…</button>
            : <button className={action.safer_option ? "" : "primary"} disabled={busy} onClick={() => send("approve")}>Approve</button>}
          <button disabled={busy} onClick={() => send("reject")}>Reject</button>
        </div>
      )}
    </article>
  );
}

export function Approvals({ approvals, reload }: { approvals: Approval[] | null; reload: () => void }) {
  const [message, setMessage] = useState("");
  const done = (text: string) => {
    setMessage(text);
    reload();
  };
  return (
    <>
      <p className="notice" role="status">{message}</p>
      {!approvals ? <p className="quiet">Loading approvals…</p>
        : !approvals.length ? <Empty title="Nothing needs you right now">Risky actions wait here until a manager decides.</Empty>
        : approvals.map((a) => <Card key={a.approval_id} approval={a} onDone={done} />)}
    </>
  );
}
