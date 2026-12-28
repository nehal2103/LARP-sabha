"""Streamlit frontend for Paper Prep Tutor — clean public-facing study app."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any

import requests
import streamlit as st

import digest_page
import look

API_URL = os.getenv("TUTOR_API_URL", "http://127.0.0.1:8000").rstrip("/")


def api_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        r = requests.get(f"{API_URL}{path}", params=params, timeout=10)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        st.error(
            f"Unable to reach the tutor service at `{API_URL}` ({exc}). "
            "Start it with `python -m uvicorn backend.api:app --reload`."
        )
        return None


def api_post(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        r = requests.post(f"{API_URL}{path}", json=payload or {}, timeout=15)
        if r.status_code >= 400:
            detail = (
                r.json().get("detail", r.text)
                if "application/json" in r.headers.get("content-type", "")
                else r.text
            )
            st.error(f"Request failed: {detail}")
            return None
        return r.json()
    except requests.RequestException as exc:
        st.error(f"Service error: {exc}")
        return None


def extract_pdf_text(uploaded_file: Any) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        st.error("PDF reading requires `pypdf`. Install it or paste the paper text directly.")
        return ""
    reader = PdfReader(uploaded_file)
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val:.0%}"


def _calendar_request(ap: dict[str, Any]) -> None:
    """Show exactly which sessions would be saved, and let the user pick when they start."""
    details = ap["details"]
    suggested = datetime.combine(date.today(), time(18))
    if details.get("suggested_start"):
        suggested = datetime.fromisoformat(details["suggested_start"])
    if suggested <= datetime.now():
        suggested = datetime.combine(date.today(), suggested.time())
        if suggested <= datetime.now():
            suggested += timedelta(days=1)

    dc, tc = st.columns(2)
    first = dc.date_input(
        f"Date of study day {details['first_day']}",
        value=suggested.date(),
        min_value=date.today(),
        key=f"ap_date_{ap['id']}",
    )
    starts = tc.time_input("Daily start time", value=suggested.time(), key=f"ap_time_{ap['id']}")
    st.dataframe(
        [
            {
                "Date": f"{first + timedelta(days=s['day'] - details['first_day']):%a %d %b}",
                "Topic": s["name"],
                "Hours": s["hours"],
            }
            for s in details["sessions"]
        ],
        use_container_width=True,
        hide_index=True,
    )
    if details.get("suggested_start"):
        st.caption("If you already imported the earlier file, delete those sessions from your calendar first.")
    yes, no = st.columns(2)
    if yes.button("Approve and save", key=f"ap_yes_{ap['id']}", type="primary"):
        start_at = datetime.combine(first, starts).isoformat()
        if api_post(f"/approvals/{ap['id']}/decide", {"approved": True, "start_at": start_at}):
            st.rerun()
    if no.button("Not now", key=f"ap_no_{ap['id']}"):
        if api_post(f"/approvals/{ap['id']}/decide", {"approved": False}):
            st.rerun()


def _flash(kind: str, message: str, review: list[dict[str, Any]] | None = None) -> None:
    """Keep a result on screen across the rerun that refreshes the numbers around it."""
    st.session_state["quiz_result"] = {"kind": kind, "message": message, "review": review or []}


def _show_flash() -> None:
    result = st.session_state.pop("quiz_result", None)
    if not result:
        return
    (st.success if result["kind"] == "good" else st.error)(result["message"])
    if result["review"]:
        with st.expander("See the answers", expanded=result["kind"] != "good"):
            for q in result["review"]:
                st.markdown(f"{':material/check_circle:' if q['correct'] else ':material/cancel:'} **{q['q']}**")
                st.write(f"Answer: {q['answer']}")
                if q["evidence"]:
                    st.caption(f"From the material: {q['evidence']}")


def _questions(quiz: list[dict[str, Any]], key: str, button: str) -> list[int] | None:
    """Show a quiz and return the answers once every question is answered and submitted."""
    with st.form(f"form_{key}", border=False):
        picks = [
            st.radio(
                q["q"],
                options=range(len(q["options"])),
                index=None,
                format_func=lambda i, opts=q["options"]: opts[i],
                key=f"{key}_{idx}",
            )
            for idx, q in enumerate(quiz)
        ]
        if not st.form_submit_button(button, type="primary"):
            return None
    if any(p is None for p in picks):
        st.error("Please answer every question before submitting.")
        return None
    return [int(p) for p in picks]


def _submit(oid: int, concept: str, answers: list[int], memory_check: bool) -> None:
    res = api_post(
        f"/objectives/{oid}/quiz", {"concept": concept, "answers": answers, "memory_check": memory_check}
    )
    if not res:
        return
    score = f"{res['correct']} of {res['total']} correct"
    if res["passed"]:
        message = f"{'Still remembered' if memory_check else 'Passed'}: {concept}, {score}."
        if res["next_check_day"] is not None:
            message += f" Next memory check: day {res['next_check_day']}."
    else:
        message = f"{concept}: {score}. {res['diagnosis']}"
        if res.get("skip_proposal"):
            message += f" Time is now short, so see the suggestion to skip '{res['skip_proposal']}'."
    _flash("good" if res["passed"] else "bad", message, res["review"])
    st.rerun()


def _memory_check(oid: int, due: list[dict[str, Any]]) -> None:
    """Ask the oldest due check first, one at a time."""
    c = min(due, key=lambda item: item["check_day"])
    with st.container(key="card_check"):
        st.subheader(f":material/history: Memory check: {c['name']}")
        waiting = f" {len(due) - 1} more after this." if len(due) > 1 else ""
        st.caption(f"You passed this on day {c['passed_day']}. Do you still know it?{waiting}")
        if not c["check_quiz"]:
            st.info("New questions are being written. They will appear here shortly.")
            return
        if not c["check_quiz"]["verified"]:
            st.warning("These questions could not be checked against the paper.")
        key = f"check_{oid}_{c['id']}_{c['passes']}_{c['passed_day']}"
        answers = _questions(c["check_quiz"]["questions"], key, "Check my memory")
        if answers is not None:
            _submit(oid, c["name"], answers, memory_check=True)


@st.fragment(run_every=2)
def _live_progress(oid: int, seen: int, first_build: bool) -> None:
    """Follow the agent's work, refreshing the page only when a step finishes."""
    current = api_get("/state", {"objective_id": oid})
    if current is None:
        return
    steps = [t for t in current["tasks"] if t["status"] != "skipped"]
    done = sum(t["status"] in ("done", "failed") for t in steps)
    if done != seen:
        st.rerun()
    label = "Building your study materials" if first_build else "Preparing in the background"
    st.progress(done / max(1, len(steps)), text=f"{label}: {done} of {len(steps)} steps")


