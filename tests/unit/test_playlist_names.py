from datetime import date

import pytest

from palinsesto.domains.playlist_names import (
    DEFAULT,
    LEGACY,
    every_template,
    has_token,
    name_pattern,
    playlist_name,
    session_name,
    session_template,
)

# A Monday in ISO week 2 with a one-digit month and day.
MONDAY = date(2027, 1, 4)


@pytest.mark.parametrize(
    ("template", "name"),
    [
        # The defaults give the names Palinsesto sent before templates.
        (LEGACY["weekly"], "Palinsesto, week 1 (from 4 Jan)"),
        (DEFAULT, "Palinsesto, Monday 04 Jan 2027"),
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
    daily = name_pattern(DEFAULT)
    for day in (MONDAY, date(2026, 9, 30)):
        assert daily.fullmatch(playlist_name(DEFAULT, day))
    # Text with regex characters is matched literally.
    dotted = name_pattern("D.M (mix)")
    assert dotted.fullmatch("4.1 (mix)")
    assert not dotted.fullmatch("4x1 (mix)")


def test_a_daily_template_carries_over_and_old_names_stay_skipped():
    stored = {"weekly": "YYYY-MM-DD-weekly", "daily": "Mix DD MMM"}
    assert session_template(stored) == "Mix DD MMM"
    assert session_template({**stored, "session": "S YYYYMMDD"}) == "S YYYYMMDD"
    assert session_template({}) == DEFAULT
    # Library sync still skips playlists named by any earlier template.
    names = [name_pattern(t) for t in every_template({"session": "S YYYYMMDD"})]
    for sent in ("Palinsesto, week 1 (from 4 Jan)", "S 20270104"):
        assert any(n.fullmatch(sent) for n in names)


def test_a_session_is_called_by_its_playlist_name():
    stored = {"session": "YYYY-MM-DD-weekly"}
    # A copied week's own name stays out of it.
    unsent = {"starts_on": "2027-01-04", "name": "Week 1", "sent": None}
    assert session_name(unsent, stored) == "2027-01-04-weekly"
    assert session_name(unsent, {}) == "Palinsesto, Monday 04 Jan 2027"
    # Once sent, the name Spotify has, even after the template changes.
    sent = {**unsent, "sent": {"name": "Harbour Lights Mix", "album_ids": []}}
    assert session_name(sent, stored) == "Harbour Lights Mix"
    # A send from before names were recorded takes the template.
    earlier = {**unsent, "sent": {"album_ids": []}}
    assert session_name(earlier, stored) == "2027-01-04-weekly"
