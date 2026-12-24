import { AnimatePresence, motion, MotionConfig } from "motion/react";
import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { usePoll, type Action, type Approval, type DemoState } from "./api";
import { Approvals } from "./Approvals";
import { AuditLog } from "./AuditLog";
import { BenchmarkView } from "./BenchmarkView";
import { Live } from "./Live";
import { spring } from "./parts";
import "./styles.css";

const PAGES = { live: "Live", approvals: "Approvals", audit: "Audit log", benchmark: "Benchmark" };
type Page = keyof typeof PAGES;
const readPage = (): Page => {
  const name = location.hash.slice(1);
  return Object.hasOwn(PAGES, name) ? (name as Page) : "live";
};

function App() {
  const [page, setPage] = useState(readPage);
  const actions = usePoll<Action[]>("/v1/actions?limit=100", 700);
  const approvals = usePoll<Approval[]>("/v1/approvals", 700);
  const demo = usePoll<DemoState>("/demo", 700);
  const waiting = approvals.data?.length ?? 0;
  const { reload: a } = actions, { reload: b } = approvals, { reload: c } = demo;
  const reload = useCallback(() => void Promise.all([a(), b(), c()]), [a, b, c]);
  // While a demo gateway is starting, a short gap in answers is expected.
  const offline = (actions.error || approvals.error) && !demo.data?.busy;

  useEffect(() => {
    const update = () => setPage(readPage());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);

  return (
    <MotionConfig reducedMotion="user">
      <header className="top">
        <span className="brand">TrustTrace</span>
        <nav className="segments">
          {(Object.keys(PAGES) as Page[]).map((p) => (
            <a key={p} href={`#${p}`} aria-current={p === page ? "page" : undefined}>
              {p === page && <motion.i layoutId="page" transition={spring} />}
              <span>{PAGES[p]}</span>
              <AnimatePresence>
                {p === "approvals" && waiting > 0 && (
                  <motion.b key={waiting} className="count" aria-label={`${waiting} waiting`} initial={{ scale: 0.4 }} animate={{ scale: 1 }} exit={{ scale: 0 }} transition={spring}>{waiting}</motion.b>
                )}
              </AnimatePresence>
            </a>
          ))}
        </nav>
        <span className="who">{demo.data?.active ? "Demo, all data is fake" : "Signed in as manager1"}</span>
      </header>
      {offline && <p className="strip" role="alert">{actions.data
        ? "Can’t reach the gateway. What you see may be out of date. Retrying…"
        : "The main gateway isn’t running. You can still run a demo scene."}</p>}
      <main>
        <motion.div key={page} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={spring}>
          <h1 className={page === "live" ? "hidden" : ""}>{PAGES[page]}</h1>
          {page === "live" && <Live actions={actions.data ?? (actions.error ? [] : null)} approvals={approvals.data} demo={demo.data} reload={reload} />}
          {page === "approvals" && <Approvals approvals={approvals.data} reload={reload} />}
          {page === "audit" && <AuditLog demo={demo.data} reload={reload} />}
          {page === "benchmark" && <BenchmarkView />}
        </motion.div>
      </main>
    </MotionConfig>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