def _prerequisite_map(concepts: list[dict[str, Any]]) -> None:
    lines = [
        "digraph G { rankdir=LR; ranksep=0.45; nodesep=0.25; bgcolor=transparent;",
        'node [shape=box, style="rounded,filled", fontname="Segoe UI", fontsize=15, margin="0.2,0.12"];',
    ]
    for c in concepts:
        kind = (
            "skipped" if c["skipped"]
            else "check" if c["check_due"]
            else "mastered" if c["mastered"]
            else "ready" if c["lesson"]
            else "waiting"
        )
        when = {
            "skipped": "Skipped",
            "check": "Memory check due",
            "mastered": "Mastered",
        }.get(kind) or ("Studied" if c["studied"] else f"Due day {c['due_day']}")
        label = json.dumps(f"{c['name']}\n{when}, {c['hours']:g}h", ensure_ascii=False)
        lines.append(f'{json.dumps(c["name"], ensure_ascii=False)} [label={label}, class="{kind}"];')
        for p in c["prereqs"]:
            lines.append(f"{json.dumps(p, ensure_ascii=False)} -> {json.dumps(c['name'], ensure_ascii=False)};")
    lines.append("}")
    st.graphviz_chart("\n".join(lines))


st.set_page_config(page_title="Paper Prep Tutor", page_icon=":material/school:", layout="wide")
look.apply()
title_col, look_col = st.columns([3, 1], vertical_alignment="center")
title_col.title("Paper Prep Tutor", anchor=False)
with look_col:
    look.appearance_switch()
