"""Writes approved study sessions to an iCalendar (.ics) file."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend import db


def path_for(objective_id: int) -> Path:
    return db.DB_PATH.parent / "calendars" / f"study_plan_{int(objective_id)}.ics"


def save(obj: dict[str, Any], details: dict[str, Any], start_at: datetime, revision: int) -> Path:
    """Replace the plan's calendar file in one step, so a failure never leaves half a file."""
    path = path_for(obj["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_bytes(render(obj, details, start_at, revision).encode("utf-8"))
    partial.replace(path)
    return path


def render(obj: dict[str, Any], details: dict[str, Any], start_at: datetime, revision: int) -> str:
    """Place sessions back to back from the daily start time, in the calendar's own local time."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Paper Prep Tutor//Study Plan//EN"]
    next_start: dict[int, datetime] = {}
    for s in details["sessions"]:
        begin = next_start.get(s["day"], start_at + timedelta(days=s["day"] - details["first_day"]))
        end = begin + timedelta(minutes=max(1, round(s["hours"] * 60)))
        next_start[s["day"]] = end
        # The same session keeps its id, so importing a newer file updates it.
        uid = uuid.uuid5(uuid.NAMESPACE_OID, f"{obj['id']}|{obj['created_at']}|{s['day']}|{s['name']}")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@paper-prep-tutor",
            f"SEQUENCE:{revision}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{begin:%Y%m%dT%H%M%S}",
            f"DTEND:{end:%Y%m%dT%H%M%S}",
            f"SUMMARY:{_escape('Study: ' + s['name'])}",
            f"DESCRIPTION:{_escape('Study plan for ' + obj['title'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)


def _escape(text: str) -> str:
    text = " ".join(text.split())
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def _fold(line: str) -> str:
    """Split lines over 75 bytes, as the format requires, without cutting a character in half."""
    parts, size = [""], 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > 75:
            parts.append(" ")
            size = 1
        parts[-1] += ch
        size += width
    return "\r\n".join(parts)
