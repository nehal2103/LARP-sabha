"""Streamlit frontend for the Paper Prerequisite Tutor Agent (PS09)."""

from __future__ import annotations

import json
import os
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
        st.error(f"Backend unreachable at `{API_URL}` ({exc}). Start it with `uvicorn backend.api:app`.")
        return None


def api_post(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        r = requests.post(f"{API_URL}{path}", json=payload or {}, timeout=15)
        if r.status_code >= 400:
            detail = r.json().get("detail", r.text) if "application/json" in r.headers.get("content-type", "") else r.text
            st.error(f"Request failed: {detail}")
            return None
        return r.json()
    except requests.RequestException as exc:
        st.error(f"Backend error: {exc}")
        return None


def extract_pdf_text(uploaded_file: Any) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        st.error("`pypdf` is not installed. Run `pip install pypdf` or paste the paper text.")
        return ""
    reader = PdfReader(uploaded_file)
    return "\n".join(page.extract_text() or "" for page in reader.pages)


st.set_page_config(page_title="Paper Prerequisite Tutor Agent", layout="wide")
st.title("Paper Prerequisite Tutor Agent")
st.caption("PS09 — Autonomous Background Task Execution Agent")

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
        "Running in **mock mode** (sample concepts, open catalog links, and quizzes). "
        "Add `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` to `.env` and restart the backend for live LLM output."
    )

obj = state.get("objective")
oid = obj["id"] if obj else None

with st.sidebar:
    st.header("New Objective")
    title = st.text_input("Title", value="Attention Is All You Need")
    pdf = st.file_uploader("Paper (PDF)", type="pdf")
    paper_text = st.text_area("Or paste abstract / paper text", height=120)
    days = st.number_input("Days until deadline", min_value=1, max_value=90, value=7)
    hpd = st.number_input("Study hours per day", min_value=0.5, max_value=16.0, value=2.0, step=0.5)
    if st.button("Start Objective", type="primary", use_container_width=True):
        content = extract_pdf_text(pdf) if pdf else paper_text
        if pdf and not content.strip():
            st.warning("PDF had no selectable text; falling back to pasted text if present.")
            content = paper_text
        res = api_post(
            "/objectives",
            {
                "title": title,
                "paper_text": content,
                "deadline_day": int(days),
                "hours_per_day": float(hpd),
            },
        )
        if res:
            st.success(f"Started objective #{res['objective_id']}.")
            st.rerun()

    st.divider()
    st.header("Simulated Clock & Controls")
    if oid:
        if st.button("Advance +1 day", use_container_width=True):
            res = api_post(f"/objectives/{oid}/clock/advance", {"days": 1})
            if res:
                if res["missed"]:
                    st.warning(f"Missed: {', '.join(res['missed'])}. Rescheduled.")
                st.rerun()
        cur_deadline = max(1, min(90, int(obj["deadline_day"])))
        new_dl = st.number_input("Move deadline (day)", min_value=1, max_value=90, value=cur_deadline)
        if st.button("Apply deadline", use_container_width=True):
            if api_post(f"/objectives/{oid}/deadline", {"deadline_day": int(new_dl)}):
                st.rerun()

    st.divider()
    st.header("Failure Injection (Demo)")
    c1, c2 = st.columns(2)
    if c1.button("Fail AI", use_container_width=True):
        api_post("/debug/inject-failure", {"kind": "ai"})
        st.toast("Next AI call will fail and retry.")
    if c2.button("Fail check", use_container_width=True):
        api_post("/debug/inject-failure", {"kind": "verify"})
        st.toast("Next quiz check will fail and regenerate.")
    if st.button("Simulate paywalled source", use_container_width=True):
        api_post("/debug/inject-failure", {"kind": "source"})
        st.toast("Next source search will simulate a paywall.")

    st.divider()
    if st.button("Refresh", use_container_width=True):
        st.rerun()

if not obj:
    st.write("Upload a paper (or leave blank in mock mode) and press **Start Objective** in the sidebar.")
    st.stop()

concepts = state["concepts"]
tasks = state["tasks"]
sources_all = state["sources"]
approvals = state["approvals"]
logs = state["logs"]

