// Today: how long is left, the days ahead, what needs a decision, today's topics, and the map.
import { api, h, hours, icon, plural } from "./lib.js";
import { app, capital, data, dayName, details, status, today, topics, ui } from "./store.js";

const STEPS = {
  extract: () => "Reading the paper to find what it builds on",
  gather_sources: (c) => `Finding open references for ${c}`,
  prepare_lesson: (c) => `Writing the lesson on ${c}`,
  verify_quiz: (c) => `Checking the quiz on ${c}`,
  prepare_check: (c) => `Preparing a memory check on ${c}`,
};

export function todayView() {
  const { objective: o, concepts } = data.state;
  const left = o.deadline_day - o.current_day;
  const active = concepts.filter((c) => !c.skipped);
  const mastered = active.filter((c) => c.mastered).length;
  const toStudy = data.state.sessions.reduce((sum, s) => sum + s.hours, 0) + o.shortfall_hours;

  const summary = concepts.length
    ? `${mastered} of ${active.length} topics mastered. ${toStudy > 0 ? `${hours(toStudy)} of study to go.` : "All planned study is done."}`
    : "The agent is reading your paper. You can leave this page open or come back later.";

  return [
    h("section", { class: "hero" },
      h("p", { class: "paper" }, o.title),
      h("h1", {}, left > 1 ? `${left} days left` : left === 1 ? "One day left" : "Deadline day"),
      h("p", { class: "lead" }, summary)),
    progress(),
    concepts.length ? days() : null,
    needsYou(),
    concepts.length ? focus() : null,
    concepts.length > 1 ? map() : null,
  ];
}

function progress() {
  const steps = data.state.tasks.filter((t) => t.status !== "skipped");
  const waiting = steps.filter((t) => ["pending", "running"].includes(t.status));
  if (!waiting.length) return null;
  const done = steps.length - waiting.length;
  const now = waiting.find((t) => t.status === "running") || waiting[0];
  return h("section", { class: "progress", "aria-label": "Background work" },
    h("p", {}, h("strong", {}, (STEPS[now.kind] || (() => "Working"))(now.concept)),
      h("span", { class: "muted" }, `${done} of ${steps.length} steps`)),
    h("div", { class: "track", role: "progressbar", "aria-valuenow": done, "aria-valuemin": 0, "aria-valuemax": steps.length, "aria-label": "Preparation" },
      h("i", { data: { grow: "progress" }, style: { "--to": done / steps.length } })));
}

function days() {
  const { objective: o, sessions } = data.state;
  const columns = [];
  for (let day = 0; day <= o.deadline_day; day++) {
    const past = day < today();
    const isToday = day === today();
    const last = day === o.deadline_day;
    const blocks = sessions.filter((s) => s.day === day);
    const checks = topics().filter((c) => c.check_day !== null && Math.max(c.check_day, today()) === day);
    const name = last ? "Deadline" : isToday ? "Today" : capital(dayName(day));
    columns.push(h("li", { class: `day ${past ? "past" : ""} ${isToday ? "now" : ""} ${last ? "last" : ""}`, "aria-current": isToday ? "date" : null },
      h("p", { class: "day-name" }, last ? icon("flag") : null, name),
      h("div", { class: "day-body" },
        blocks.map((s) => {
          const topic = topics().find((c) => c.name === s.name);
          return h("a", {
            class: `block ${s.hours / o.hours_per_day < 0.45 ? "slim" : ""}`, href: `#/learn/${topic.id}`, title: `${s.name}, ${hours(s.hours)}`,
            data: { topic: topic.id, k: `block-${day}-${topic.id}` }, style: { "--share": Math.min(1, s.hours / o.hours_per_day) },
            onmouseenter: () => pair(topic.id), onmouseleave: () => pair(null),
          }, h("span", {}, s.name), h("small", {}, hours(s.hours)));
        }),
        !blocks.length && !last ? h("p", { class: "empty-day" }, past ? "Done" : "Free") : null,
        last && !blocks.length ? h("p", { class: "empty-day" }, "Be ready") : null),
      checks.map((c) => h("a", { class: "check-mark", href: `#/learn/${c.id}`, title: `Memory check: ${c.name}` },
        icon("clock", "yellow"), h("span", {}, c.name)))));
  }
  return h("section", { class: "days-wrap", "aria-labelledby": "days-title" },
    h("div", { class: "section-head" },
      h("h2", { id: "days-title" }, "The days ahead"),
      h("button", { class: "button quiet small", data: { k: "deadline" }, onclick: changeDeadline }, "Change deadline")),
    h("ol", { class: "days", data: { scroll: "days" } }, columns));
}

