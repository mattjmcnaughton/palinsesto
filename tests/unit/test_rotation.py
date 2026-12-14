"""The candidate engine and weekly rules, on small hand-built desks."""

from datetime import date, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from palinsesto.domains import rotation as r
from palinsesto.dtos.desk import Genre

MONDAY = date(2026, 11, 16)  # ISO week 47


def album(id_, artist, *, released=date(2000, 1, 1), seconds=2700, genre="jazz"):
    return r.Album(id_, id_.title(), (artist,), released, seconds, genre)


def week(offset, entries, *, closed=True):
    starts = MONDAY - timedelta(weeks=offset)
    return r.Week(f"w{offset}", starts, tuple(entries), closed)


DEFAULT_POLICY = r.Policy()


def desk(albums, past=(), current=(), policy=DEFAULT_POLICY):
    return r.Desk(
        artists={a.artist_ids[0]: a.artist_ids[0].upper() for a in albums},
        albums={a.id: a for a in albums},
        weeks=(*past, week(0, current, closed=False)),
        policy=policy,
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


def test_gold_returns_exactly_at_cooldown():
    heavy = album("heavy", "a")
    for off, expected in ((5, None), (6, "gold")):
        d = desk([heavy], past=[week(off, [r.Entry("heavy", "gold", "", "heavy")])])
        assert lanes(d).get("heavy") == expected, off
    reason = r.candidates(d)[0].reason
    assert reason == "Heavy rotation in week 41. Off the log 6 weeks."


def test_current_window_edges():
    # An older album puts artist "a" in the Library; "b" has only its new one.
    back = album("back", "a", released=date(2001, 1, 1))
    policy = r.Policy(current_window_days=21)
    inside = album("inside", "a", released=MONDAY - timedelta(days=21))
    outside = album("outside", "a", released=MONDAY - timedelta(days=22))
    early = album("early", "a", released=MONDAY + timedelta(days=6))
    lone = album("lone", "b", released=MONDAY - timedelta(days=2))
    d = desk([back, inside, outside, early, lone], policy=policy)
    found = lanes(d)
    assert found["inside"] == "current"
    assert found["early"] == "current"
    # Outside the window, or by an artist with no other Library album, it is a
    # first play: saved or playlisted and never logged.
    assert found["outside"] == "first"
    assert found["lone"] == "first"
    reason = next(c.reason for c in r.candidates(d) if c.album_id == "inside")
    assert reason == "3 more albums by A in your Library. Out 26 Oct."


def test_pulled_artist_hides_every_album_but_not_currents():
    old = album("old", "a")
    other = album("other", "a")
    new = album("new", "a", released=MONDAY - timedelta(days=2))
    d = desk([old, other, new], past=[week(3, [r.Entry("old", "first", "", "pulled")])])
    assert lanes(d) == {"new": "current"}


def test_keep_fills_recurrents_with_unlogged_albums_only():
    kept, more = album("kept", "a"), album("more", "a")
    d = desk([kept, more], past=[week(2, [r.Entry("kept", "first", "", "keep")])])
    assert lanes(d) == {"more": "recurrent"}
    assert r.candidates(d)[0].reason == "You kept A in rotation in week 45."


def test_gold_comes_only_from_heavy_rotation():
    # Logged without a verdict, kept, or never logged: none of these is Gold.
    plain, kept, fresh = album("plain", "a"), album("kept", "b"), album("fresh", "c")
    past = [
        week(10, [r.Entry("plain", "first", ""), r.Entry("kept", "first", "", "keep")])
    ]
    assert "gold" not in lanes(desk([plain, kept, fresh], past=past)).values()


def test_daily_verdicts_feed_gold_recurrents_and_pulled():
    heavy, kept, more, pulled, other = (
        album("heavy", "a"),
        album("kept", "b"),
        album("more", "b"),
        album("pulled", "c"),
        album("other", "c"),
    )
    unrated = album("unrated", "d")

    def on(days_ago, *entries):
        return r.Day(MONDAY - timedelta(days=days_ago), tuple(entries))

    d = r.Desk(
        artists={x: x.upper() for x in "abcd"},
        albums={a.id: a for a in (heavy, kept, more, pulled, other, unrated)},
        weeks=(week(0, (), closed=False),),
        policy=DEFAULT_POLICY,
        days=(
            # Sunday of week 41, so six weeks off the log by week 47.
            on(36, r.Entry("heavy", "manual", "", "heavy")),
            on(1, r.Entry("kept", "manual", "", "keep"), r.Entry("unrated", "m", "")),
            on(3, r.Entry("pulled", "manual", "", "pulled")),
        ),
    )
    # An unrated daily album is still a first play; the rated ones feed lanes.
    assert lanes(d) == {"heavy": "gold", "more": "recurrent", "unrated": "first"}
    reasons = {c.album_id: c.reason for c in r.candidates(d)}
    assert reasons["heavy"] == "Heavy rotation in week 41. Off the log 6 weeks."
    assert reasons["more"] == "You kept B in rotation in week 46."


def test_a_later_daily_verdict_overrides_an_earlier_week():
    kept, more = album("kept", "a"), album("more", "a")
    d = r.Desk(
        artists={"a": "A"},
        albums={"kept": kept, "more": more},
        weeks=(
            week(3, [r.Entry("kept", "first", "", "keep")]),
            week(0, (), closed=False),
        ),
        policy=DEFAULT_POLICY,
        days=(
            r.Day(MONDAY - timedelta(days=2), (r.Entry("kept", "m", "", "pulled"),)),
        ),
    )
    assert lanes(d) == {}


def test_neutral_counts_as_heard_and_leaves_the_artist_standing():
    kept, kept_n, more = album("kept", "a"), album("kept_n", "a"), album("more", "a")
    # B's Heavy album would be Gold if a later Neutral lifted the Pulled.
    loved, pulled, pulled_n = (
        album("loved", "b"),
        album("pulled", "b"),
        album("pulled_n", "b"),
    )
    heavy = album("heavy", "c")
    unheard, heard = album("unheard", "d"), album("heard", "e")
    d = r.Desk(
        artists={x: x.upper() for x in "abcde"},
        albums={
            a.id: a
            for a in (
                kept,
                kept_n,
                more,
                loved,
                pulled,
                pulled_n,
                heavy,
                unheard,
                heard,
            )
        },
        weeks=(
            week(
                20,
                [
                    r.Entry("kept", "first", "", "keep"),
                    r.Entry("loved", "first", "", "heavy"),
                ],
            ),
            week(
                19,
                [
                    r.Entry("pulled", "first", "", "pulled"),
                    r.Entry("heavy", "first", "", "heavy"),
                ],
            ),
            week(8, [r.Entry("heavy", "gold", "", "neutral")]),
            week(
                3,
                [
                    r.Entry("kept_n", "m", "", "neutral"),
                    r.Entry("pulled_n", "m", "", "neutral"),
                ],
            ),
            week(0, (), closed=False),
        ),
        policy=DEFAULT_POLICY,
        days=(
            r.Day(MONDAY - timedelta(days=2), (r.Entry("heard", "m", "", "neutral"),)),
        ),
    )
    # Keep still fills Recurrents and Pulled still hides. A Neutral album is
    # heard, so it is no First play, and a Neutral after Heavy ends its Gold.
    assert lanes(d) == {"more": "recurrent", "unheard": "first"}
    assert r.candidates(d)[0].reason == "You kept A in rotation in week 27."


def test_entry_for_falls_back_to_manual():
    logged = album("logged", "a")
    d = desk([logged], past=[week(1, [r.Entry("logged", "gold", "", None)])])
    assert r.entry_for(d, "logged") == r.Entry(
        "logged", "manual", "Added from your library."
    )


def test_checks_count_lanes_length_and_repeat_artist():
    a = album("a", "x", seconds=3 * 3600, genre="jazz")
    b = album("b", "x", seconds=3600, genre="rock")
    c = album("c", "y", seconds=3600, genre="unsorted")
    entries = [
        r.Entry("a", "current", ""),
        r.Entry("b", "gold", ""),
        r.Entry("c", "first", ""),
    ]
    d = desk([a, b, c], current=entries)
    checks = {c.id: c for c in r.checks(d, d.current)}
    assert checks["len"].ok and checks["len"].value == "5 h 00 min"
    assert not checks["current"].ok and checks["current"].value == "1"
    assert checks["gold"].ok and checks["first"].ok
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


def test_next_week_catches_up_to_this_monday():
    closed = r.Week("w", MONDAY - timedelta(weeks=3), (), True)
    assert r.next_week_start(closed, MONDAY) == MONDAY
    assert r.next_week_start(
        r.Week("w", MONDAY, (), True), MONDAY
    ) == MONDAY + timedelta(days=7)
