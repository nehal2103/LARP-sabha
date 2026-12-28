// Learn: pick a topic, read its lesson, take its quiz or memory check one question at a time.
import { api, arrive, h, hours, icon, markdown, outLink } from "./lib.js";
import { app, data, dayName, status, topics, ui } from "./store.js";

export function pickTopic(id) {
  const list = topics();
  return list.find((c) => String(c.id) === id)
    || list.find((c) => c.check_due)
    || list.find((c) => !c.skipped && !c.mastered && c.lesson && c.quiz)
    || list.find((c) => !c.skipped) || list[0];
}

export function learnView(id) {
  if (!topics().length) {
    return [h("section", { class: "hero" }, h("h1", {}, "Lessons are on their way"), h("p", { class: "lead" }, "The agent is still working out what your paper builds on. This page fills in by itself."))];
  }
  const c = pickTopic(id);
  return [h("div", { class: "learn" },
    h("nav", { class: "topics", "aria-label": "Topics", data: { scroll: "topics" } }, topics().map((t) => {
      const s = status(t);
      return h("a", { href: `#/learn/${t.id}`, "aria-current": t === c ? "page" : null, data: { k: `topic-${t.id}` } },
        icon(s.icon, s.tone), h("span", {}, h("strong", {}, t.name), h("small", {}, s.text)));
    })),
    h("article", { class: "lesson", data: { topic: c.id } }, article(c)))];
}

function article(c) {
  const s = status(c);
  const links = c.prereqs.map((name) => topics().find((t) => t.name === name)).filter(Boolean);
  const refs = data.state.sources.filter((r) => r.concept === c.name);
  const head = [
    h("h1", {}, c.name),
    h("p", { class: "facts" },
      h("span", { class: "status" }, icon(s.icon, s.tone), s.text),
      h("span", {}, `${hours(c.hours)} of study`),
      h("span", {}, `Importance ${c.importance} of 5`)),
    links.length ? h("p", { class: "muted" }, "Builds on ", links.map((t, i) => [i ? ", " : "", h("a", { href: `#/learn/${t.id}` }, t.name)]), ".") : null,
  ];
  if (c.skipped) return [head, h("p", { class: "lead" }, "You chose to leave this topic out of the plan.")];
  if (!c.lesson || !c.quiz) {
    return [head, h("p", { class: "lead" }, s.kind === "failed" ? "This lesson could not be prepared. You can try again from Today." : "The agent is writing this lesson. It will appear here by itself.")];
  }
  const quiz = quizPanel(c);
  const lesson = [
    markdown(c.lesson, { skipTitle: c.name }),
    refs.length
      ? h("section", { class: "refs" }, h("h2", {}, "Open references"), h("ul", {}, refs.map((r) => h("li", {}, icon("link", "quiet"), outLink(r.url, r.title)))))
      : h("p", { class: "muted refs" }, "No open reference was found, so this lesson relies on the paper itself."),
  ];
  // A due memory check comes first: seeing the lesson beforehand would spoil it.
  const checkFirst = c.check_due || (ui.result?.id === c.id && ui.result.check);
  return [head, checkFirst ? [quiz, h("details", { class: "disclosure" }, h("summary", {}, "Read the lesson again"), lesson)] : [lesson, quiz]];
}

function panel(title, note, ...children) {
  return h("section", { class: "surface quiz", "aria-labelledby": "quiz-title" }, h("div", { class: "quiz-head" }, h("h2", { id: "quiz-title", tabindex: "-1" }, title), note), children);
}

const verified = (yes) => h("p", { class: "status" }, yes
  ? [icon("check", "green"), "Checked against the paper and its references"]
  : [icon("alert", "yellow"), "Not confirmed by the paper. Check the answers yourself"]);

function quizPanel(c) {
  if (ui.result?.id === c.id) return resultPanel(c);
  if (c.check_due) {
    if (!c.check_quiz) return panel("Memory check", null, h("p", { class: "muted" }, "New questions are being written. They will appear here by themselves."));
    return questions(c, c.check_quiz.questions, true, `check-${c.id}-${c.passes}-${c.passed_day}`, c.check_quiz.verified);
  }
  if (c.mastered && ui.retake !== c.id) {
    return panel("You passed this quiz", null,
      h("p", { class: "muted" }, c.check_day !== null ? `The agent will check that you still remember it ${dayName(c.check_day)}, with new questions.` : "No memory check is needed before your deadline."),
      h("div", { class: "actions" }, nextTopic(c), h("button", { class: "button quiet", data: { k: "retake" }, onclick: () => { ui.retake = c.id; ui.quiz = null; app.draw(); } }, "Take it again")));
  }
  return questions(c, c.quiz, false, `quiz-${c.id}-${c.quiz.length}-${c.quiz[0].q}`, c.quiz_verified, c.quiz_flags);
}

