"""The candidate engine and the rules, on small hand-built desks."""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from palinsesto.domains import candidates as r
from palinsesto.dtos.desk import Genre

MONDAY = date(2026, 11, 16)  # ISO week 47


def album(id_, artist, *, released=date(2000, 1, 1), seconds=2700, genre="jazz"):
    return r.Album(id_, id_.title(), (artist,), released, seconds, genre)


def week(offset, entries, *, closed=True):
    """A session `offset` weeks before the open one."""
    starts = MONDAY - timedelta(weeks=offset)
    return r.SpinSession(f"w{offset}", starts, tuple(entries), closed)


def on(days_ago, *entries):
    """A closed session `days_ago` days before the open one."""
    return r.SpinSession(
        f"d{days_ago}", MONDAY - timedelta(days=days_ago), entries, True
    )


DEFAULT_RULES = r.Rules()


def desk(albums, past=(), current=(), rules=DEFAULT_RULES, marks=None):
    return r.Desk(
        artists={a.artist_ids[0]: a.artist_ids[0].upper() for a in albums},
        albums={a.id: a for a in albums},
        sessions=(*past, week(0, current, closed=False)),
        rules=rules,
        marks=marks or {},
    )


def lanes(d):
    return {c.album_id: c.lane for c in r.candidates(d)}


def test_genre_is_any_lowercase_slug():
    genre = TypeAdapter(Genre)
    for ok in ("jazz", "reggae", "drum-and-bass", "unsorted"):
        assert genre.validate_python(ok) == ok
    for bad in ("Reggae", "dub reggae", "-dub", "", "x" * 81):
        with pytest.raises(ValidationError):
            genre.validate_python(bad)


def test_five_stars_return_exactly_at_cooldown():
    loved = album("loved", "a")
    for off, expected in ((5, None), (6, "favourite")):
        d = desk([loved], past=[week(off, [r.Entry("loved", "favourite", "", 5)])])
        assert lanes(d).get("loved") == expected, off
    reason = r.candidates(d)[0].reason
    assert reason == "Five stars on Mon 5 Oct. Last played 6 weeks ago."
    # One week reads as "1 week".
    d = desk(
        [loved],
        past=[week(1, [r.Entry("loved", "favourite", "", 5)])],
        rules=r.Rules(favourite_cooldown_weeks=1),
    )
    reason = r.candidates(d)[0].reason
    assert reason == "Five stars on Mon 9 Nov. Last played 1 week ago."


def test_asked_back_a_five_star_album_returns_before_the_cooldown():
    played = [
        week(2, [r.Entry("loved", "favourite", "", 5), r.Entry("fine", "", "", 4)])
    ]
    soon = album("loved", "a")
    d = desk([soon, album("fine", "b")], past=played)
    assert lanes(d) == {}
    asked = replace(soon, again="soon")
    fine = replace(album("fine", "b"), again="must")
    d = desk([asked, fine], past=played)
    # Four stars feed no lane even when asked back; Generate adds it as Manual.
    assert lanes(d) == {"loved": "favourite"}
    assert r.candidates(d)[0].reason == "Five stars on Mon 2 Nov. Play again soon."
    assert r.entry_for(d, "fine") == r.Entry("fine", "manual", "Must include.")


def test_new_release_window_edges():
    # An older album puts artist "a" in the Library; "b" has only its new one.
    back = album("back", "a", released=date(2001, 1, 1))
    rules = r.Rules(new_release_window_days=21)
    inside = album("inside", "a", released=MONDAY - timedelta(days=21))
    outside = album("outside", "a", released=MONDAY - timedelta(days=22))
    early = album("early", "a", released=MONDAY + timedelta(days=6))
    lone = album("lone", "b", released=MONDAY - timedelta(days=2))
    d = desk([back, inside, outside, early, lone], rules=rules)
    found = lanes(d)
    assert found["inside"] == "new_release"
    assert found["early"] == "new_release"
    # Outside the window, or by an artist with no other Library album, it is a
    # first play: saved or playlisted and never played.
    assert found["outside"] == "first_play"
    assert found["lone"] == "first_play"
    reason = next(c.reason for c in r.candidates(d) if c.album_id == "inside")
    assert reason == "3 more albums by A in your Library. Out 26 Oct."


def test_a_blocked_artist_has_no_album_in_any_lane_new_releases_too():
    old = album("old", "a")
    other = album("other", "a")
    new = album("new", "a", released=MONDAY - timedelta(days=2))
    # The same shape for an unmarked artist: its new release is offered.
    liked = album("liked", "b")
    liked_new = album("liked_new", "b", released=MONDAY - timedelta(days=2))
    d = desk(
        [old, other, new, liked, liked_new],
        past=[
            week(
                3,
                [
                    r.Entry("old", "first_play", "", 5),
                    r.Entry("liked", "first_play", ""),
                ],
            )
        ],
        marks={"a": r.ArtistMark("blocked", MONDAY)},
    )
    assert lanes(d) == {"liked_new": "new_release"}