/** Point out every other sitting of the same topic. */
function pair(id) {
  document.querySelectorAll(".days .block").forEach((b) => b.classList.toggle("fade", id !== null && b.dataset.topic !== String(id)));
}

function changeDeadline() {
  const o = data.state.objective;
  const input = h("input", { id: "deadline-days", type: "number", min: 1, max: 90 - o.current_day, value: Math.max(1, o.deadline_day - o.current_day), required: true });
  app.sheet("Change deadline",
    h("form", {
      onsubmit: async (e) => {
        e.preventDefault();
        await app.act(() => api(`/objectives/${o.id}/deadline`, { deadline_day: o.current_day + Number(input.value) }), "Deadline changed. The plan has been worked out again.");
        app.closeSheet();
      },
    },
      h("label", { class: "field", for: "deadline-days" }, h("span", {}, "Days from today"), input),
      h("div", { class: "actions" }, h("button", { class: "button", type: "submit" }, "Update plan"))));
}

function needsYou() {
  const s = data.state;
  const rows = [];
  const oid = s.objective.id;

  for (const t of s.tasks.filter((t) => t.status === "failed")) {
    rows.push(row("alert", "red", `Could not finish ${t.concept || "reading the paper"}`, t.error,
      h("button", { class: "button small", data: { k: `retry-${t.id}` }, onclick: () => app.act(() => api(`/tasks/${t.id}/retry`, {})) }, "Try again")));
  }
  for (const c of topics().filter((c) => c.check_due)) {
    rows.push(row("clock", "yellow", `Memory check: ${c.name}`, `You passed this ${dayName(c.passed_day)}. Three new questions to see if it stuck.`,
      h("a", { class: "button small", href: `#/learn/${c.id}` }, "Start check")));
  }
  for (const a of s.approvals.filter((a) => a.status === "pending")) rows.push(approval(a));
  if (s.objective.shortfall_hours > 0 && !s.approvals.some((a) => a.status === "pending" && a.kind === "skip_concept")) {
    rows.push(row("alert", "yellow", `${hours(s.objective.shortfall_hours)} of study does not fit before the deadline`,
      "Every remaining topic matters to the paper, so nothing is suggested for skipping. A later deadline would fix this."));
  }
  if (s.calendar) {
    rows.push(row("check", "green", "Calendar file saved", `${plural(s.calendar.sessions, "study session")}, ready to import into Google Calendar, Outlook or Apple Calendar.`,
      h("a", { class: "button quiet small", href: `/objectives/${oid}/calendar.ics`, download: s.calendar.name }, "Download")));
  }
  if (!rows.length) return null;
  const waiting = rows.length - (s.calendar ? 1 : 0);
  return h("section", { "aria-labelledby": "needs-title" },
    h("div", { class: "section-head" }, h("h2", { id: "needs-title" }, waiting ? "Needs you" : "Saved")),
    h("ul", { class: "surface rows" }, rows));
}

const row = (glyph, tone, title, text, action, extra) =>
  h("li", { class: "row" }, icon(glyph, tone),
    h("div", { class: "row-text" }, h("h3", {}, title), text ? h("p", { class: "muted" }, text) : null, extra),
    action ? h("div", { class: "row-action" }, action) : null);

const pad = (n) => String(n).padStart(2, "0");
const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const isoTime = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** The next time the usual start hour comes round, never in the past. */
function firstStart(suggested) {
  const start = suggested ? new Date(suggested) : new Date(new Date().setHours(18, 0, 0, 0));
  const now = new Date();
  if (start <= now) start.setFullYear(now.getFullYear(), now.getMonth(), now.getDate());
  if (start <= now) start.setDate(start.getDate() + 1);
  return start;
}