st.caption("Turn any research paper into a source-checked study plan that fits your deadline.")

page = st.segmented_control(
    "What should the agent do?",
    ["Study tutor", "Scheduled research summary"],
    default="Study tutor",
    required=True,
    key="page",
    bind="query-params",
    label_visibility="collapsed",
)
if page == "Scheduled research summary":
    digest_page.render(api_get, api_post)
    st.stop()

state = api_get("/state")
if state is None:
    st.stop()

if state.get("mock_mode"):
    st.info(
        "Running in **sample mode** (no API key configured). Add `LLM_BASE_URL`, `LLM_API_KEY`, "
        "and `LLM_MODEL` to `.env` for personalized study plans from your own papers."
    )

obj = state.get("objective")
oid = obj["id"] if obj else None

with st.sidebar:
    with st.expander("New study plan", expanded=not oid, icon=":material/add:"):
        title = st.text_input("Paper title", placeholder="e.g. Attention Is All You Need")
        pdf = st.file_uploader("Upload paper (PDF)", type="pdf")
        paper_text = st.text_area("Or paste paper text / abstract", height=140)
        days = st.number_input("Days until deadline", min_value=1, max_value=90, value=7)
        hpd = st.number_input("Study hours per day", min_value=0.5, max_value=16.0, value=2.0, step=0.5)
        if st.button("Build Study Plan", type="primary", use_container_width=True):
            content = extract_pdf_text(pdf) if pdf else paper_text
            if pdf and not content.strip():
                st.warning("PDF had no selectable text; falling back to pasted text if provided.")
                content = paper_text
            res = api_post(
                "/objectives",
                {
                    "title": title or "Untitled paper",
                    "paper_text": content,
                    "deadline_day": int(days),
                    "hours_per_day": float(hpd),
                },
            )
            if res:
                st.success("Study plan started.")
                st.rerun()

    if oid:
        st.header("Your schedule")
        if st.button(
            "Mark today complete",
            icon=":material/check:",
            help="Counts today's topics as studied and moves to the next day.",
            use_container_width=True,
            disabled=not state["concepts"] or obj["current_day"] >= obj["deadline_day"],
        ):
            res = api_post(f"/objectives/{oid}/day/complete")
            if res:
                names = ", ".join(i["name"] for i in res["completed"]) or "nothing was planned"
                st.session_state["day_message"] = f"Moved to day {res['current_day']}. Studied: {names}."
                st.rerun()
        if "day_message" in st.session_state:
            st.success(st.session_state.pop("day_message"))
        cur_deadline = max(1, min(90, int(obj["deadline_day"])))
        new_dl = st.number_input("Deadline (day)", min_value=1, max_value=90, value=cur_deadline)
        if st.button("Update deadline", use_container_width=True):
            if api_post(f"/objectives/{oid}/deadline", {"deadline_day": int(new_dl)}):
                st.rerun()

    if st.button("Refresh", icon=":material/refresh:", use_container_width=True):
        st.rerun()

