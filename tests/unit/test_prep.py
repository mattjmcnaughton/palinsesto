"""Anniversaries on the Monday prep sheet."""

from datetime import date

from palinsesto.services.prep import anniversary


def test_an_anniversary_falls_in_the_week_across_new_year():
    monday = date(2026, 12, 28)  # through Sunday 3 January 2027
    assert anniversary("1977-01-02", monday) == (date(2027, 1, 2), 50)
    assert anniversary("1999-12-28", monday) == (date(2026, 12, 28), 27)
    assert anniversary("1999-12-27", monday) is None


def test_only_full_earlier_dates_count():
    monday = date(2026, 12, 14)
    assert anniversary("1990-12", monday) is None
    assert anniversary("1990", monday) is None
    assert anniversary("2026-12-15", monday) is None  # released this week
