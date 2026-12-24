import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Action, Approval, DemoState } from "./api";
import { Asked, Decide, TimeLeft } from "./Approvals";
import { DemoBar } from "./DemoBar";
import { outcome, time, title } from "./format";
import { CheckPath, Empty, Fields, Mark, Outcome, Reasons, Receipt, spring } from "./parts";

function Tiles({ actions }: { actions: Action[] }) {
  const count = (test: (a: Action) => boolean) => actions.filter(test).length;
  const tiles = [
    ["Actions checked", actions.length],
    ["Ran", count((a) => a.status === "executed")],
    ["Blocked or rejected", count((a) => a.status === "rejected")],
    ["Waiting for you", count((a) => a.status === "pending_approval")],
  ] as const;
  return (
    <dl className="tiles">
      {tiles.map(([name, n]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd><motion.span key={n} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={spring}>{n}</motion.span></dd>
        </div>
      ))}
    </dl>
  );
}

function Detail({ action, approval, reload }: { action: Action; approval?: Approval; reload: () => void }) {
  return (
    <>
      <header className="row"><Outcome action={action} />{approval && <TimeLeft until={approval.expires_at} />}</header>
      <h2>{title(action.tool, action.args)}</h2>
      <Asked action={action} />
      <CheckPath action={action} />
      <Reasons action={action} />
      <Receipt lines={action.receipt} />
      {approval ? <Decide key={approval.approval_id} approval={approval} reload={reload} /> : (
        <div className="options">
          <div className="option"><h3>The agent proposed</h3><Fields args={action.args} /></div>
          {action.modified_args && <div className="option safer"><h3>What actually ran</h3><Fields args={action.modified_args} compare={action.args} /></div>}
        </div>
      )}
      {action.agent_reason && <p className="quiet">The agent said, and we don’t rely on it: “{action.agent_reason}”</p>}
      <p className="quiet">Risk: {action.risk}. Checked in {action.latency_ms.toFixed(1)} ms.</p>
    </>
  );
}

interface Props {
  actions: Action[] | null;
  approvals: Approval[] | null;
  demo: DemoState | null;
  reload: () => void;
}

export function Live({ actions, approvals, demo, reload }: Props) {
  const [picked, setPicked] = useState<string | null>(null);
  const action = actions?.find((a) => a.action_id === picked) ?? actions?.[0];
  return (
    <>
      <DemoBar state={demo} reload={reload} onStart={() => setPicked(null)} />
      {actions && action ? (
        <>
          <Tiles actions={actions} />
          <div className="split">
            <ul className="feed" aria-label="Recent actions">
              <AnimatePresence initial={false}>
                {actions.map((a) => (
                  <motion.li key={a.action_id} layout="position" transition={spring}
                    initial={{ opacity: 0, y: -20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
                    <button aria-pressed={a === action} onClick={() => setPicked(a.action_id)}>
                      {a === action && <motion.i layoutId="selected" className="selected" transition={spring} />}
                      <Mark tone={outcome(a).tone} />
                      <span><strong>{title(a.tool, a.args)}</strong><small>{outcome(a).text}, {time(a.created_at)}</small></span>
                    </button>
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
            <motion.article key={action.action_id} className="panel detail" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={spring}>
              <Detail action={action} approval={approvals?.find((a) => a.approval_id === action.approval_id)} reload={reload} />
            </motion.article>
          </div>
        </>
      ) : actions && <Empty title="Nothing has happened yet">No agent has tried anything. Pick a scene above and watch TrustTrace check each step.</Empty>}
    </>
  );
}
