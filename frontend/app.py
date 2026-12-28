"""Streamlit frontend for Paper Prep Tutor — clean public-facing study app."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any

import requests
import streamlit as st

import digest_page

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


st.set_page_config(page_title="Paper Prep Tutor", layout="wide")
st.title("Paper Prep Tutor")
st.caption("Turn any research paper into a structured, source-checked study plan tailored to your deadline.")

page = st.radio(
    "What should the agent do?",
    ["Study tutor", "Scheduled research summary"],
    horizontal=True,
    key="page",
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
    st.header("New Study Plan")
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
        st.divider()
        st.header("Schedule Settings")
        if st.button(
            "Mark today complete (+1 day)",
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

    st.divider()
    if st.button("Refresh", use_container_width=True):
        st.rerun()

if not obj:
    st.write("Upload a research paper or paste its text in the sidebar, then click **Build Study Plan**.")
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

c1, c2, c3, c4 = st.columns(4)
c1.metric("Study day", f"Day {obj['current_day']} / {obj['deadline_day']}")
c2.metric("Lessons ready", f"{ready_lessons} / {active_count}")
c3.metric("Concepts mastered", f"{mastered_count} / {active_count}")
c4.metric("Action needed", len(pending_approvals) + len(failed_tasks))

if preparing:
    st.info("Building your study materials… click **Refresh** in a moment for the latest updates.")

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

tab_plan, tab_learn, tab_report = st.tabs(["Study Plan", "Learn & Quiz", "Readiness Report"])

with tab_plan:
    if pending_approvals:
        st.subheader("Decisions Needed")
        for ap in pending_approvals:
            with st.container(border=True):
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
        with st.container(border=True):
            st.write(f"**Calendar file saved** with {cal['sessions']} study sessions.")
            st.caption(f"{cal['path']}  \nOpen it, or import it into Google Calendar, Outlook or Apple Calendar.")
            ics = requests.get(f"{API_URL}/objectives/{oid}/calendar.ics", timeout=10)
            if ics.ok:
                st.download_button(
                    "Download calendar file", data=ics.content, file_name=cal["name"], mime="text/calendar"
                )

    st.subheader("Prerequisite Map")
    if concepts:
        dot_lines = ["digraph G { rankdir=LR; node [shape=box, style=filled, fontname=Helvetica];"]
        for c in concepts:
            color = (
                "#d1d5db" if c["skipped"]
                else "#86efac" if c["mastered"]
                else "#fde68a" if c["lesson"]
                else "#e0f2fe"
            )
            when = "Studied" if c["studied"] else f"Due day {c['due_day']}"
            label = f"{c['name']}\\n({when} | {c['hours']}h | {c['mastery']:.0%})"
            dot_lines.append(f'{json.dumps(c["name"])} [label={json.dumps(label)}, fillcolor="{color}"];')
            for p in c["prereqs"]:
                dot_lines.append(f'{json.dumps(p)} -> {json.dumps(c["name"])};')
        dot_lines.append("}")
        st.graphviz_chart("\n".join(dot_lines))

        st.subheader("Today's Focus")
        by_name = {c["name"]: c for c in concepts}
        if state["today"]:
            for item in state["today"]:
                c = by_name[item["name"]]
                st.write(
                    f"- **{c['name']}** — {item['hours']:g}h "
                    f"(importance {c['importance']}/5, mastery {c['mastery']:.0%})"
                )
        else:
            st.write("You are caught up for today.")

        st.subheader("Schedule")
        st.dataframe(
            [
                {
                    "Concept": c["name"],
                    "Prerequisites": ", ".join(c["prereqs"]) or "—",
                    "Importance": c["importance"],
                    "Hours": c["hours"],
                    "Due day": c["due_day"],
                    "Studied": f"{min(c['studied_hours'], c['hours']):g} / {c['hours']:g} h",
                    "Mastery": f"{c['mastery']:.0%}",
                    "Verified quiz": "Yes" if c["quiz_verified"] else "Pending / Review",
                    "Skipped": c["skipped"],
                }
                for c in concepts
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Analyzing the paper and mapping prerequisites…")

with tab_learn:
    ready_concepts = [c for c in concepts if c["lesson"] and c["quiz"] and not c["skipped"]]
    if not ready_concepts:
        st.info("Your first lessons are still being generated. Click **Refresh** shortly.")
    else:
        selected = st.selectbox(
            "Choose a concept",
            ready_concepts,
            format_func=lambda c: f"{c['name']} ({c['mastery']:.0%} mastery)",
        )
        col_lesson, col_src = st.columns([2, 1])
        with col_lesson:
            st.markdown(selected["lesson"])
        with col_src:
            st.subheader("Open References")
            c_sources = [s for s in sources_all if s["concept"] == selected["name"]]
            if c_sources:
                for s in c_sources:
                    st.markdown(
                        f"- [{s['title']}]({s['url']})  \n"
                        f"  relevance `{s['relevance']:.2f}`"
                    )
            else:
                st.caption("No open external links found. Questions are checked against your paper text.")

        st.divider()
        st.subheader("Concept Quiz")
        if selected["quiz_verified"]:
            st.success("Answers verified independently against the paper and open references.")
        else:
            st.warning("Not independently verified yet — double-check answers against the original paper.")
        for fl in selected["quiz_flags"]:
            st.warning(fl)

        quiz = selected["quiz"]
        picks: list[int | None] = []
        for idx, q in enumerate(quiz):
            choice = st.radio(
                q["q"],
                options=list(range(len(q["options"]))),
                index=None,
                format_func=lambda i, opts=q["options"]: opts[i],
                key=f"quiz_{oid}_{selected['name']}_{idx}",
            )
            picks.append(choice)

        if st.button("Submit Answers", type="primary"):
            if any(p is None for p in picks):
                st.error("Please answer every question before submitting.")
            else:
                res = api_post(
                    f"/objectives/{oid}/quiz",
                    {"concept": selected["name"], "answers": [int(p) for p in picks if p is not None]},
                )
                if res:
                    if res["passed"]:
                        st.success(f"Passed! Score: {res['score']:.0%} ({res['correct']}/{res['total']}).")
                    else:
                        st.error(f"Score: {res['score']:.0%} ({res['correct']}/{res['total']}). {res['diagnosis']}")
                    if res.get("skip_proposal"):
                        st.warning(f"Schedule is short; review the optional suggestion to skip '{res['skip_proposal']}'.")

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

        r1, r2, r3 = st.columns(3)
        r1.metric(
            "Concepts mastered",
            f"{report['mastered_count']} / {report['active_count']}",
            _fmt_pct(report.get("student_mastery_rate")),
        )
        r2.metric(
            "Study deadline adherence",
            _fmt_pct(m.get("study_deadline_adherence_rate")),
            f"{m.get('study_on_time', 0)}/{m.get('study_deadline_measured', 0)} on time"
            if m.get("study_deadline_measured", 0)
            else "No due concepts yet",
        )
        r3.metric("Overdue topics", len(report.get("overdue_concepts", [])))

        col_g, col_s = st.columns(2)
        with col_g:
            st.subheader("Remaining Gaps")
            if report["gaps"]:
                st.dataframe(report["gaps"], use_container_width=True, hide_index=True)
            else:
                st.success("All active concepts mastered!")
        with col_s:
            st.subheader("Skipped & Unverified")
            st.write("**Skipped topics:** " + (", ".join(report["skipped_concepts"]) or "None"))
            if report["unverified_quizzes"]:
                st.warning("Review quizzes against paper: " + ", ".join(report["unverified_quizzes"]))
            else:
                st.write("**Quiz grounding:** All ready quizzes checked against paper & sources.")

        st.subheader("Agent Reliability")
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
        st.subheader("Items Needing Retry")
        for t in failed_tasks:
            st.error(f"Could not finish '{t['concept'] or t['kind']}': {t['error']}")
            if st.button(f"Retry {t['concept'] or t['kind']}", key=f"retry_btn_{t['id']}"):
                if api_post(f"/tasks/{t['id']}/retry"):
                    st.rerun()

    with st.expander("Activity Log", expanded=False):
        for row in logs[:25]:
            prefix = f"[{row['at']}]"
            if row["level"] == "error":
                st.error(f"{prefix} {row['message']}")
            elif row["level"] == "warning":
                st.warning(f"{prefix} {row['message']}")
            else:
                st.text(f"{prefix} {row['message']}")
