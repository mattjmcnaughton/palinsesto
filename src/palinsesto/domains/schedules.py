"""Schedules: on which days, and at what time, a Workspace's automatic work runs.

Pure, with an explicit `now`. After Accanto's Routine cadence and its daily
Notifications hour: the days are a bit mask (Monday is bit 0), the time is
local to the Workspace's time zone, and the first check at or after that
time runs it, once per local date. A date is never made up later: a missed
day stays missed. A schedule saved after today's time starts on its next day,
so saving one at noon never builds a session on the spot.
"""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# The New session schedule starts and generates a session (and with `finishes`,
# finalizes and sends it); the others queue their job. Its stored kind is
# still "daily_mix", from before spin sessions.
NEW_SESSION = "daily_mix"
KINDS = (NEW_SESSION, "discover", "library_sync", "genre_tagging")


def mask(days: Iterable[int]) -> int:
    """Weekday numbers (Monday 0 to Sunday 6) as a bit mask."""
    return sum(1 << d for d in set(days))


def days_of(weekdays: int) -> list[int]:
    return [d for d in range(7) if weekdays >> d & 1]


def next_day(weekdays: int, start: date) -> date:
    """The first day from `start` on one of the weekdays; `start` with none."""
    for offset in range(7):
        day = start + timedelta(days=offset)
        if weekdays >> day.weekday() & 1:
            return day
    return start


def slot(day: date, at: time, zone: str) -> datetime:
    """When `at` falls on `day` in the zone. A time skipped by a clock change
    resolves forward, as zoneinfo does."""
    return datetime.combine(day, at, tzinfo=ZoneInfo(zone))


def due(
    weekdays: int, at: time, saved_at: datetime, now: datetime, zone: str
) -> date | None:
    """The local date a schedule is due for at `now`, or None."""
    today = now.astimezone(ZoneInfo(zone)).date()
    if not weekdays >> today.weekday() & 1:
        return None
    start = slot(today, at, zone)
    return today if saved_at <= start <= now else None


def next_run(
    weekdays: int, at: time, saved_at: datetime, now: datetime, zone: str
) -> datetime | None:
    """The next time the schedule runs after `now`, or None with no days."""
    today = now.astimezone(ZoneInfo(zone)).date()
    for offset in range(8):
        day = today + timedelta(days=offset)
        start = slot(day, at, zone)
        if weekdays >> day.weekday() & 1 and start > now and start >= saved_at:
            return start
    return None
