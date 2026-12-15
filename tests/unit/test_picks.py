"""The Picks lane on small hand-built desks."""

from datetime import date, timedelta

from palinsesto.domains import candidates as r
from palinsesto.domains import picks as p

MONDAY = date(2026, 11, 16)


def desk(albums, past=()):
    return r.Desk(
        artists={"a": "A", "b": "B"},
        albums={a.id: a for a in albums},
        sessions=(*past, r.SpinSession("now", MONDAY, (), False)),
        rules=r.Rules(),
    )


def album(id_, artist="a"):
    return r.Album(id_, id_.title(), (artist,), date(2001, 1, 1), 2700, "jazz")


def test_a_pick_wins_over_the_engine_lane_until_it_plays():
    fresh, favourite = album("fresh"), album("favourite", "b")
    past = r.SpinSession(
        "w6",
        MONDAY - timedelta(weeks=6),
        (r.Entry("favourite", "favourite", "", "favourite"),),
        True,
    )
    d = desk([fresh, favourite], past=[past])
    # Without Picks, the engine puts them in First plays and Favourites.
    assert {c.album_id: c.lane for c in p.candidates(d, [])} == {
        "fresh": "first_play",
        "favourite": "favourite",
    }
    chosen = [
        p.Pick("favourite", "#2 on a list.", MONDAY - timedelta(days=3)),
        p.Pick("fresh", "#9 on a list.", MONDAY - timedelta(days=9)),
    ]
    found = p.candidates(d, chosen)
    # Newest Pick first, each once, with the owner's approved reason.
    assert [(c.album_id, c.lane, c.reason) for c in found] == [
        ("favourite", "pick", "#2 on a list."),
        ("fresh", "pick", "#9 on a list."),
    ]
    assert p.entry_for(d, chosen, "fresh") == r.Entry("fresh", "pick", "#9 on a list.")

    # Played in a session after the Pick, it is spent: the engine decides
    # again. The favourite's play six weeks ago came before its Pick.
    played = r.SpinSession(
        "w1", MONDAY - timedelta(weeks=1), (r.Entry("fresh", "pick", ""),), True
    )
    later = desk([fresh, favourite], past=[past, played])
    assert [c.album_id for c in p.candidates(later, chosen) if c.lane == "pick"] == [
        "favourite"
    ]
    assert p.entry_for(later, chosen, "fresh").lane != "pick"
    # A Pick for an album no longer in the Library is ignored.
    assert (
        p.candidates(desk([fresh]), [p.Pick("gone", "x", MONDAY)])[0].lane
        == "first_play"
    )


def test_a_kicked_album_is_in_no_lane_not_even_as_a_pick():
    kicked = r.Album(
        "favourite", "Favourite", ("b",), date(2001, 1, 1), 2700, "jazz", True
    )
    new = r.Album("new", "New", ("a",), MONDAY, 2700, "jazz", True)
    past = r.SpinSession(
        "w6",
        MONDAY - timedelta(weeks=6),
        (r.Entry("favourite", "favourite", "", "favourite"),),
        True,
    )
    # Unkicked, "favourite" is a Favourite and "new" a New release beside "old".
    d = desk([kicked, new, album("old")], past=[past])
    chosen = [p.Pick("favourite", "#2 on a list.", MONDAY - timedelta(days=3))]
    assert {c.album_id: c.lane for c in p.candidates(d, chosen)} == {
        "old": "first_play"
    }
    # Added by hand anyway, it goes on as Search.
    assert p.entry_for(d, chosen, "favourite").lane == "manual"
