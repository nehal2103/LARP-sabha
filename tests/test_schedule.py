"""Tests for recurring-schedule calendar arithmetic."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend import schedule


def _ts(zone: str, *parts: int) -> float:
    return datetime(*parts, tzinfo=ZoneInfo(zone)).timestamp()


def test_weekly_run_uses_local_wall_time():
    # Sunday 27 Dec 2026 -> Monday 28 Dec 09:00 in India
    after = _ts("Asia/Kolkata", 2026, 12, 27, 12, 0)
    assert schedule.next_run_after(after, 0, 9, 0, "Asia/Kolkata") == _ts("Asia/Kolkata", 2026, 12, 28, 9, 0)


def test_exact_slot_moves_to_the_following_week():
    slot = _ts("UTC", 2026, 12, 28, 9, 0)
    assert schedule.next_run_after(slot, 0, 9, 0, "UTC") == slot + 7 * 86400
    assert schedule.next_run_after(slot - 1, 0, 9, 0, "UTC") == slot


def test_daily_run():
    after = _ts("UTC", 2026, 12, 31, 10, 0)
    assert schedule.next_run_after(after, None, 9, 0, "UTC") == _ts("UTC", 2027, 1, 1, 9, 0)


def test_local_time_is_kept_when_clocks_change():
    zone = "America/New_York"  # clocks go forward on Sunday 14 March 2027
    first = _ts(zone, 2027, 3, 8, 9, 0)
    second = schedule.next_run_after(first, 0, 9, 0, zone)
    assert datetime.fromtimestamp(second, ZoneInfo(zone)).hour == 9
    assert second - first == 7 * 86400 - 3600


def test_time_skipped_by_clock_change_still_runs_that_day():
    zone = "America/New_York"
    after = _ts(zone, 2027, 3, 14, 0, 0)
    found = datetime.fromtimestamp(schedule.next_run_after(after, None, 2, 30, zone), ZoneInfo(zone))
    assert (found.day, found.hour, found.minute) == (14, 3, 30)


@pytest.mark.parametrize("bad", ["", "9", "24:00", "09:60", "nine"])
def test_bad_times_are_rejected(bad):
    with pytest.raises(ValueError):
        schedule.parse_time(bad)


@pytest.mark.parametrize("bad", ["", "Mars/Base", "../etc/passwd"])
def test_bad_zones_are_rejected(bad):
    with pytest.raises(ValueError):
        schedule.get_zone(bad)