suggested_resp = api_get("/digests/papers", {"limit": 10})
suggested_papers = (suggested_resp or {}).get("papers", [])
if suggested_papers:
    with st.expander(f"Suggested papers from Scheduled Research Summary ({len(suggested_papers)})", expanded=not obj):
        for p in suggested_papers:
            pc1, pc2 = st.columns([4, 1])
            with pc1:
                st.markdown(f"**[{p['title']}]({p['url']})**")
                meta = f"Topic: {p['topic']} · {p['provider']} · Relevance: {p['relevance']:.0%}"
                if p.get("published"):
                    meta += f" · {p['published']}"
                st.caption(meta)
                blurb = (p.get("summary") or p.get("abstract") or "").strip()
                if blurb:
                    st.write(blurb[:350] + ("…" if len(blurb) > 350 else ""))
            with pc2:
                if st.button("Study this paper", key=f"study_paper_{p['id']}", use_container_width=True):
                    parts = [p["title"]]
                    if p.get("abstract"):
                        parts.append(p["abstract"])
                    if p.get("summary"):
                        parts.append(p["summary"])
                    res = api_post(
                        "/objectives",
                        {
                            "title": p["title"],
                            "paper_text": "\n\n".join(parts),
                            "deadline_day": int(days),
                            "hours_per_day": float(hpd),
                        },
                    )
                    if res:
                        st.success(f"Started study plan for '{p['title']}'.")
                        st.rerun()

if not obj:
    with st.container(key="card_welcome"):
        st.subheader("Start with a paper")
        st.write("Upload a research paper or paste its text in the sidebar, then click **Build Study Plan**.")
        st.write(
            "The agent works out what you need to learn first, writes lessons and quizzes, "
            "and checks later that you still remember them."
        )
    st.stop()

concepts = state["concepts"]
tasks = state["tasks"]
sources_all = state["sources"]
approvals = state["approvals"]
logs = state["logs"]

pending_approvals = [a for a in approvals if a["status"] == "pending"]
failed_tasks = [t for t in tasks if t["status"] == "failed"]
preparing = any(t["status"] in ("pending", "running") for t in tasks)
mastered_count = sum(1 for c in concepts if not c["skipped"] and c["mastered"])
active_count = sum(1 for c in concepts if not c["skipped"])
ready_lessons = sum(1 for c in concepts if not c["skipped"] and c["lesson"] and c["quiz"])

checks_due = [c for c in concepts if c["check_due"]]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Study day", f"{obj['current_day']} of {obj['deadline_day']}")
c2.metric("Lessons ready", f"{ready_lessons} of {active_count}")
c3.metric("Concepts mastered", f"{mastered_count} of {active_count}")
c4.metric("Needs you", len(pending_approvals) + len(failed_tasks) + len(checks_due))

if preparing:
    finished = sum(t["status"] in ("done", "failed") for t in tasks)
    _live_progress(oid, finished, first_build=not concepts or ready_lessons < active_count)

if obj["shortfall_hours"] > 0:
    has_skip_approval = any(a["kind"] == "skip_concept" for a in pending_approvals)
    if has_skip_approval:
        st.warning(
            f"Your schedule is short by **{obj['shortfall_hours']:.1f} hours**. "
            "Review the optional-topic suggestion below."
        )
    else:
        st.warning(
            f"Your schedule is short by **{obj['shortfall_hours']:.1f} hours**. "
            "All remaining topics are important or substantial parts of the paper, so none are "
            "recommended to skip. Extend the deadline or increase daily study hours."
        )

tab_plan, tab_learn, tab_report = st.tabs(["Study plan", "Learn and quiz", "Readiness report"])