function questions(c, quiz, check, key, isVerified, flags = []) {
  if (ui.quiz?.key !== key) ui.quiz = { key, step: 0, answers: Array(quiz.length).fill(null) };
  const q = ui.quiz;
  const item = quiz[q.step];
  const last = q.step === quiz.length - 1;

  const move = (by) => {
    q.step += by;
    app.draw();
    const body = document.querySelector(".question");
    arrive(body, { x: 28 * by });
    body?.querySelector("input:checked, input")?.focus({ preventScroll: true });
  };
  const submit = () => app.act(async () => {
    const response = await api(`/objectives/${data.state.objective.id}/quiz`, { concept: c.name, answers: q.answers, memory_check: check });
    ui.result = { id: c.id, name: c.name, check, response };
    ui.quiz = null;
    ui.retake = null;
    await app.refresh();
    arrive(document.querySelector(".quiz .outcome"), { y: 12 });
    document.querySelector("#quiz-title")?.focus({ preventScroll: true });
  });

  const options = h("fieldset", { class: "question" }, h("legend", {}, item.q),
    item.options.map((text, i) => h("label", { class: "option" },
      h("input", { type: "radio", name: "answer", value: i, checked: q.answers[q.step] === i, data: { k: `option-${i}` },
        onchange: () => { q.answers[q.step] = i; next.disabled = false; } }),
      h("span", {}, text))));
  const next = h("button", { class: "button", type: "submit", data: { k: "next" }, disabled: q.answers[q.step] === null }, last ? "Check my answers" : "Next");

  return panel(check ? "Memory check" : "Quiz",
    h("p", { class: "muted number" }, `Question ${q.step + 1} of ${quiz.length}`),
    h("div", { class: "pips", "aria-hidden": "true" }, quiz.map((_, i) => h("i", { class: i <= q.step ? "on" : "" }))),
    check ? h("p", { class: "muted" }, `You passed this ${dayName(c.passed_day)}. Answer without looking at the lesson.`) : null,
    h("form", { onsubmit: (e) => { e.preventDefault(); if (q.answers[q.step] === null) return; last ? submit() : move(1); } },
      options,
      h("div", { class: "actions" }, next, q.step ? h("button", { class: "button quiet", type: "button", data: { k: "back" }, onclick: () => move(-1) }, "Back") : null)),
    h("div", { class: "quiz-foot" }, verified(isVerified), flags.map((f) => h("p", { class: "muted" }, f))));
}

function resultPanel(c) {
  const { response: r, check } = ui.result;
  const again = () => { ui.result = null; ui.quiz = null; app.draw(); };
  const title = r.passed ? (check ? "You still remember it" : "Passed") : check ? "This one has faded" : "Not there yet";
  const next = r.passed
    ? r.next_check_day !== null ? `Next memory check ${dayName(r.next_check_day)}.` : "No further check is needed before your deadline."
    : r.diagnosis;
  return panel(title, null,
    h("div", { class: "outcome" },
      h("p", { class: "score" }, icon(r.passed ? "check" : "alert", r.passed ? "green" : "red"), `${r.correct} of ${r.total} correct`),
      h("p", {}, next),
      r.review.length ? h("ol", { class: "answers" }, r.review.map((a) => h("li", {}, icon(a.correct ? "check" : "alert", a.correct ? "green" : "red"),
        h("div", {}, h("strong", {}, a.q), h("p", {}, a.answer), a.evidence ? h("p", { class: "muted" }, `From the material: ${a.evidence}`) : null)))) : null,
      h("div", { class: "actions" },
        r.passed ? nextTopic(c, again) : h("button", { class: "button", onclick: again }, check ? "Study it again" : "Try again"),
        r.passed ? h("button", { class: "button quiet", onclick: again }, "Close") : null)));
}

function nextTopic(c, before = () => {}) {
  const list = topics();
  const after = [...list.slice(list.indexOf(c) + 1), ...list.slice(0, list.indexOf(c))];
  const next = after.find((t) => t.check_due) || after.find((t) => !t.skipped && !t.mastered && t.lesson && t.quiz);
  return next ? h("a", { class: "button", href: `#/learn/${next.id}`, onclick: before }, `Next: ${next.name}`) : h("a", { class: "button", href: "#/report", onclick: before }, "See your report");
}

