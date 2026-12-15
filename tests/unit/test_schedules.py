"""The schedule cadence: days, local time, clock changes and saved-late days."""

from datetime import UTC, date, datetime, time

from palinsesto.domains.schedules import days_of, due, mask, next_day, next_run

NY = "America/New_York"
MWF = mask([0, 2, 4])
SAVED = datetime(2026, 1, 1, tzinfo=UTC)


def utc(*args):
    return datetime(*args, tzinfo=UTC)


def test_days_round_trip_through_the_mask():
    assert MWF == 0b10101 and days_of(MWF) == [0, 2, 4]


def test_due_from_the_local_time_on_scheduled_days_only():
    # Monday 14 Dec 2026: 6 a.m. in New York is 11:00 UTC (EST).
    assert due(MWF, time(6), SAVED, utc(2026, 12, 14, 10, 59), NY) is None
    assert due(MWF, time(6), SAVED, utc(2026, 12, 14, 11, 0), NY) == date(2026, 12, 14)
    assert due(MWF, time(6), SAVED, utc(2026, 12, 15, 11, 0), NY) is None
    # 1 a.m. UTC Tuesday is still Monday evening in New York.
    assert due(MWF, time(6), SAVED, utc(2026, 12, 15, 1, 0), NY) == date(2026, 12, 14)


def test_daylight_saving_keeps_the_local_hour():
    # Wednesday 1 July 2026: EDT, so 6 a.m. is 10:00 UTC.
    assert due(MWF, time(6), SAVED, utc(2026, 7, 1, 9, 59), NY) is None
    assert due(MWF, time(6), SAVED, utc(2026, 7, 1, 10, 0), NY) == date(2026, 7, 1)


def test_saved_after_todays_time_waits_for_the_next_day():
    noon = utc(2026, 12, 14, 17)  # Monday noon in New York
    assert due(MWF, time(6), noon, noon, NY) is None
    upcoming = next_run(MWF, time(6), noon, noon, NY)
    assert upcoming == utc(2026, 12, 16, 11)  # Wednesday 6 a.m. in New York
    assert next_run(0, time(6), noon, noon, NY) is None


def test_the_next_session_falls_on_the_next_scheduled_day():
    # From Tuesday 15 Dec, Monday/Wednesday/Friday sessions next play Wednesday.
    assert next_day(MWF, date(2026, 12, 15)) == date(2026, 12, 16)
    assert next_day(MWF, date(2026, 12, 16)) == date(2026, 12, 16)
    # Saturday wraps to Monday; with no schedule, the start day itself.
    assert next_day(MWF, date(2026, 12, 19)) == date(2026, 12, 21)
    assert next_day(0, date(2026, 12, 19)) == date(2026, 12, 19)