with tab_plan:
    if checks_due:
        names = ", ".join(c["name"] for c in checks_due)
        st.info(f"**Memory check due:** {names}. Open **Learn and quiz** to answer.", icon=":material/history:")

    if pending_approvals:
        st.subheader("Decisions needed")
        for ap in pending_approvals:
            with st.container(key=f"card_approval_{ap['id']}"):
                st.write(ap["summary"])
                if ap["kind"] == "change_calendar":
                    _calendar_request(ap)
                    continue
                note = st.text_input(
                    "Note (optional — paste an open URL for missing sources)",
                    key=f"ap_note_{ap['id']}",
                )
                bc1, bc2 = st.columns(2)
                if bc1.button("Approve", key=f"ap_yes_{ap['id']}", type="primary"):
                    if api_post(f"/approvals/{ap['id']}/decide", {"approved": True, "note": note}):
                        st.rerun()
                if bc2.button("Keep as is", key=f"ap_no_{ap['id']}"):
                    if api_post(f"/approvals/{ap['id']}/decide", {"approved": False, "note": note}):
                        st.rerun()

    if state.get("calendar"):
        cal = state["calendar"]
        with st.container(key="card_calendar"):
            st.write(f"**Calendar file saved** with {cal['sessions']} study sessions.")
            st.caption(f"{cal['path']}  \nOpen it, or import it into Google Calendar, Outlook or Apple Calendar.")
            ics = requests.get(f"{API_URL}/objectives/{oid}/calendar.ics", timeout=10)
            if ics.ok:
                st.download_button(
                    "Download calendar file", data=ics.content, file_name=cal["name"], mime="text/calendar"
                )

    if concepts:
        by_name = {c["name"]: c for c in concepts}
        with st.container(key="card_today"):
            st.subheader("Today's focus")
            for item in state["today"]:
                c = by_name[item["name"]]
                st.write(f"**{c['name']}**, {item['hours']:g}h (importance {c['importance']} of 5)")
            if not state["today"]:
                st.write("You are caught up for today.")

        st.subheader("Prerequisite map")
        with st.container(key="card_map"):
            _prerequisite_map(concepts)

        st.subheader("Schedule")
        st.dataframe(
            [
                {
                    "Concept": c["name"],
                    "Prerequisites": ", ".join(c["prereqs"]) or "—",
                    "Importance": c["importance"],
                    "Hours": c["hours"],
                    "Due day": "—" if c["mastered"] or c["due_day"] is None else str(c["due_day"]),
                    "Studied": f"{min(c['studied_hours'], c['hours']):g} / {c['hours']:g} h",
                    "Mastery": c["mastery"],
                    "Memory check": f"Day {c['check_day']}" if c["check_day"] is not None else "—",
                    "Verified quiz": "Yes" if c["quiz_verified"] else "Pending / Review",
                    "Skipped": c["skipped"],
                }
                for c in concepts
            ],
            column_config={"Mastery": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)},
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Analyzing the paper and mapping prerequisites…")

with tab_learn:
    _show_flash()
    if checks_due:
        _memory_check(oid, checks_due)
    ready_concepts = [c for c in concepts if c["lesson"] and c["quiz"] and not c["skipped"]]
    if not ready_concepts:
        st.info("Your first lessons are still being written. They will appear here by themselves.")
    else:
        selected = st.selectbox(
            "Choose a concept",
            ready_concepts,
            format_func=lambda c: f"{c['name']} ({c['mastery']:.0%} mastery)",
        )
        col_lesson, col_src = st.columns([2, 1])
        with col_lesson, st.container(key="card_lesson"):
            st.markdown(selected["lesson"])
        with col_src:
            st.subheader("Open references")
            c_sources = [s for s in sources_all if s["concept"] == selected["name"]]
            if c_sources:
                for s in c_sources:
                    st.markdown(
                        f"- [{s['title']}]({s['url']})  \n"
                        f"  relevance `{s['relevance']:.2f}`"
                    )
            else:
                st.caption("No open external links found. Questions are checked against your paper text.")

        st.subheader("Concept quiz")
        if selected["quiz_verified"]:
            st.success("Answers verified independently against the paper and open references.")
        else:
            st.warning("Not independently verified yet — double-check answers against the original paper.")
        for fl in selected["quiz_flags"]:
            st.warning(fl)

        with st.container(key="card_quiz"):
            answers = _questions(selected["quiz"], f"quiz_{oid}_{selected['name']}", "Submit answers")
        if answers is not None:
            _submit(oid, selected["name"], answers, memory_check=False)

