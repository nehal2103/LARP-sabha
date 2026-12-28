// Report: am I ready, what is left, and did the agent do its job.
import { h, hours, icon, percent } from "./lib.js";
import { capital, data, dayName, details, status, topics } from "./store.js";

export function reportView() {
  const r = data.report;
  if (!r?.metrics) return [h("section", { class: "hero" }, h("h1", {}, "Your report"), h("p", { class: "lead" }, "Loading the latest numbers."))];
  const m = r.metrics;
  const oid = r.objective.id;
  const checks = m.memory_checks_taken ? `${m.memory_checks_passed} of ${m.memory_checks_taken}` : "None yet";

  const save = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(r, null, 2)], { type: "application/json" }));
    h("a", { href: url, download: `study_report_${oid}.json` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return [
    h("section", { class: "hero" },
      h("p", { class: "paper" }, r.objective.title),
      h("h1", {}, r.verdict.replace(" — ", ": ")),
      h("div", { class: "track tall", role: "progressbar", "aria-label": "Readiness", "aria-valuenow": Math.round(r.readiness_score * 100), "aria-valuemin": 0, "aria-valuemax": 100 },
        h("i", { data: { grow: "readiness" }, style: { "--to": r.readiness_score } })),
      h("p", { class: "lead" }, `${percent(r.readiness_score)} ready, based on your quiz scores and how much each topic matters to the paper.`)),

    h("section", { "aria-label": "Your progress" }, h("dl", { class: "figures" },
      figure("Topics mastered", `${r.mastered_count} of ${r.active_count}`),
      figure("Studied on time", m.study_deadline_measured ? `${m.study_on_time} of ${m.study_deadline_measured}` : "Nothing due yet"),
      figure("Memory checks passed", checks, m.memory_checks_due ? `${m.memory_checks_due} due now` : null),
      figure("Overdue topics", r.overdue_concepts.length, null, r.overdue_concepts.length ? "red" : null))),

    h("section", { "aria-labelledby": "topics-title" },
      h("div", { class: "section-head" }, h("h2", { id: "topics-title" }, "Every topic")),
      h("div", { class: "surface table-wrap", data: { scroll: "table" }, tabindex: "0", role: "region", "aria-labelledby": "topics-title" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Topic", "Status", "Quiz score", "Studied", "Next memory check", "Quiz checked"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, topics().map((c) => {
          const s = status(c);
          return h("tr", {},
            h("th", { scope: "row" }, h("a", { href: `#/learn/${c.id}` }, c.name)),
            h("td", {}, h("span", { class: "status" }, icon(s.icon, s.tone), s.text)),
            h("td", { class: "number" }, c.attempts ? percent(c.mastery) : "Not taken"),
            h("td", { class: "number" }, `${hours(Math.min(c.studied_hours, c.hours))} of ${hours(c.hours)}`),
            h("td", {}, c.check_day === null ? "None planned" : capital(dayName(c.check_day))),
            h("td", {}, c.quiz_verified && !c.quiz_flags.length ? "Yes" : c.quiz ? "Needs a look" : "Not yet"));
        }))))),

    h("section", { "aria-labelledby": "agent-title" },
      h("div", { class: "section-head" }, h("h2", { id: "agent-title" }, "How the agent did")),
      h("dl", { class: "figures three" },
        figure("Tasks finished without help", `${m.tasks_auto_done} of ${m.tasks_total}`),
        figure("Recovered from problems", m.recovery_text, "Counted only once the task finishes properly by itself."),
        figure("Your decisions and changes", m.human_interventions_count))),

    h("section", { class: "report-foot" },
      h("div", { class: "actions" },
        h("a", { class: "button", href: `/report.md?objective_id=${oid}`, download: `study_report_${oid}.md` }, "Download report"),
        h("button", { class: "button quiet", onclick: save }, "Download the data (JSON)")),
      h("details", details("log", { class: "disclosure" }), h("summary", {}, "Activity log"),
        h("ol", { class: "log" }, data.state.logs.map((l) => h("li", {},
          h("time", {}, l.at), l.level === "error" ? icon("alert", "red") : l.level === "warning" ? icon("alert", "yellow") : h("span", { class: "icon" }),
          h("span", {}, l.message)))))),
  ];
}

export const figure = (label, value, note, tone) =>
  h("div", {}, h("dt", {}, label), h("dd", { class: "figure" }, tone ? icon("alert", tone) : null, value), note ? h("dd", { class: "muted" }, note) : null);
