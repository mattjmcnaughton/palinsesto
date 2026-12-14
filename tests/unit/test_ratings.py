"""The ratings book on small hand-built desks."""

from datetime import timedelta

from palinsesto.domains import ratings
from palinsesto.domains import rotation as r

from .test_rotation import MONDAY, album, week


def make(albums, past=(), current=(), days=()):
    return r.Desk(
        artists={a.artist_ids[0]: a.artist_ids[0].upper() for a in albums},
        albums={a.id: a for a in albums},
        weeks=(*past, week(0, current, closed=False)),
        policy=r.Policy(),
        days=tuple(days),
    )


def e(album_id, verdict=None, lane="first"):
    return r.Entry(album_id, lane, "", verdict)


def test_lane_verdicts_cover_twelve_weeks_and_daily_mixes():
    albums = [album(x, x) for x in "abcdefghi"]
    past = [
        week(13, [e("a", "heavy")]),  # Outside the window.
        week(12, [e("b", "heavy"), e("c", "keep", lane="gold")]),
        week(1, [e("d", "pulled"), e("e")]),
        week(2, [e("h", "neutral")]),
    ]
    day = r.Day(MONDAY - timedelta(days=2), (e("f", "keep"), e("g"), e("i", "neutral")))
    book = ratings.book(make(albums, past, days=[day]))
    lanes = {row.lane: row for row in book.lanes}
    assert set(lanes) == {"first", "gold"}
    first = lanes["first"]
    assert (
        first.plays,
        first.heavy,
        first.keep,
        first.neutral,
        first.pulled,
        first.unrated,
    ) == (4, 1, 0, 1, 1, 1)
    assert (
        book.daily.plays,
        book.daily.keep,
        book.daily.neutral,
        book.daily.unrated,
    ) == (3, 1, 1, 1)
    # Neutral counts as rated.
    assert (book.closed_weeks, book.aired, book.rated) == (3, 8, 6)


def test_an_artist_wears_out_when_a_later_verdict_falls():
    albums = [album(f"{a}{i}", a) for a in "wxyz" for i in range(3)]
    past = [
        week(9, [e("w0", "heavy"), e("x0", "heavy"), e("y0", "keep"), e("z0", "keep")]),
        week(
            6,
            [e("w1", "neutral"), e("x1", "keep"), e("y1", "heavy"), e("z1", "pulled")],
        ),
        # w and x fall back from heavy; y keeps rising; z has only two plays.
        week(3, [e("w2", "neutral"), e("x2", "keep"), e("y2", "heavy")]),
    ]
    worn = ratings.book(make(albums, past)).worn_artists
    assert [(a.id, a.plays, a.verdicts) for a in worn] == [
        ("w", 3, ("heavy", "neutral", "neutral")),
        ("x", 3, ("heavy", "keep", "keep")),
    ]


def test_a_genre_wears_out_when_its_keep_share_falls_between_halves():
    def jazz(i):
        return album(f"j{i}", f"j{i}", genre="jazz")

    def rock(i):
        return album(f"r{i}", f"r{i}", genre="rock")

    albums = [jazz(i) for i in range(6)] + [rock(i) for i in range(6)]
    # Weeks 11 to 7 are the older half; 6 to 1 the recent half.
    past = [
        week(10, [e("j0", "heavy"), e("j1", "keep"), e("j2", "keep")]),
        week(10, [e("r0", "keep"), e("r1", "pulled"), e("r2", "keep")]),
        week(2, [e("j3", "pulled"), e("j4", "keep"), e("j5", "pulled")]),
        week(2, [e("r3", "keep"), e("r4", "pulled"), e("r5", "keep")]),
    ]
    worn = ratings.book(make(albums, past)).worn_genres
    assert [(g.genre, g.before, g.after) for g in worn] == [("jazz", 100, 33)]


def test_gold_due_back_lists_heavy_albums_near_the_end_of_their_cooldown():
    albums = [album(x, x) for x in ("due", "soon", "far", "playing", "relogged")]
    past = [
        week(8, [e("due", "heavy"), e("relogged", "heavy")]),
        week(3, [e("soon", "heavy"), e("relogged")]),
        week(1, [e("far", "heavy")]),
        week(7, [e("playing", "heavy")]),
    ]
    desk = make(albums, sorted(past, key=lambda w: w.starts_on), [e("playing")])
    due = ratings.book(desk).gold_due
    # Cooldown 6: "due" is 2 weeks past it, "soon" 3 weeks short, "far" 5 short.
    assert [(g.album_id, g.off, g.due_in) for g in due] == [
        ("due", 8, -2),
        ("soon", 3, 3),
    ]


def test_policy_rows_count_the_weeks_each_rule_held():
    a, b, c = (album(x, x, seconds=5 * 3600) for x in "abc")
    past = [
        week(2, [e("a", lane="current"), e("b", lane="gold")]),
        week(1, [e("c", lane="first")]),
    ]
    rows = {row.id: row for row in ratings.book(make([a, b, c], past)).policy}
    assert (rows["gold"].met, rows["gold"].weeks, rows["gold"].average) == (1, 2, 0.5)
    assert (rows["first"].met, rows["first"].average) == (1, 0.5)
    assert rows["len"].met == 1 and rows["len"].average is None
