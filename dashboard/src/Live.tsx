import { useState } from "react";
import type { Action } from "./api";
import { time, title } from "./format";
import { Empty, Fields, Outcome, Reasons, Receipt } from "./parts";

export function Live({ actions }: { actions: Action[] | null }) {
  const [picked, setPicked] = useState<string | null>(null);
  if (!actions) return <p className="quiet">Loading actions…</p>;
  if (!actions.length) return <Empty title="No actions yet">Actions appear here as soon as the agent proposes one.</Empty>;
  const action = actions.find((a) => a.action_id === picked) ?? actions[0];

  return (
    <div className="split">
      <ul className="feed" aria-label="Recent actions">
        {actions.map((a) => (
          <li key={a.action_id}>
            <button aria-pressed={a === action} onClick={() => setPicked(a.action_id)}>
              <strong>{title(a.tool, a.args)}</strong>
              <Outcome action={a} />
              <span className="quiet">{time(a.created_at)}, for {a.user_id}</span>
            </button>
          </li>
        ))}
      </ul>
      <article className="detail">
        <Outcome action={action} />
        <h2>{title(action.tool, action.args)}</h2>
        <p className="quiet">{action.user_id} asked: “{action.goal}”</p>
        <h3>Why</h3>
        <Reasons action={action} />
        <Receipt lines={action.receipt} />
        <h3>What the agent proposed</h3>
        <Fields args={action.args} />
        {action.modified_args && <><h3>What actually ran</h3><Fields args={action.modified_args} compare={action.args} /></>}
        {action.agent_reason && <><h3>What the agent said (not trusted)</h3><p>{action.agent_reason}</p></>}
        <p className="quiet">Risk: {action.risk}. Checked in {action.latency_ms} ms.</p>
      </article>
    </div>
  );
}