with tab_report:
    report = api_get("/report", {"objective_id": oid})
    if report and report.get("metrics"):
        m = report["metrics"]
        st.subheader(f"Readiness: {report['verdict']}")
        st.progress(
            min(1.0, float(report["readiness_score"])),
            text=f"Readiness score: {report['readiness_score']:.0%}",
        )
        if report.get("summary_note"):
            st.info(report["summary_note"])

        check_notes = ["passed"] if m["memory_checks_taken"] else []
        if m["memory_checks_due"]:
            check_notes.append(f"{m['memory_checks_due']} due now")
        r1, r2, r3, r4 = st.columns(4)
        r1.metric(
            "Concepts mastered",
            f"{report['mastered_count']} / {report['active_count']}",
            _fmt_pct(report.get("student_mastery_rate")),
            delta_color="off",
            delta_arrow="off",
        )
        r2.metric(
            "Studied on time",
            _fmt_pct(m.get("study_deadline_adherence_rate")),
            f"{m.get('study_on_time', 0)}/{m.get('study_deadline_measured', 0)} on time"
            if m.get("study_deadline_measured", 0)
            else "Nothing due yet",
            delta_color="off",
            delta_arrow="off",
        )
        r3.metric(
            "Memory checks",
            f"{m['memory_checks_passed']} of {m['memory_checks_taken']}" if m["memory_checks_taken"] else "None yet",
            ", ".join(check_notes) or None,
            delta_color="off",
            delta_arrow="off",
            help="New questions asked days after you passed a topic.",
        )
        r4.metric("Overdue topics", len(report.get("overdue_concepts", [])))

        col_g, col_s = st.columns(2)
        with col_g:
            st.subheader("Remaining gaps")
            if report["gaps"]:
                st.dataframe(
                    report["gaps"],
                    column_config={
                        "name": "Concept",
                        "mastery": st.column_config.NumberColumn("Mastery", format="percent"),
                        "due_day": "Due day",
                        "hours": "Hours",
                    },
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.success("All active concepts mastered!")
        with col_s:
            st.subheader("Skipped and unverified")
            st.write("**Skipped topics:** " + (", ".join(report["skipped_concepts"]) or "None"))
            if report["unverified_quizzes"]:
                st.warning("Review quizzes against paper: " + ", ".join(report["unverified_quizzes"]))
            else:
                st.write("**Quiz grounding:** All ready quizzes checked against paper & sources.")

        st.subheader("Agent reliability")
        a1, a2, a3 = st.columns(3)
        a1.metric("Finished without help", f"{m['tasks_auto_done']} of {m['tasks_total']} tasks")
        a2.metric(
            "Recovered from problems",
            m["recovery_text"],
            help="Tasks that failed or were interrupted, then finished properly by themselves. "
            "Tasks still running, or finished with backup material, are not counted as recovered.",
        )
        a3.metric("Your decisions and changes", m["human_interventions_count"])

        dl1, dl2 = st.columns(2)
        md_resp = requests.get(f"{API_URL}/report.md", params={"objective_id": oid}, timeout=10)
        if md_resp.ok:
            dl1.download_button(
                "Download Report (Markdown)",
                data=md_resp.text,
                file_name=f"study_report_{oid}.md",
                mime="text/markdown",
                use_container_width=True,
            )
        dl2.download_button(
            "Download Report (JSON)",
            data=json.dumps(report, indent=2),
            file_name=f"study_report_{oid}.json",
            mime="application/json",
            use_container_width=True,
        )

    if failed_tasks:
        st.divider()
        st.subheader("Needs a retry")
        for t in failed_tasks:
            st.error(f"Could not finish '{t['concept'] or t['kind']}': {t['error']}")
            if st.button(f"Retry {t['concept'] or t['kind']}", key=f"retry_btn_{t['id']}"):
                if api_post(f"/tasks/{t['id']}/retry"):
                    st.rerun()

    with st.expander("Activity log", expanded=False):
        for row in logs[:25]:
            prefix = f"[{row['at']}]"
            if row["level"] == "error":
                st.error(f"{prefix} {row['message']}")
            elif row["level"] == "warning":
                st.warning(f"{prefix} {row['message']}")
            else:
                st.text(f"{prefix} {row['message']}")
