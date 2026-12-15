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


def e(album_id, stars=None, lane="first_play", missed=False):
    return r.Entry(album_id, lane, "", stars, missed)


def test_lane_stars_cover_the_sessions_of_twelve_weeks():
    albums = [album(x, x) for x in "abcdefghix"]
    past = [
        week(13, [e("a", 5)]),  # Outside the window.
        week(12, [e("b", 5), e("c", 4, lane="favourite")]),
        week(1, [e("d", 1), e("e"), e("x", missed=True)]),
        week(2, [e("h", 3)]),
        # A session copied from before spin sessions: its albums have no lane.
        on(2, *(e(x, v, lane="manual") for x, v in (("f", 4), ("g", None)))),
        on(2, e("i", 3, lane="manual")),
    ]
    found = stats.stats(make(albums, past))
    lanes = {row.lane: row for row in found.lanes}
    assert set(lanes) == {"first_play", "favourite", "manual"}
    first = lanes["first_play"]
    # A missed album is left out: it wasn't played.
    assert (first.plays, first.stars, first.unrated) == (4, [1, 0, 1, 0, 1], 1)
    manual = lanes["manual"]
    assert (manual.plays, manual.stars, manual.unrated) == (3, [0, 0, 1, 1, 0], 1)
    assert (found.closed_sessions, found.played, found.rated) == (5, 8, 6)


def test_an_artist_wears_out_when_later_stars_fall():
    albums = [album(f"{a}{i}", a) for a in "wxyz" for i in range(3)]
    past = [
        week(
            9,
            [
                e("w0", 5),
                e("x0", 5),
                e("y0", 4),
                e("z0", 4),
            ],
        ),
        week(
            6,
            [
                e("w1", 3),
                e("x1", 4),
                e("y1", 5),
                e("z1", 1),
            ],
        ),
        # w and x fall back from favourite; y keeps rising; z has only two plays.
        week(3, [e("w2", 3), e("x2", 4), e("y2", 5)]),
    ]
    worn = stats.stats(make(albums, past)).worn_artists
    assert [(a.id, a.plays, a.stars) for a in worn] == [
        ("w", 3, (5, 3, 3)),
        ("x", 3, (5, 4, 4)),
    ]


def test_a_genre_wears_out_when_its_four_and_five_star_share_falls():
    def jazz(i):
        return album(f"j{i}", f"j{i}", genre="jazz")

    def rock(i):
        return album(f"r{i}", f"r{i}", genre="rock")

    albums = [jazz(i) for i in range(6)] + [rock(i) for i in range(6)]
    # Weeks 11 to 7 are the older half; 6 to 1 the recent half.
    past = [
        week(10, [e("j0", 5), e("j1", 4), e("j2", 4)]),
        week(10, [e("r0", 4), e("r1", 1), e("r2", 4)]),
        week(2, [e("j3", 1), e("j4", 4), e("j5", 1)]),
        week(2, [e("r3", 4), e("r4", 1), e("r5", 4)]),
    ]
    worn = stats.stats(make(albums, past)).worn_genres
    assert [(g.genre, g.before, g.after) for g in worn] == [("jazz", 100, 33)]


def test_five_stars_due_lists_albums_near_the_end_of_their_cooldown():
    albums = [album(x, x) for x in ("due", "soon", "far", "playing", "replayed")]
    past = [
        week(8, [e("due", 5), e("replayed", 5)]),
        week(3, [e("soon", 5), e("replayed")]),
        week(1, [e("far", 5)]),
        week(7, [e("playing", 5)]),
    ]
    desk = make(albums, sorted(past, key=lambda w: w.starts_on), [e("playing")])
    due = stats.stats(desk).five_stars_due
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