def test_a_favourite_artist_fills_favourite_artists_with_unplayed_albums_only():
    played, more = album("played", "a"), album("more", "a")
    d = desk(
        [played, more],
        past=[week(2, [r.Entry("played", "first_play", "", 2)])],
        marks={"a": r.ArtistMark("favourite", MONDAY - timedelta(weeks=2))},
    )
    assert lanes(d) == {"more": "kept_artist"}
    assert r.candidates(d)[0].reason == "A, a favourite artist since Mon 2 Nov."


def test_only_five_stars_bring_an_album_back():
    # Never rated, four stars, or never played: none comes back.
    plain, four, fresh = album("plain", "a"), album("four", "b"), album("fresh", "c")
    past = [
        week(
            10,
            [r.Entry("plain", "first_play", ""), r.Entry("four", "first_play", "", 4)],
        )
    ]
    assert "favourite" not in lanes(desk([plain, four, fresh], past=past)).values()


def test_sessions_on_any_day_count_as_played():
    loved, played, fresh = (
        album("loved", "a"),
        album("played", "d"),
        album("fresh", "e"),
    )
    d = desk(
        [loved, played, fresh],
        past=[
            # A Friday six weeks and three days back: past the cooldown.
            on(45, r.Entry("loved", "manual", "", 5)),
            on(1, r.Entry("played", "m", "")),
        ],
    )
    # A played album without stars has still been heard: no First play.
    assert lanes(d) == {"loved": "favourite", "fresh": "first_play"}
    reasons = {c.album_id: c.reason for c in r.candidates(d)}
    assert reasons["loved"] == "Five stars on Fri 2 Oct. Last played 6 weeks ago."


def test_the_latest_stars_decide():
    loved, cooled = album("loved", "a"), album("cooled", "b")
    # Listed out of order: the order played follows the dates.
    d = desk(
        [loved, cooled],
        past=[
            week(8, [r.Entry("loved", "m", "", 3)]),
            week(20, [r.Entry("loved", "m", "", 5), r.Entry("cooled", "m", "", 5)]),
            week(9, [r.Entry("cooled", "m", "", 4)]),
        ],
    )
    assert lanes(d) == {}


def test_a_missed_album_is_not_played():
    # Missed in its only session: still a First play, and its artist unplayed.
    missed, same_artist = album("missed", "a"), album("same_artist", "a")
    # Missed after five stars: the five stars still bring it back.
    loved = album("loved", "b")
    d = desk(
        [missed, same_artist, loved],
        past=[
            week(10, [r.Entry("loved", "m", "", 5)]),
            on(
                1,
                r.Entry("missed", "m", "", None, True),
                r.Entry("loved", "m", "", None, True),
            ),
        ],
    )
    assert lanes(d) == {
        "missed": "first_play",
        "same_artist": "first_play",
        "loved": "favourite",
    }


def test_entry_for_falls_back_to_manual():
    played = album("played", "a")
    d = desk([played], past=[week(1, [r.Entry("played", "favourite", "", None)])])
    assert r.entry_for(d, "played") == r.Entry(
        "played", "manual", "Added from your library."
    )


def test_checks_count_lanes_length_and_repeat_artist():
    a = album("a", "x", seconds=3 * 3600, genre="jazz")
    b = album("b", "x", seconds=3600, genre="rock")
    c = album("c", "y", seconds=3600, genre="unsorted")
    entries = [
        r.Entry("a", "new_release", ""),
        r.Entry("b", "favourite", ""),
        r.Entry("c", "first_play", ""),
    ]
    d = desk([a, b, c], current=entries)
    checks = {c.id: c for c in r.checks(d, d.current)}
    assert checks["len"].ok and checks["len"].value == "5 h 00 min"
    assert not checks["new_release"].ok and checks["new_release"].value == "1"
    assert checks["favourite"].ok and checks["first_play"].ok
    # Jazz is 3 of 5 hours: 60%, over the 40% cap. Unsorted never counts as a genre.
    assert not checks["genre"].ok and checks["genre"].value == "Jazz 60%"
    assert not checks["artist"].ok and checks["artist"].value == "X"


def test_a_genre_outside_the_named_ones_is_title_cased():
    a = album("a", "x", seconds=3 * 3600, genre="dub-reggae")
    b = album("b", "y", seconds=2 * 3600, genre="jazz")
    d = desk([a, b], current=[r.Entry("a", "manual", ""), r.Entry("b", "manual", "")])
    genre = next(c for c in r.checks(d, d.current) if c.id == "genre")
    assert genre.value == "Dub reggae 60%"


def test_unsorted_alone_never_breaks_the_genre_rule():
    a = album("a", "x", seconds=5 * 3600, genre="unsorted")
    d = desk([a], current=[r.Entry("a", "manual", "")])
    genre = next(c for c in r.checks(d, d.current) if c.id == "genre")
    assert genre.ok and genre.value == "None"
