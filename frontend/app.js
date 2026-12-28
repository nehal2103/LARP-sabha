// The shell: navigation, theme, live updates, the new-plan sheet, and drawing the current view.
import { api, arrive, calm, h, icon, plural } from "./lib.js";
import { app, data, status, topics, ui } from "./store.js";
import { todayView } from "./today.js";
import { learnView, pickTopic } from "./learn.js";
import { reportView } from "./report.js";
import { researchView } from "./research.js";

const main = document.querySelector("#main");
const nav = document.querySelector("#nav");
const sheet = document.querySelector("#sheet");
const VIEWS = { today: ["Today", todayView], learn: ["Learn", learnView], report: ["Report", reportView], research: ["Research", researchView] };

const route = () => {
  const [, view, id] = location.hash.split("/");
  return { view: VIEWS[view] ? view : "today", id };
};

// --- drawing ---------------------------------------------------------------------------------

const grown = {}; // where each progress bar last stood, so it moves on from there

app.draw = () => {
  if (!data.state) return;
  const { view } = route();
  let { id } = route();
  if (view === "learn" && data.state.objective && topics().length) {
    // Keep the chosen topic in the address, so finishing its quiz does not move on to another one.
    const chosen = String(pickTopic(id).id);
    if (chosen !== id) history.replaceState(null, "", `#/learn/${(id = chosen)}`);
  }
  const active = document.activeElement;
  const focus = main.contains(active) ? active.dataset.k : null;
  const caret = focus && ["text", "url"].includes(active.type) ? [active.selectionStart, active.selectionEnd] : null;
  const scrolls = Object.fromEntries([...main.querySelectorAll("[data-scroll]")].map((el) => [el.dataset.scroll, el.scrollLeft]));

  const hasPlan = Boolean(data.state.objective);
  const body = !hasPlan && view !== "research" ? welcome() : VIEWS[view][1](id);
  main.replaceChildren(...[sampleNote(view), body].flat(4).filter(Boolean));
  main.dataset.view = hasPlan || view === "research" ? view : "welcome";
  document.title = hasPlan || view === "research" ? `${VIEWS[view][0]} | Paper Prep Tutor` : "Paper Prep Tutor";
  document.querySelector("#new-plan").hidden = !hasPlan;
  drawNav(view);

  for (const el of main.querySelectorAll("[data-scroll]")) {
    if (el.dataset.scroll in scrolls) el.scrollLeft = scrolls[el.dataset.scroll];
    else el.querySelector(".now, [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
  }
  for (const bar of main.querySelectorAll("[data-grow]")) {
    const to = Number(bar.style.getPropertyValue("--to"));
    bar.style.transform = `scaleX(${grown[bar.dataset.grow] ?? 0})`;
    bar.getBoundingClientRect(); // settle the starting point before moving on
    bar.style.transform = `scaleX(${to})`;
    grown[bar.dataset.grow] = to;
  }
  if (focus) {
    const el = main.querySelector(`[data-k="${CSS.escape(focus)}"]`);
    el?.focus({ preventScroll: true });
    if (el && caret) el.setSelectionRange(...caret);
  }
};

function drawNav(view) {
  nav.hidden = false;
  if (!nav.children.length) {
    nav.append(h("i", { class: "thumb" }), ...Object.entries(VIEWS).map(([key, [label]]) => h("a", { href: `#/${key}`, data: { view: key } }, label)));
  }
  const waiting = data.state.objective
    ? data.state.approvals.filter((a) => a.status === "pending").length + topics().filter((c) => ["check", "failed"].includes(status(c).kind)).length
    : 0;
  for (const a of nav.querySelectorAll("a")) {
    const on = a.dataset.view === view;
    on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
    if (a.dataset.view === "today") {
      a.replaceChildren("Today", ...(waiting ? [h("span", { class: "badge", "aria-label": `${waiting} need you` }, waiting)] : []));
    }
  }
  placeThumb();
}

function placeThumb() {
  const on = nav.querySelector("[aria-current]");
  if (!on) return;
  const thumb = nav.querySelector(".thumb");
  thumb.style.width = `${on.offsetWidth}px`;
  thumb.style.transform = `translateX(${on.offsetLeft}px)`;
}

const sampleNote = (view) => data.state.mock_mode && view !== "research"
  ? h("p", { class: "note" }, icon("alert", "yellow"), "Sample mode. Lessons and quizzes are placeholders until an AI key is added to the .env file.") : null;

// --- live updates ----------------------------------------------------------------------------

let timer;
let last = "";

app.refresh = async (force = false) => {
  clearTimeout(timer);
  const { view } = route();
  let wait = 5000;
  try {
    const [state, report, digests] = await Promise.all([
      api("/state"),
      view === "report" ? api("/report") : null,
      view === "research" ? api("/digests") : null,
    ]);
    data.state = state;
    if (report) data.report = report;
    if (digests) data.digests = digests;
    document.body.classList.remove("offline");
    const busy = state.tasks.some((t) => ["pending", "running"].includes(t.status)) || digests?.digests.some((d) => d.runs.some((r) => r.status === "running"));
    if (busy) wait = 900;
    // Redraw only when something the person can see has changed.
    const now = JSON.stringify([view, { ...state, logs: view === "report" ? state.logs : 0 }, { ...report, generated_at: 0 }, digests]);
    if (force || now !== last) app.draw();
    last = now;
  } catch (error) {
    if (!error.offline) app.toast(error.message, "red");
    else if (data.state) document.body.classList.add("offline");
    else main.replaceChildren(h("section", { class: "hero" }, h("h1", {}, "The tutor is not running"), h("p", { class: "lead" }, "Start it in your terminal. This page will connect by itself.")));
    wait = 2000;
  }
  clearTimeout(timer);
  timer = setTimeout(app.refresh, document.hidden ? 15000 : wait);
};

/** Run something the person asked for, once at a time, then show the outcome. */
let working = false;
app.act = async (work, done) => {
  if (working) return false;
  working = true;
  try {
    await work();
    await app.refresh();
    if (done) app.toast(done);
    return true;
  } catch (error) {
    app.toast(error.message, "red");
    return false;
  } finally {
    working = false;
  }
};

let toastTimer;
app.toast = (message, tone = "green") => {
  const el = document.querySelector("#toast");
  el.replaceChildren(icon(tone === "red" ? "alert" : "check", tone), h("span", {}, message));
  // Shown again each time, so it sits above a sheet opened since the last message.
  if (el.matches(":popover-open")) el.hidePopover();
  el.showPopover();
  requestAnimationFrame(() => el.classList.add("show"));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), tone === "red" ? 7000 : 4200);
};

