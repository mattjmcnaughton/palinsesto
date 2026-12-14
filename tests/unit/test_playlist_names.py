from datetime import date

import pytest

from palinsesto.domains.playlist_names import (
    DEFAULTS,
    has_token,
    name_pattern,
    playlist_name,
)

# A Monday in ISO week 2 with a one-digit month and day.
MONDAY = date(2027, 1, 4)


@pytest.mark.parametrize(
    ("template", "name"),
    [
        # The defaults give the names Palinsesto sent before templates.
        (DEFAULTS["weekly"], "Palinsesto, week 1 (from 4 Jan)"),
        (DEFAULTS["daily"], "Palinsesto, Monday 04 Jan 2027"),
        ("YYYY-MM-DD-weekly", "2027-01-04-weekly"),
        ("YYYY MM DD Palinsesto Mix", "2027 01 04 Palinsesto Mix"),
        ("YYYYMMDD", "20270104"),
        ("ddd D MMMM, YY", "Mon 4 January, 27"),
        ("Week WW", "Week 01"),
        # Words that only contain token letters stay text.
        ("DJ Mix MIX Weekly Daily", "DJ Mix MIX Weekly Daily"),
    ],
)
def test_names(template, name):
    assert playlist_name(template, MONDAY) == name


def test_week_and_day_tokens_use_the_given_date():
    # 28 Dec 2026 is a Monday in ISO week 53.
    assert playlist_name("W WW D DD M MM", date(2026, 12, 28)) == "53 53 28 28 12 12"


def test_a_template_needs_a_date():
    assert has_token("Mix D")
    assert not has_token("Mix Weekly")


def test_patterns_match_every_date_and_nothing_else():
    weekly = name_pattern("YYYY-MM-DD-weekly")
    assert weekly.fullmatch(playlist_name("YYYY-MM-DD-weekly", date(2026, 9, 28)))
    assert not weekly.fullmatch("2026-09-28-weekly mix")
    assert not weekly.fullmatch("Road trip")
    daily = name_pattern(DEFAULTS["daily"])
    for day in (MONDAY, date(2026, 9, 30)):
        assert daily.fullmatch(playlist_name(DEFAULTS["daily"], day))
    # Text with regex characters is matched literally.
    dotted = name_pattern("D.M (mix)")
    assert dotted.fullmatch("4.1 (mix)")
    assert not dotted.fullmatch("4x1 (mix)")
