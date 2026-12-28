// Research: watch a topic and get a written summary of new papers, on a real schedule.
import { api, h, icon, markdown, plural } from "./lib.js";
import { app, data, details, ui } from "./store.js";
import { figure } from "./report.js";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const STEPS = {
  search_openalex: "Search OpenAlex", search_arxiv: "Search arXiv", rank_papers: "Check relevance",
  summarize_paper: "Summarize a paper", compile_digest: "Write the report",
};
const TRIGGERS = { schedule: "ran on schedule", catch_up: "caught up after a missed time", manual: "started by you" };

export function researchView() {
  const d = data.digests;
  return [
    h("section", { class: "hero" },
      h("h1", {}, "New papers, while you study"),
      h("p", { class: "lead" }, "Pick a topic and a time. The agent searches OpenAlex and arXiv, keeps what is relevant, and writes you a summary.")),
    form(),
    !d ? null : [
      d.sample_data ? h("p", { class: "note" }, icon("alert", "yellow"), "Using sample papers, because SEARCH_PROVIDER is set to mock.")
        : !d.ai_enabled ? h("p", { class: "note" }, icon("alert", "yellow"), "No AI key is set. The papers are real, but reports quote their abstracts instead of summarizing them.") : null,
      d.digests.length ? d.digests.map(card) : h("p", { class: "muted center" }, "Nothing scheduled yet."),
    ],
  ];
}

function form() {
  const f = (ui.research ??= { topic: "", weekday: "0", time: "09:00", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC", lookback_days: 7, max_papers: 5 });
  const bind = (name, props = {}) => ({ ...props, id: `r-${name}`, value: f[name], data: { k: `r-${name}` }, oninput: (e) => (f[name] = e.target.value) });
  const field = (name, label, control) => h("label", { class: "field", for: `r-${name}` }, h("span", {}, label), control);
  const day = h("select", bind("weekday"), h("option", { value: "every" }, "Every day"), DAYS.map((d, i) => h("option", { value: i }, `Every ${d}`)));
  day.value = f.weekday;
  const zones = Intl.supportedValuesOf?.("timeZone") || [];
  const zone = h("select", bind("timezone"), [...new Set([f.timezone, "UTC", ...zones])].map((z) => h("option", { value: z }, z.replaceAll("_", " "))));
  zone.value = f.timezone;

  return h("form", {
    class: "surface research-form",
    onsubmit: (e) => {
      e.preventDefault();
      app.act(async () => {
        const made = await api("/digests", { ...f, weekday: f.weekday === "every" ? null : Number(f.weekday), lookback_days: Number(f.lookback_days), max_papers: Number(f.max_papers) });
        f.topic = "";
        app.toast(`Scheduled. First run: ${made.next_run_local}.`);
      });
    },
  },
    field("topic", "Topic", h("input", bind("topic", { type: "text", required: true, maxlength: 200, placeholder: "retrieval augmented generation" }))),
    h("div", { class: "fields" },
      field("weekday", "Run", day),
      field("time", "At", h("input", bind("time", { type: "time", required: true }))),
      field("timezone", "Time zone", zone)),
    h("details", details("research-more", { class: "disclosure" }), h("summary", {}, "More options"),
      h("div", { class: "fields" },
        field("lookback_days", "Days to look back the first time", h("input", bind("lookback_days", { type: "number", min: 1, max: 60, required: true }))),
        field("max_papers", "Papers per report", h("input", bind("max_papers", { type: "number", min: 1, max: 10, required: true }))))),
    h("div", { class: "actions" }, h("button", { class: "button", type: "submit" }, "Schedule it")));
}

function card(d) {
  const paused = d.status === "paused";
  const running = d.runs.some((r) => r.status === "running");
  const m = d.metrics;
  const of = (v, empty = "No data") => (v.total ? `${v.good} of ${v.total}` : empty);
  const post = (path) => () => app.act(() => api(`/digests/${d.id}/${path}`, {}));
  return h("section", { class: "surface digest", "aria-label": d.topic },
    h("div", { class: "digest-head" },
      h("div", {}, h("h2", {}, d.topic), h("p", { class: "muted" }, d.schedule_text), h("p", { class: "muted" }, paused ? "Paused" : `Next run: ${d.next_run_local}`)),
      h("div", { class: "actions" },
        h("button", { class: "button small", disabled: running, data: { k: `run-${d.id}` }, onclick: post("run") }, running ? "Running" : "Run now"),
        h("button", { class: "button quiet small", data: { k: `pause-${d.id}` }, onclick: post(paused ? "resume" : "pause") }, paused ? "Resume" : "Pause"))),
    h("dl", { class: "figures inside" },
      figure("Runs completed", of(m.completed)), figure("On time", of(m.on_time)),
      figure("Recovered tasks", of(m.recovered, "Not tested")), figure("Started by you", m.manual_runs.total)),
    d.runs.map((r, i) => run(d, r, i === 0)));
}

function run(d, r, newest) {
  const key = `run-${r.id}`;
  if (newest && !ui.open.has(`seen-${key}`)) { ui.open.add(`seen-${key}`); ui.open.add(key); }
  const done = r.tasks.filter((t) => t.status === "done").length;
  const mark = { running: ["writing", "quiet"], done: ["check", "green"], failed: ["alert", "red"] }[r.status];
  const word = { running: `Working, ${plural(done, "step")} done`, done: "Finished", failed: "Failed" }[r.status];
  return h("details", details(key, { class: "run" }),
    h("summary", {}, icon(...mark), h("span", {}, h("strong", {}, r.scheduled_local), h("small", {}, `${word}, ${TRIGGERS[r.trigger]}`))),
    r.error ? h("p", { class: "note" }, icon("alert", "red"), r.error) : null,
    h("ul", { class: "steps" }, r.tasks.map((t) => h("li", { title: t.error || null },
      icon(...(t.status === "done" ? ["check", "green"] : t.status === "failed" ? ["alert", "red"] : t.status === "running" ? ["writing", ""] : ["ring", "quiet"])),
      STEPS[t.kind], t.retries ? h("small", { class: "muted" }, ` (tried ${t.retries + 1} times)`) : null))),
    r.report ? [h("div", { class: "report-text" }, markdown(r.report)),
      h("a", { class: "button quiet small", href: `/digests/runs/${r.id}/report.md`, download: `research_summary_${r.id}.md` }, "Download this report")] : null);
}
