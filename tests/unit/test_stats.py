"""Stats on small hand-built desks."""

from palinsesto.domains import candidates as r
from palinsesto.domains import stats

from .test_candidates import album, on, week


def make(albums, past=(), current=()):
    return r.Desk(
        artists={a.artist_ids[0]: a.artist_ids[0].upper() for a in albums},
        albums={a.id: a for a in albums},
        sessions=(*past, week(0, current, closed=False)),
        rules=r.Rules(),
    )


def e(album_id, verdict=None, lane="first_play"):
    return r.Entry(album_id, lane, "", verdict)


def test_lane_verdicts_cover_the_sessions_of_twelve_weeks():
    albums = [album(x, x) for x in "abcdefghi"]
    past = [
        week(13, [e("a", "favourite")]),  # Outside the window.
        week(12, [e("b", "favourite"), e("c", "keep", lane="favourite")]),
        week(1, [e("d", "not_for_me"), e("e")]),
        week(2, [e("h", "neutral")]),
        # A session copied from before spin sessions: its albums have no lane.
        on(2, *(e(x, v, lane="manual") for x, v in (("f", "keep"), ("g", None)))),
        on(2, e("i", "neutral", lane="manual")),
    ]
    found = stats.stats(make(albums, past))
    lanes = {row.lane: row for row in found.lanes}
    assert set(lanes) == {"first_play", "favourite", "manual"}
    first = lanes["first_play"]
    assert (
        first.plays,
        first.favourite,
        first.keep,
        first.neutral,
        first.not_for_me,
        first.unrated,
    ) == (4, 1, 0, 1, 1, 1)
    manual = lanes["manual"]
    assert (manual.plays, manual.keep, manual.neutral, manual.unrated) == (3, 1, 1, 1)
    # Neutral counts as rated.
    assert (found.closed_sessions, found.played, found.rated) == (5, 8, 6)


def test_an_artist_wears_out_when_a_later_verdict_falls():
    albums = [album(f"{a}{i}", a) for a in "wxyz" for i in range(3)]
    past = [
        week(
            9,
            [
                e("w0", "favourite"),
                e("x0", "favourite"),
                e("y0", "keep"),
                e("z0", "keep"),
            ],
        ),
        week(
            6,
            [
                e("w1", "neutral"),
                e("x1", "keep"),
                e("y1", "favourite"),
                e("z1", "not_for_me"),
            ],
        ),
        # w and x fall back from favourite; y keeps rising; z has only two plays.
        week(3, [e("w2", "neutral"), e("x2", "keep"), e("y2", "favourite")]),
    ]
    worn = stats.stats(make(albums, past)).worn_artists
    assert [(a.id, a.plays, a.verdicts) for a in worn] == [
        ("w", 3, ("favourite", "neutral", "neutral")),
        ("x", 3, ("favourite", "keep", "keep")),
    ]


def test_a_genre_wears_out_when_its_keep_share_falls_between_halves():
    def jazz(i):
        return album(f"j{i}", f"j{i}", genre="jazz")

    def rock(i):
        return album(f"r{i}", f"r{i}", genre="rock")

    albums = [jazz(i) for i in range(6)] + [rock(i) for i in range(6)]
    # Weeks 11 to 7 are the older half; 6 to 1 the recent half.
    past = [
        week(10, [e("j0", "favourite"), e("j1", "keep"), e("j2", "keep")]),
        week(10, [e("r0", "keep"), e("r1", "not_for_me"), e("r2", "keep")]),
        week(2, [e("j3", "not_for_me"), e("j4", "keep"), e("j5", "not_for_me")]),
        week(2, [e("r3", "keep"), e("r4", "not_for_me"), e("r5", "keep")]),
    ]
    worn = stats.stats(make(albums, past)).worn_genres
    assert [(g.genre, g.before, g.after) for g in worn] == [("jazz", 100, 33)]


def test_favourites_due_lists_favourite_albums_near_the_end_of_their_cooldown():
    albums = [album(x, x) for x in ("due", "soon", "far", "playing", "replayed")]
    past = [
        week(8, [e("due", "favourite"), e("replayed", "favourite")]),
        week(3, [e("soon", "favourite"), e("replayed")]),
        week(1, [e("far", "favourite")]),
        week(7, [e("playing", "favourite")]),
    ]
    desk = make(albums, sorted(past, key=lambda w: w.starts_on), [e("playing")])
    due = stats.stats(desk).favourites_due
    # Cooldown 6: "due" is 2 weeks past it, "soon" 3 weeks short, "far" 5 short.
    assert [(g.album_id, g.off, g.due_in) for g in due] == [
        ("due", 8, -2),
        ("soon", 3, 3),
    ]


def test_rule_rows_count_the_sessions_each_rule_held():
    a, b, c = (album(x, x, seconds=5 * 3600) for x in "abc")
    past = [
        week(2, [e("a", lane="new_release"), e("b", lane="favourite")]),
        week(1, [e("c", lane="first_play")]),
    ]
    rows = {row.id: row for row in stats.stats(make([a, b, c], past)).rules}
    assert (
        rows["favourite"].met,
        rows["favourite"].sessions,
        rows["favourite"].average,
    ) == (
        1,
        2,
        0.5,
    )
    assert (rows["first_play"].met, rows["first_play"].average) == (1, 0.5)
    assert rows["len"].met == 1 and rows["len"].average is None
