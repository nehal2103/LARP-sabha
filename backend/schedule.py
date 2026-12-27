"""Calendar arithmetic for recurring jobs. No database or network access."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def parse_time(value: str) -> tuple[int, int]:
    """Parse a 24-hour 'HH:MM' time."""
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", (value or "").strip())
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if hour <= 23 and minute <= 59:
            return hour, minute
    raise ValueError("Time must look like 09:00 (24-hour clock).")


def get_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo((name or "").strip())
    except (KeyError, ValueError, OSError) as exc:
        raise ValueError(f"Unknown time zone '{name}'. Example: Asia/Kolkata.") from exc


def next_run_after(
    after: float, weekday: int | None, hour: int, minute: int, zone_name: str
) -> float:
    """Return the first scheduled instant strictly later than `after`, as a UTC timestamp.

    weekday is 0 (Monday) to 6 (Sunday), or None for every day. The wall-clock time is kept
    across daylight-saving changes; a time skipped by a clock change runs just after the gap.
    """
    zone = get_zone(zone_name)
    first_date = datetime.fromtimestamp(after, zone).date()
    for offset in range(9):
        day = first_date + timedelta(days=offset)
        if weekday is not None and day.weekday() != weekday:
            continue
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).timestamp()
        if candidate > after:
            return candidate
    raise RuntimeError("No scheduled time found within nine days.")


def format_local(timestamp: float | None, zone_name: str) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, get_zone(zone_name)).strftime("%a %d %b %Y, %H:%M")


def utc_date(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
