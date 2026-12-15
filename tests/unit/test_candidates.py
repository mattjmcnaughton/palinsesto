"""The candidate engine and the rules, on small hand-built desks."""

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


def desk(albums, past=(), current=(), rules=DEFAULT_RULES):
    return r.Desk(
        artists={a.artist_ids[0]: a.artist_ids[0].upper() for a in albums},
        albums={a.id: a for a in albums},
        sessions=(*past, week(0, current, closed=False)),
        rules=rules,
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


def test_a_favourite_returns_exactly_at_cooldown():
    favourite = album("favourite", "a")
    for off, expected in ((5, None), (6, "favourite")):
        d = desk(
            [favourite],
            past=[week(off, [r.Entry("favourite", "favourite", "", "favourite")])],
        )
        assert lanes(d).get("favourite") == expected, off
    reason = r.candidates(d)[0].reason
    assert reason == "Favourite on Mon 5 Oct. Last played 6 weeks ago."
    # One week reads as "1 week".
    d = desk(
        [favourite],
        past=[week(1, [r.Entry("favourite", "favourite", "", "favourite")])],
        rules=r.Rules(favourite_cooldown_weeks=1),
    )
    reason = r.candidates(d)[0].reason
    assert reason == "Favourite on Mon 9 Nov. Last played 1 week ago."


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


def test_not_for_me_hides_every_album_by_the_artist_new_releases_too():
    old = album("old", "a")
    other = album("other", "a")
    new = album("new", "a", released=MONDAY - timedelta(days=2))
    # The same shape for an artist with no verdict: its new release is offered.
    liked = album("liked", "b")
    liked_new = album("liked_new", "b", released=MONDAY - timedelta(days=2))
    d = desk(
        [old, other, new, liked, liked_new],
        past=[
            week(
                3,
                [
                    r.Entry("old", "first_play", "", "not_for_me"),
                    r.Entry("liked", "first_play", ""),
                ],
            )
        ],
    )
    assert lanes(d) == {"liked_new": "new_release"}


def test_keep_fills_kept_artists_with_unplayed_albums_only():
    kept, more = album("kept", "a"), album("more", "a")
    d = desk([kept, more], past=[week(2, [r.Entry("kept", "first_play", "", "keep")])])
    assert lanes(d) == {"more": "kept_artist"}
    assert r.candidates(d)[0].reason == "You kept A on Mon 2 Nov."


def test_favourites_come_only_from_a_favourite_verdict():
    # Played without a verdict, kept, or never played: none of these is a Favourite.
    plain, kept, fresh = album("plain", "a"), album("kept", "b"), album("fresh", "c")
    past = [
        week(
            10,
            [
                r.Entry("plain", "first_play", ""),
                r.Entry("kept", "first_play", "", "keep"),
            ],
        )
    ]
    assert "favourite" not in lanes(desk([plain, kept, fresh], past=past)).values()


def test_sessions_on_any_day_feed_favourites_kept_artists_and_not_for_me():
    favourite, kept, more, not_for_me, other = (
        album("favourite", "a"),
        album("kept", "b"),
        album("more", "b"),
        album("not_for_me", "c"),
        album("other", "c"),
    )
    played, fresh = album("played", "d"), album("fresh", "e")
    d = desk(
        [favourite, kept, more, not_for_me, other, played, fresh],
        past=[
            # A Friday six weeks and three days back: past the cooldown.
            on(45, r.Entry("favourite", "manual", "", "favourite")),
            on(1, r.Entry("kept", "manual", "", "keep"), r.Entry("played", "m", "")),
            on(3, r.Entry("not_for_me", "manual", "", "not_for_me")),
        ],
    )
    # A played album without a verdict has still been heard: no First play.
    assert lanes(d) == {
        "favourite": "favourite",
        "more": "kept_artist",
        "fresh": "first_play",
    }
    reasons = {c.album_id: c.reason for c in r.candidates(d)}
    assert reasons["favourite"] == "Favourite on Fri 2 Oct. Last played 6 weeks ago."
    assert reasons["more"] == "You kept B on Sun 15 Nov."


def test_a_later_session_verdict_overrides_an_earlier_one():
    kept, more = album("kept", "a"), album("more", "a")
    # Listed out of order: the order played follows the dates.
    d = desk(
        [kept, more],
        past=[
            on(2, r.Entry("kept", "m", "", "not_for_me")),
            week(3, [r.Entry("kept", "first_play", "", "keep")]),
        ],
    )
    assert lanes(d) == {}


def test_neutral_counts_as_heard_and_leaves_the_artist_standing():
    kept, kept_n, more = album("kept", "a"), album("kept_n", "a"), album("more", "a")
    # B's Favourite album would be back if a later Neutral lifted the Not for me.
    loved, not_for_me, not_for_me_n = (
        album("loved", "b"),
        album("not_for_me", "b"),
        album("not_for_me_n", "b"),
    )
    favourite = album("favourite", "c")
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
                not_for_me,
                not_for_me_n,
                favourite,
                unheard,
                heard,
            )
        },
        sessions=(
            week(
                20,
                [
                    r.Entry("kept", "first_play", "", "keep"),
                    r.Entry("loved", "first_play", "", "favourite"),
                ],
            ),
            week(
                19,
                [
                    r.Entry("not_for_me", "first_play", "", "not_for_me"),
                    r.Entry("favourite", "first_play", "", "favourite"),
                ],
            ),
            week(8, [r.Entry("favourite", "favourite", "", "neutral")]),
            week(
                3,
                [
                    r.Entry("kept_n", "m", "", "neutral"),
                    r.Entry("not_for_me_n", "m", "", "neutral"),
                ],
            ),
            on(2, r.Entry("heard", "m", "", "neutral")),
            week(0, (), closed=False),
        ),
        rules=DEFAULT_RULES,
    )
    # Keep still fills Kept artists and Not for me still hides. A Neutral album
    # is heard, so it is no First play, and a Neutral after Favourite ends it.
    assert lanes(d) == {"more": "kept_artist", "unheard": "first_play"}
    assert r.candidates(d)[0].reason == "You kept A on Mon 29 Jun."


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