// --- sheet -----------------------------------------------------------------------------------

app.sheet = (title, content) => {
  sheet.setAttribute("aria-label", title);
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("h2", {}, title), h("button", { class: "close", "aria-label": "Close", onclick: app.closeSheet }, icon("close"))), content);
  if (!sheet.open) sheet.showModal();
};
app.closeSheet = () => sheet.close();
// Pressing the dimmed area closes the sheet, but not a text selection that ends there.
let pressedOutside = false;
sheet.addEventListener("pointerdown", (e) => (pressedOutside = e.target === sheet));
sheet.addEventListener("click", (e) => { if (e.target === sheet && pressedOutside) sheet.close(); });

// --- new plan --------------------------------------------------------------------------------

const draft = { title: "", text: "", file: null, days: 7, hours: 2, paste: false, reading: 0 };

function planForm() {
  const root = h("form", { class: "plan-form" });
  const draw = () => {
    const picker = h("input", { type: "file", id: "pdf", accept: "application/pdf,.pdf", class: "visually-hidden", onchange: (e) => take(e.target.files[0]) });
    const drop = h("label", {
      class: `drop ${draft.file ? "has-file" : ""}`, for: "pdf",
      ondragover: (e) => { e.preventDefault(); drop.classList.add("over"); },
      ondragleave: () => drop.classList.remove("over"),
      ondrop: (e) => { e.preventDefault(); drop.classList.remove("over"); take(e.dataTransfer.files[0]); },
    }, icon("file"), draft.reading ? h("strong", {}, "Reading the PDF")
      : draft.file ? [h("strong", {}, draft.file.name), h("span", { class: "muted" }, `${plural(draft.file.pages, "page")} read${draft.file.shortened ? ". Only the first part is used, as it is very long" : ""}. Choose another`)]
      : [h("strong", {}, "Drop a PDF here"), h("span", { class: "muted" }, "or choose a file")]);
    const input = (name, props) => h("input", { ...props, id: `p-${name}`, value: draft[name], oninput: (e) => (draft[name] = e.target.value) });

    root.replaceChildren(...[
      draft.paste ? null : h("div", {}, picker, drop),
      draft.paste ? h("label", { class: "field", for: "p-text" }, h("span", {}, "Paper text"),
        h("textarea", { id: "p-text", rows: 7, maxlength: 200000, value: draft.text, placeholder: "Paste the abstract or the full text", oninput: (e) => { draft.text = e.target.value; } })) : null,
      h("button", { type: "button", class: "text-button", onclick: () => { draft.paste = !draft.paste; draw(); } }, draft.paste ? "Use a PDF instead" : "Paste text instead"),
      h("label", { class: "field", for: "p-title" }, h("span", {}, "Title"), input("title", { type: "text", maxlength: 200, placeholder: "Attention Is All You Need" })),
      h("div", { class: "fields" },
        h("label", { class: "field", for: "p-days" }, h("span", {}, "Days until you present"), input("days", { type: "number", min: 1, max: 90, required: true })),
        h("label", { class: "field", for: "p-hours" }, h("span", {}, "Study hours per day"), input("hours", { type: "number", min: 0.5, max: 16, step: 0.5, required: true }))),
      data.state?.objective ? h("p", { class: "muted" }, "This takes the place of the plan you have open now.") : null,
      h("button", { class: "button wide", type: "submit", disabled: Boolean(draft.reading) }, "Build my plan"),
    ].filter(Boolean));
  };
  async function take(file) {
    if (!file) return;
    const turn = ++draft.reading;
    draw();
    try {
      const read = await api("/papers/text", file, true);
      if (turn !== draft.reading) return; // a newer file was chosen meanwhile
      draft.text = read.text;
      draft.file = { name: file.name, pages: read.pages, shortened: read.shortened };
      draft.title ||= file.name.replace(/\.pdf$/i, "").replaceAll("_", " ");
    } catch (error) {
      if (turn !== draft.reading) return;
      draft.file = null;
      draft.text = "";
      app.toast(error.message, "red");
    }
    draft.reading = 0;
    draw();
  }
  root.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!draft.text.trim() && !data.state?.mock_mode) return app.toast("Add a PDF or paste the paper's text first.", "red");
    const started = await app.act(() => api("/objectives", {
      title: draft.title, paper_text: draft.text, deadline_day: Number(draft.days), hours_per_day: Number(draft.hours),
    }));
    if (!started) return;
    Object.assign(draft, { title: "", text: "", file: null, paste: false });
    Object.assign(ui, { quiz: null, result: null, retake: null, approvals: {} });
    delete grown.progress;
    if (sheet.open) sheet.close();
    location.hash = "#/today";
  });
  draw();
  return root;
}

