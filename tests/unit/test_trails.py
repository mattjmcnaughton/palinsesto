"""Trails from Favourites: which albums start a trail, and the year trail."""

from datetime import date, timedelta

from palinsesto.domains import candidates as r
from palinsesto.domains import trails as t

MONDAY = date(2026, 11, 16)


def album(id_, artist="a", year=2001, genre="jazz"):
    return r.Album(id_, id_.title(), (artist,), date(year, 3, 1), 2700, genre)


def week(id_, weeks_ago, entries):
    return r.SpinSession(id_, MONDAY - timedelta(weeks=weeks_ago), tuple(entries), True)


def desk(albums, past=()):
    return r.Desk(
        artists={"a": "A", "b": "B", "c": "C"},
        albums={a.id: a for a in albums},
        sessions=(*past, r.SpinSession("now", MONDAY, (), False)),
        rules=r.Rules(),
    )


def test_the_latest_verdict_decides():
    d = desk(
        [album("kept"), album("cooled"), album("daily", "b"), album("old", "c")],
        past=[
            week("w8", 8, [r.Entry("old", "favourite", "", "favourite")]),
            week("w6", 6, [r.Entry("cooled", "favourite", "", "favourite")]),
            # Played again without a verdict: still Favourite.
            week("w4", 4, [r.Entry("old", "favourite", "", None)]),
            # A later Keep replaces Favourite.
            week("w2", 2, [r.Entry("cooled", "favourite", "", "keep")]),
            r.SpinSession(
                "fri",
                MONDAY - timedelta(days=3),
                (r.Entry("daily", "manual", "", "favourite"),),
                True,
            ),
        ],
    )
    found = t.favourites(d)
    # Most recently marked first, dated by its session.
    assert [f.album_id for f in found] == ["daily", "old"]
    assert found[0].on == "Fri 13 Nov"


def test_the_year_trail_skips_played_not_for_me_and_own_albums():
    start = album("start", "a")
    d = desk(
        [
            start,
            album("same_artist", "a"),
            album("not_for_me", "b"),
            album("played", "c"),
            album("other_year", "c", year=2002),
            album("other_genre", "c", genre="folk"),
            album("zfits", "c"),
        ],
        past=[
            week("w3", 3, [r.Entry("start", "favourite", "", "favourite")]),
            week("w2", 2, [r.Entry("not_for_me", "first_play", "", "not_for_me")]),
            week("w1", 1, [r.Entry("played", "first_play", "", None)]),
        ],
    )
    marked = t.favourites(d)[0]
    assert t.same_year(d, marked, set()) == "zfits"
    assert t.same_year(d, marked, {"zfits"}) is None


def test_reasons_fit_the_pick_limit():
    start = t.Favourite("x", "Mon 5 Oct", MONDAY)
    reason = t.label_reason("L" * 400, 2020, "Title", 2020, start)
    assert len(reason) <= t.REASON_MAX and reason.endswith("…")
    assert t.player_reason("Ann", "drums (drum set)", "T", start) == (
        "Led by Ann, who played drums on T, which you marked Favourite on Mon 5 Oct."
    )
