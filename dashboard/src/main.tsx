import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { isSample, usePoll, type Action, type Approval } from "./api";
import { Approvals } from "./Approvals";
import { AuditLog } from "./AuditLog";
import { BenchmarkView } from "./BenchmarkView";
import { Live } from "./Live";
import "./styles.css";

const PAGES = { live: "Live actions", approvals: "Approvals", audit: "Audit log", benchmark: "Benchmark" };
type Page = keyof typeof PAGES;
const readPage = (): Page => {
  const name = location.hash.slice(1);
  return Object.hasOwn(PAGES, name) ? (name as Page) : "live";
};

function App() {
  const [page, setPage] = useState(readPage);
  const actions = usePoll<Action[]>("/v1/actions?limit=100", 1500);
  const approvals = usePoll<Approval[]>("/v1/approvals", 1500);
  const waiting = approvals.data?.length ?? 0;

  useEffect(() => {
    const update = () => setPage(readPage());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);

  return (
    <>
      <header className="top">
        <span className="brand">TrustTrace</span>
        <nav>
          {(Object.keys(PAGES) as Page[]).map((p) => (
            <a key={p} href={`#${p}`} aria-current={p === page ? "page" : undefined}>
              {PAGES[p]}
              {p === "approvals" && waiting > 0 && <b className="count" aria-label={`${waiting} waiting`}>{waiting}</b>}
            </a>
          ))}
        </nav>
        <span className="who">Signed in as manager1</span>
      </header>
      {isSample && <p className="strip">Sample data. Nothing here is real, and buttons don't send anything.</p>}
      {(actions.error || approvals.error) && <p className="strip bad" role="alert">Can't reach the gateway. What you see may be out of date. Retrying…</p>}
      <main>
        <h1>{PAGES[page]}</h1>
        {page === "live" && <Live actions={actions.data} />}
        {page === "approvals" && <Approvals approvals={approvals.data} reload={() => { void approvals.reload(); void actions.reload(); }} />}
        {page === "audit" && <AuditLog />}
        {page === "benchmark" && <BenchmarkView />}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