let welcomeForm;
const welcome = () => h("section", { class: "welcome" },
  h("div", {},
    h("h1", {}, "Understand the paper before you present it"),
    h("p", { class: "lead" }, "The agent works out what you need to learn first, writes the lessons, and comes back later to check you still remember them.")),
  h("div", { class: "surface" }, (welcomeForm ??= planForm())));

document.querySelector("#new-plan").addEventListener("click", () => app.sheet("New plan", planForm()));

// --- theme -----------------------------------------------------------------------------------

function themeSwitch() {
  const modes = [["auto", "Match my device"], ["light", "Light"], ["dark", "Dark"]];
  const box = h("div", { class: "theme", role: "radiogroup", "aria-label": "Appearance" }, h("i", { class: "thumb" }),
    modes.map(([mode, label]) => h("label", { title: label },
      h("input", { type: "radio", name: "theme", value: mode, class: "visually-hidden", "aria-label": label, checked: document.documentElement.dataset.theme === mode, onchange: () => set(mode) }), icon(mode))));
  const show = (mode) => box.style.setProperty("--at", modes.findIndex(([m]) => m === mode));
  const set = (mode) => {
    show(mode);
    localStorage.setItem("theme", mode);
    const change = () => (document.documentElement.dataset.theme = mode);
    document.startViewTransition && !calm() ? document.startViewTransition(change) : change();
  };
  show(document.documentElement.dataset.theme);
  document.querySelector("#theme").append(box);
}

// --- start -----------------------------------------------------------------------------------

let shown = "";
async function navigate() {
  const { view, id } = route();
  const place = `${view}/${view === "learn" && data.state?.objective && topics().length ? pickTopic(id).id : ""}`;
  if (ui.result && !place.endsWith(`/${ui.result.id}`)) ui.result = null;
  app.draw(); // show what is already known at once, then fetch
  if (place !== shown) {
    const sameView = shown.startsWith(`${view}/`);
    scrollTo({ top: 0, behavior: "instant" });
    arrive(sameView ? main.querySelector(".lesson") : main, { y: 14 });
    shown = place;
  }
  await app.refresh();
}

addEventListener("hashchange", navigate);
addEventListener("visibilitychange", () => { if (!document.hidden) app.refresh(); });
let resizing;
addEventListener("resize", () => { placeThumb(); clearTimeout(resizing); resizing = setTimeout(() => route().view === "today" && app.draw(), 160); });
themeSwitch();
document.fonts.ready.then(placeThumb);
navigate();