function approval(a) {
  const decide = (approved, extra, done) => () => app.act(() => api(`/approvals/${a.id}/decide`, { approved, ...extra?.() }), done);
  const button = (key, label, onclick, quiet) => h("button", { class: `button small ${quiet ? "quiet" : ""}`, data: { k: `${key}-${a.id}` }, onclick }, label);

  if (a.kind === "change_calendar") {
    const d = a.details;
    const start = firstStart(d.suggested_start);
    const form = (ui.approvals[a.id] ??= { date: isoDate(start), time: isoTime(start) });
    const field = (name, label, type) => h("label", { class: "field compact" }, h("span", {}, label),
      h("input", { type, value: form[name], min: type === "date" ? isoDate(new Date()) : null, required: true, data: { k: `${name}-${a.id}` },
        onchange: (e) => { form[name] = e.target.value; app.draw(); } }));
    const first = new Date(`${form.date}T00:00`);
    const sessions = h("details", details(`sessions-${a.id}`, { class: "disclosure" }), h("summary", {}, "See every session"),
      h("ul", { class: "plain-list" }, d.sessions.map((s) => {
        const on = new Date(first);
        on.setDate(on.getDate() + s.day - d.first_day);
        const label = isNaN(on) ? "" : on.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
        return h("li", {}, h("span", { class: "muted" }, label), h("span", {}, s.name), h("span", { class: "number" }, hours(s.hours)));
      })));
    return row("calendar", "", a.summary, d.suggested_start ? "If you already imported the earlier file, delete those sessions from your calendar first." : "Nothing is written until you approve.",
      null, h("div", {},
        h("div", { class: "fields" }, field("date", `First session (${dayName(d.first_day)})`, "date"), field("time", "Start time", "time")),
        sessions,
        h("div", { class: "actions" },
          button("yes", "Approve and save", decide(true, () => ({ start_at: `${form.date}T${form.time}` }), "Calendar file saved.")),
          button("no", "Not now", decide(false), true))));
  }

  if (a.kind === "missing_source") {
    const form = (ui.approvals[a.id] ??= { url: "" });
    return row("link", "yellow", `No open reference found for ${a.concept}`, "Add a link you trust, or carry on using the paper's own text.", null,
      h("form", { class: "inline-form", onsubmit: (e) => { e.preventDefault(); decide(true, () => ({ note: form.url }), "Link added.")(); } },
        h("input", { type: "url", placeholder: "https://", required: true, pattern: "https?://.+", "aria-label": `Link for ${a.concept}`, value: form.url, data: { k: `url-${a.id}` }, oninput: (e) => (form.url = e.target.value) }),
        h("button", { class: "button small", type: "submit" }, "Add link"),
        h("button", { class: "button quiet small", type: "button", onclick: decide(true) }, "Use the paper only")));
  }

  return row("alert", "yellow", a.summary, null, null,
    h("div", { class: "actions" }, button("yes", a.kind === "skip_concept" ? "Skip it" : "Approve", decide(true)), button("no", "Keep it", decide(false), true)));
}

function focus() {
  const { today: items, objective: o } = data.state;
  const finished = o.current_day >= o.deadline_day;
  const complete = () => app.act(async () => {
    const res = await api(`/objectives/${o.id}/day/complete`, {});
    app.toast(res.completed.length ? `Studied: ${res.completed.map((i) => i.name).join(", ")}.` : "Moved to the next day.");
  });
  return h("section", { "aria-labelledby": "focus-title" },
    h("div", { class: "section-head" },
      h("h2", { id: "focus-title" }, "Study today"),
      h("button", { class: "button small", disabled: finished, data: { k: "complete" }, onclick: complete }, "Mark today complete")),
    h("ul", { class: "surface rows" }, items.length
      ? items.map((item) => {
          const c = topics().find((t) => t.name === item.name);
          const s = status(c);
          return h("li", {}, h("a", { class: "row link-row", href: `#/learn/${c.id}`, data: { k: `focus-${c.id}` } },
            icon(s.icon, s.tone), h("div", { class: "row-text" }, h("h3", {}, c.name), h("p", { class: "muted" }, s.text)),
            h("span", { class: "number" }, hours(item.hours))));
        })
      : h("li", { class: "row" }, icon("check", "green"), h("div", { class: "row-text" }, h("h3", {}, "You are caught up")))));
}