pending_approvals = [a for a in approvals if a["status"] == "pending"]
done_tasks = sum(1 for t in tasks if t["status"] == "done")
total_tasks = sum(1 for t in tasks if t["status"] != "skipped")
mastered_count = sum(1 for c in concepts if not c["skipped"] and c["mastered"])
active_count = sum(1 for c in concepts if not c["skipped"])

m1, m2, m3, m4 = st.columns(4)
m1.metric("Clock", f"Day {obj['current_day']} / {obj['deadline_day']}")
m2.metric("Tasks done", f"{done_tasks} / {total_tasks}")
m3.metric("Concepts mastered", f"{mastered_count} / {active_count}")
m4.metric("Pending approvals", len(pending_approvals))

if obj["shortfall_hours"] > 0:
    st.warning(f"Schedule is short by **{obj['shortfall_hours']:.1f} hours**. Check pending skip approvals below.")

tab_overview, tab_study, tab_tasks, tab_report = st.tabs(
    ["Overview & Graph", "Study & Quiz", "Tasks & Activity", "Readiness Report"]
)

with tab_overview:
    if pending_approvals:
        st.subheader("Approvals Needed")
        for ap in pending_approvals:
            with st.container(border=True):
                st.write(f"**[{ap['kind']}]** {ap['summary']}")
                note = st.text_input(
                    "Note (optional — paste an open URL for missing sources)",
                    key=f"ap_note_{ap['id']}",
                )
                bc1, bc2 = st.columns(2)
                if bc1.button("Approve", key=f"ap_yes_{ap['id']}", type="primary"):
                    if api_post(f"/approvals/{ap['id']}/decide", {"approved": True, "note": note}):
                        st.rerun()
                if bc2.button("Reject", key=f"ap_no_{ap['id']}"):
                    if api_post(f"/approvals/{ap['id']}/decide", {"approved": False, "note": note}):
                        st.rerun()

    st.subheader("Prerequisite Graph")
    if concepts:
        dot_lines = ["digraph G { rankdir=LR; node [shape=box, style=filled, fontname=Helvetica];"]
        for c in concepts:
            color = "#d1d5db" if c["skipped"] else "#86efac" if c["mastered"] else "#fde68a" if c["lesson"] else "#e0f2fe"
            label = f"{c['name']}\\n(Due d{c['due_day']} | {c['hours']}h | {c['mastery']:.0%})"
            dot_lines.append(f'{json.dumps(c["name"])} [label={json.dumps(label)}, fillcolor="{color}"];')
            for p in c["prereqs"]:
                dot_lines.append(f'{json.dumps(p)} -> {json.dumps(c["name"])};')
        dot_lines.append("}")
        st.graphviz_chart("\n".join(dot_lines))

        st.subheader("Today's Plan")
        today_items = [
            c for c in concepts
            if not c["skipped"] and not c["mastered"] and c["due_day"] is not None and c["due_day"] <= obj["current_day"]
        ]
        if today_items:
            for c in today_items:
                st.write(f"- **{c['name']}** — {c['hours']}h (importance {c['importance']}/5, mastery {c['mastery']:.0%})")
        else:
            st.write("No overdue or due-today unmastered concepts right now.")

        st.subheader("Full Schedule")
        st.dataframe(
            [
                {
                    "Concept": c["name"],
                    "Prereqs": ", ".join(c["prereqs"]) or "—",
                    "Importance": c["importance"],
                    "Hours": c["hours"],
                    "Due day": c["due_day"],
                    "Mastery": f"{c['mastery']:.0%}",
                    "Lesson ready": bool(c["lesson"]),
                    "Quiz verified": bool(c["quiz_verified"]),
                    "Skipped": c["skipped"],
                }
                for c in concepts
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Extracting concepts and building the prerequisite graph... click Refresh in a moment.")

with tab_study:
    ready_concepts = [c for c in concepts if c["lesson"] and c["quiz"] and not c["skipped"]]
    if not ready_concepts:
        st.info("Study packs are being prepared in the background. Click **Refresh** shortly.")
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
            st.subheader("Open Sources")
            c_sources = [s for s in sources_all if s["concept"] == selected["name"]]
            if c_sources:
                for s in c_sources:
                    st.markdown(
                        f"- [{s['title']}]({s['url']})  \n"
                        f"  `{s['provider']}` · relevance `{s['relevance']:.2f}`"
                    )
            else:
                st.caption("No open sources saved yet. Paper text is used as primary source.")

        st.divider()
        st.subheader("Concept Quiz")
        if selected["quiz_verified"]:
            st.success("Quiz answers verified against source text.")
        if selected["quiz_flags"]:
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

        if st.button("Submit Quiz", type="primary"):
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
                        st.warning(f"Plan is now infeasible; approval requested to skip '{res['skip_proposal']}'.")

with tab_tasks:
    st.subheader("Background Task Table")
    st.dataframe(
        [
            {
                "ID": t["id"],
                "Kind": t["kind"],
                "Concept": t["concept"] or "—",
                "Deps": json.dumps(t["deps"]),
                "Due day": t["due_day"],
                "Status": t["status"],
                "Retries": f"{t['retries']}/{t['max_retries']}",
                "On time": "—" if t["on_time"] is None else ("Yes" if t["on_time"] else "No"),
                "Fallback": t["used_fallback"],
                "Error": t["error"] or "",
            }
            for t in tasks
        ],
        use_container_width=True,
        hide_index=True,
    )
    for t in tasks:
        if t["status"] == "failed":
            st.error(f"Task #{t['id']} ({t['kind']} {t['concept'] or ''}) failed: {t['error']}")
            if st.button(f"Retry task #{t['id']}", key=f"retry_btn_{t['id']}"):
                if api_post(f"/tasks/{t['id']}/retry"):
                    st.rerun()

    st.subheader("Activity Log")
    for row in logs:
        prefix = f"[{row['at']}] [{row['category']}]"
        if row["level"] == "error":
            st.error(f"{prefix} {row['message']}")
        elif row["level"] == "warning":
            st.warning(f"{prefix} {row['message']}")
        else:
            st.text(f"{prefix} {row['message']}")

with tab_report:
    report = api_get("/report", {"objective_id": oid})
    if report and report.get("metrics"):
        m = report["metrics"]
        st.subheader(f"Verdict: {report['verdict']}")
        st.progress(min(1.0, float(report["readiness_score"])), text=f"Readiness score: {report['readiness_score']:.0%}")

        r1, r2, r3, r4, r5 = st.columns(5)
        r1.metric("Auto completion", f"{m['autonomous_completion_rate']:.0%}", f"{m['tasks_auto_done']}/{m['tasks_total']}")
        r2.metric("Recovery rate", f"{m['recovery_rate']:.0%}", f"{m['resumes']} resumes / {m['retries']} retries")
        r3.metric("Scheduling ok", f"{m['scheduling_correctness_rate']:.0%}", f"{len(m['scheduling_violations'])} violations")
        r4.metric("Deadline adherence", f"{m['deadline_adherence_rate']:.0%}", f"{m['tasks_on_time']}/{m['tasks_deadline_measured']}")
        r5.metric("Interventions", m["human_interventions_count"])

        col_g, col_s = st.columns(2)
        with col_g:
            st.subheader("Remaining Gaps")
            if report["gaps"]:
                st.dataframe(report["gaps"], use_container_width=True, hide_index=True)
            else:
                st.success("All active concepts mastered!")
        with col_s:
            st.subheader("Skipped Concepts & Recovery Breakdown")
            st.write("**Skipped:** " + (", ".join(report["skipped_concepts"]) or "None"))
            st.write(
                f"**Recoveries:** {m['resumes']} resumes, {m['retries']} retries, "
                f"{m['fallbacks']} fallbacks, {m['quiz_regenerations']} quiz regenerations"
            )
            if report["unverified_quizzes"]:
                st.warning("Flagged quizzes: " + ", ".join(report["unverified_quizzes"]))

        if m["human_interventions"]:
            st.subheader("Human Interventions")
            st.dataframe(
                [{"Kind": iv["kind"], "Reason": iv["reason"]} for iv in m["human_interventions"]],
                use_container_width=True,
                hide_index=True,
            )

        md_resp = requests.get(f"{API_URL}/report.md", params={"objective_id": oid}, timeout=10)
        if md_resp.ok:
            st.download_button(
                "Download Report (Markdown)",
                data=md_resp.text,
                file_name=f"readiness_report_{oid}.md",
                mime="text/markdown",
            )
        st.download_button(
            "Download Report (JSON)",
            data=json.dumps(report, indent=2),
            file_name=f"readiness_report_{oid}.json",
            mime="application/json",
        )
