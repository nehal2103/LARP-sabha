// What the page knows: the latest answers from the server, plus what the person is doing right now.

export const data = { state: null, report: null, digests: null };

export const ui = {
  quiz: null, // { key, step, answers } for the quiz in progress
  result: null, // { id, name, check, response } for the quiz just graded
  retake: null, // id of a passed topic whose quiz was reopened
  approvals: {}, // half-filled approval cards, by id
  research: null, // half-filled schedule form
  open: new Set(), // expanded <details>, by key
};

// app.js fills these in, so views can use them without importing it.
export const app = { draw() {}, refresh() {}, act() {}, toast() {}, sheet() {}, closeSheet() {} };

export const topics = () => data.state.concepts;
export const today = () => data.state.objective.current_day;

/** Days in words. The plan counts study days, not calendar dates. */
export function dayName(day) {
  const ahead = day - today();
  if (ahead === 0) return "today";
  if (ahead === 1) return "tomorrow";
  if (ahead === -1) return "yesterday";
  return ahead > 0 ? `in ${ahead} days` : `${-ahead} days ago`;
}

export const capital = (text) => text[0].toUpperCase() + text.slice(1);

/** One status per topic, most pressing first. */
export function status(c) {
  const failed = data.state.tasks.some((t) => t.concept === c.name && t.status === "failed");
  if (c.skipped) return { icon: "skip", tone: "quiet", text: "Skipped", kind: "skipped" };
  if (failed) return { icon: "alert", tone: "red", text: "Could not be prepared", kind: "failed" };
  if (c.check_due) return { icon: "clock", tone: "yellow", text: "Memory check due", kind: "check" };
  if (c.mastered) return { icon: "check", tone: "green", text: "Mastered", kind: "mastered" };
  if (!c.lesson || !c.quiz) return { icon: "writing", tone: "quiet", text: "Being written", kind: "writing" };
  if (c.studied) return { icon: "ring", tone: "", text: "Studied, quiz to go", kind: "ready" };
  if (c.due_day !== null && c.due_day < today()) return { icon: "alert", tone: "red", text: "Overdue", kind: "overdue" };
  return { icon: "ring", tone: "", text: c.due_day === null ? "Ready" : `Due ${dayName(c.due_day)}`, kind: "ready" };
}

export function details(key, props = {}) {
  return {
    ...props,
    open: ui.open.has(key),
    ontoggle: (e) => (e.target.open ? ui.open.add(key) : ui.open.delete(key)),
  };
}