/** Topics in columns: everything a topic needs sits to its left. */
function map() {
  const list = topics();
  const byName = new Map(list.map((c) => [c.name, c]));
  const depth = new Map();
  const depthOf = (c) => {
    if (!depth.has(c.name)) {
      depth.set(c.name, 0);
      depth.set(c.name, Math.max(-1, ...c.prereqs.filter((p) => byName.has(p)).map((p) => depthOf(byName.get(p)))) + 1);
    }
    return depth.get(c.name);
  };
  const columns = [];
  for (const c of list) (columns[depthOf(c)] ??= []).push({ name: c.name, tall: true });

  // A line that skips columns gets a small gap to pass through in each, so it never runs behind a topic.
  const routes = [];
  for (const c of list) for (const p of c.prereqs.filter((name) => byName.has(name))) {
    const stops = [p];
    for (let x = depth.get(p) + 1; x < depth.get(c.name); x++) {
      columns[x].push({ name: `${p}>${c.name}@${x}` });
      stops.push(columns[x].at(-1).name);
    }
    routes.push({ from: p, to: c.name, stops: [...stops, c.name] });
  }

  // Order each column by where its neighbours sit, sweeping both ways, so lines cross less.
  const place = new Map();
  const settle = (column) => column.forEach((item, i) => place.set(item.name, (i + 1) / (column.length + 1)));
  const links = { before: new Map(), after: new Map() };
  for (const { stops } of routes) stops.slice(1).forEach((to, i) => {
    links.before.set(to, [...(links.before.get(to) || []), stops[i]]);
    links.after.set(stops[i], [...(links.after.get(stops[i]) || []), to]);
  });
  const sweep = (order, side) => order.forEach((column) => {
    const pull = (item) => {
      const near = links[side].get(item.name);
      return near ? near.reduce((sum, n) => sum + place.get(n), 0) / near.length : place.get(item.name);
    };
    column.sort((x, y) => pull(x) - pull(y));
    settle(column);
  });
  columns.forEach(settle);
  sweep(columns, "before");
  sweep([...columns].reverse(), "after");
  sweep(columns, "before");

  const W = 172, H = 68, GAP = 22, PAD = 28, LANE = 10;
  const room = Math.min(document.documentElement.clientWidth, 1120) - 48 - PAD * 2;
  const space = columns.length > 1 ? Math.max(44, Math.min(150, (room - columns.length * W) / (columns.length - 1))) : 0;
  const width = columns.length * W + (columns.length - 1) * space;
  const size = (item) => (item.tall ? H : LANE);
  const total = (column) => column.reduce((sum, item) => sum + size(item) + GAP, -GAP);
  const height = Math.max(...columns.map(total));
  const spot = new Map();
  columns.forEach((column, x) => {
    let y = (height - total(column)) / 2;
    for (const item of column) {
      spot.set(item.name, { x: x * (W + space), y, mid: y + size(item) / 2 });
      y += size(item) + GAP;
    }
  });

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("aria-hidden", "true");
  const lines = routes.map(({ from, to, stops }) => {
    let d = `M${spot.get(from).x + W} ${spot.get(from).mid}`;
    stops.slice(1).forEach((stop, i) => {
      const a = spot.get(stops[i]), b = spot.get(stop);
      d += `C${a.x + W + space / 2} ${a.mid} ${b.x - space / 2} ${b.mid} ${b.x} ${b.mid}`;
      if (stop !== to) d += `H${b.x + W}`;
    });
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", d);
    svg.append(path);
    return { path, from, to };
  });

  const nodes = new Map();
  // Everything that must be learned before a topic, however far back.
  const chain = (name, seen = new Set()) => {
    if (seen.has(name) || !byName.has(name)) return seen;
    seen.add(name);
    byName.get(name).prereqs.forEach((p) => chain(p, seen));
    return seen;
  };
  const trace = (name) => {
    const on = name && chain(name);
    nodes.forEach((node, key) => node.classList.toggle("fade", Boolean(on) && !on.has(key)));
    lines.forEach((l) => {
      l.path.classList.toggle("lit", Boolean(on) && on.has(l.to) && on.has(l.from));
      l.path.classList.toggle("fade", Boolean(on) && !(on.has(l.to) && on.has(l.from)));
    });
  };
  for (const c of list) {
    const s = status(c);
    const at = spot.get(c.name);
    const show = () => trace(c.name), hide = () => trace(null);
    nodes.set(c.name, h("a", {
      class: `node ${s.kind}`, href: `#/learn/${c.id}`, title: c.name, data: { k: `node-${c.id}` },
      style: { left: `${at.x}px`, top: `${at.y}px`, width: `${W}px`, height: `${H}px` },
      onmouseenter: show, onmouseleave: hide, onfocus: show, onblur: hide,
    }, h("strong", {}, c.name), h("small", {}, icon(s.icon, s.tone), s.text)));
  }
  return h("section", { "aria-labelledby": "map-title" },
    h("div", { class: "section-head" }, h("h2", { id: "map-title" }, "What builds on what"),
      h("p", { class: "muted hint" }, "Point at a topic to see what to learn first.")),
    h("div", { class: "surface map", data: { scroll: "map" } },
      h("div", { class: "map-inner", style: { width: `${width}px`, height: `${height}px` } }, svg, [...nodes.values()])));
}
