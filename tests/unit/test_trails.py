"""Trails from Heavy rotation: which albums start a trail, and the year trail."""

from datetime import date, timedelta

from palinsesto.domains import rotation as r
from palinsesto.domains import trails as t

MONDAY = date(2026, 11, 16)


def album(id_, artist="a", year=2001, genre="jazz"):
    return r.Album(id_, id_.title(), (artist,), date(year, 3, 1), 2700, genre)


def week(id_, weeks_ago, entries):
    return r.Week(id_, MONDAY - timedelta(weeks=weeks_ago), tuple(entries), True)


def desk(albums, past=(), days=()):
    return r.Desk(
        artists={"a": "A", "b": "B", "c": "C"},
        albums={a.id: a for a in albums},
        weeks=(*past, r.Week("now", MONDAY, (), False)),
        policy=r.Policy(),
        days=tuple(days),
    )


def test_the_latest_verdict_decides_and_daily_verdicts_count():
    d = desk(
        [album("kept"), album("cooled"), album("daily", "b"), album("old", "c")],
        past=[
            week("w8", 8, [r.Entry("old", "gold", "", "heavy")]),
            week("w6", 6, [r.Entry("cooled", "gold", "", "heavy")]),
            # Logged again without a verdict: still Heavy.
            week("w4", 4, [r.Entry("old", "gold", "", None)]),
            # A later Keep replaces Heavy.
            week("w2", 2, [r.Entry("cooled", "gold", "", "keep")]),
        ],
        days=[
            r.Day(
                MONDAY - timedelta(days=3), (r.Entry("daily", "manual", "", "heavy"),)
            )
        ],
    )
    found = t.heavy(d)
    # Most recently marked first; the day reads as the week it falls in.
    assert [h.album_id for h in found] == ["daily", "old"]
    assert found[0].week == (MONDAY - timedelta(weeks=1)).isocalendar().week


def test_the_year_trail_skips_logged_pulled_and_own_albums():
    start = album("start", "a")
    d = desk(
        [
            start,
            album("same_artist", "a"),
            album("pulled", "b"),
            album("logged", "c"),
            album("other_year", "c", year=2002),
            album("other_genre", "c", genre="folk"),
            album("zfits", "c"),
        ],
        past=[
            week("w3", 3, [r.Entry("start", "gold", "", "heavy")]),
            week("w2", 2, [r.Entry("pulled", "first", "", "pulled")]),
            week("w1", 1, [r.Entry("logged", "first", "", None)]),
        ],
    )
    heavy = t.heavy(d)[0]
    assert t.same_year(d, heavy, set()) == "zfits"
    assert t.same_year(d, heavy, {"zfits"}) is None


def test_reasons_fit_the_pick_limit():
    heavy = t.Heavy("x", 40, MONDAY)
    reason = t.label_reason("L" * 400, 2020, "Title", 2020, heavy)
    assert len(reason) <= t.REASON_MAX and reason.endswith("…")
    assert t.player_reason("Ann", "drums (drum set)", "T", heavy) == (
        "Led by Ann, who played drums on T, which you marked Heavy in week 40."
    )
