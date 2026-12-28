"""Streamlit page for scheduled research summaries."""

from __future__ import annotations

from collections.abc import Callable
from datetime import time as clock_time
from typing import Any
from zoneinfo import available_timezones

import streamlit as st

Api = Callable[..., dict[str, Any] | None]

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
STEP_NAMES = {
    "search_openalex": "Search OpenAlex",
    "search_arxiv": "Search arXiv",
    "rank_papers": "Check relevance",
    "summarize_paper": "Summarize paper",
    "compile_digest": "Write report",
}
TRIGGERS = {"schedule": "on schedule", "catch_up": "catching up a missed time", "manual": "started by hand"}


def render(api_get: Api, api_post: Api) -> None:
    _new_schedule_form(api_post)
    _schedules(api_get, api_post)


def _browser_timezone() -> str:
    try:
        return st.context.timezone or "UTC"
    except AttributeError:  # Streamlit before 1.45
        return "UTC"


@st.cache_data
def _time_zones() -> list[str]:
    return sorted(available_timezones())


def _new_schedule_form(api_post: Api) -> None:
    zones = _time_zones()
    default_zone = _browser_timezone()
    with st.sidebar.form("new_digest"):
        st.header("New research summary")
        topic = st.text_input("Topic", placeholder="retrieval augmented generation", max_chars=200)
        day = st.selectbox("Run", [f"Every {d}" for d in DAYS] + ["Every day"])
        at = st.time_input("At", value=clock_time(9, 0), step=60)
        zone = st.selectbox("Time zone", zones, index=zones.index(default_zone if default_zone in zones else "UTC"))
        lookback = st.number_input("Days to look back the first time", min_value=1, max_value=60, value=7)
        max_papers = st.number_input("Papers per report", min_value=1, max_value=10, value=5)
        if st.form_submit_button("Schedule it", type="primary", use_container_width=True):
            created = api_post(
                "/digests",
                {
                    "topic": topic,
                    "weekday": None if day == "Every day" else DAYS.index(day.removeprefix("Every ")),
                    "time": at.strftime("%H:%M"),
                    "timezone": zone,
                    "lookback_days": int(lookback),
                    "max_papers": int(max_papers),
                },
            )
            if created:
                st.success(f"First run: {created['next_run_local']}")


@st.fragment(run_every=3)
def _schedules(api_get: Api, api_post: Api) -> None:
    data = api_get("/digests")
    if data is None:
        return
    if data["sample_data"]:
        st.warning("Using sample papers because `SEARCH_PROVIDER=mock`.")
    elif not data["ai_enabled"]:
        st.info("No AI key is set. Papers are real, but reports quote abstracts instead of AI summaries.")
    if not data["digests"]:
        st.write("Nothing scheduled yet. Add a topic in the sidebar.")
    for digest in data["digests"]:
        with st.container(key=f"card_digest_{digest['id']}"):
            _digest_card(digest, api_post)


def _digest_card(digest: dict[str, Any], api_post: Api) -> None:
    did = digest["id"]
    paused = digest["status"] == "paused"
    running = any(r["status"] == "running" for r in digest["runs"])

    info, run_col, pause_col = st.columns([5, 2, 2])
    info.subheader(digest["topic"])
    info.caption(
        f"{digest['schedule_text']}  \n" + ("Paused" if paused else f"Next run: {digest['next_run_local']}")
    )
    if run_col.button("Run now", key=f"run_{did}", disabled=running, use_container_width=True):
        api_post(f"/digests/{did}/run")
        st.rerun(scope="fragment")
    action = "resume" if paused else "pause"
    if pause_col.button(action.capitalize(), key=f"{action}_{did}", use_container_width=True):
        api_post(f"/digests/{did}/{action}")
        st.rerun(scope="fragment")

    m = digest["metrics"]
    cols = st.columns(4)
    for col, label, key in (
        (cols[0], "Runs completed", "completed"),
        (cols[1], "On time", "on_time"),
        (cols[2], "Recovered tasks", "recovered"),
    ):
        value = m[key]
        # Finished runs with no problems say nothing about recovery.
        empty = "Not tested" if key == "recovered" else "No data"
        col.metric(label, f"{value['good']} of {value['total']}" if value["total"] else empty)
    cols[3].metric("Started by hand", m["manual_runs"]["total"])

    for index, run in enumerate(digest["runs"]):
        _run_row(run, newest=index == 0)


def _run_row(run: dict[str, Any], newest: bool) -> None:
    done = sum(t["status"] == "done" for t in run["tasks"])
    status = {"running": f"Running, {done} steps done", "done": "Done", "failed": "Failed"}[run["status"]]
    with st.expander(f"{run['scheduled_local']}: {status} ({TRIGGERS[run['trigger']]})", expanded=newest):
        if run["error"]:
            st.error(run["error"])
        if run["report"]:
            st.download_button(
                "Download report",
                data=run["report"],
                file_name=f"research_summary_{run['id']}.md",
                mime="text/markdown",
                key=f"download_{run['id']}",
            )
            with st.container(border=True):
                st.markdown(run["report"])
        st.dataframe(
            [
                {
                    "Step": STEP_NAMES[t["kind"]],
                    "Status": t["status"],
                    "Retries": t["retries"],
                    "Problem": t["error"] or "",
                }
                for t in run["tasks"]
            ],
            use_container_width=True,
            hide_index=True,
        )
        for line in run["logs"]:
            st.caption(f"{line['at']}  {line['message']}")
