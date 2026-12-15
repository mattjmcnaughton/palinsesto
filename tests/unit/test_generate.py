"""Generate: the Tune settings fill the open session from the Library."""

import random

from palinsesto.domains.generate import fill, follow

SETTINGS = {
    "hours": 2,
    "discovery": 50,
    "era": 50,
    "variety": 50,
    "album_length": 50,
    "track_length": 50,
}
LINK = [{"service": "spotify", "ref": "spotify:album:x", "matched_by": "import"}]


def album(id_, artist, released="2000-01-01", seconds=3600):
    return {
        "id": id_,
        "artist_ids": [artist],
        "released": released,
        "seconds": seconds,
        "tracks": 10,
        "genre": "jazz",
        "links": LINK,
        "kicked": None,
    }


def session(starts_on, *entries):
    """Entries are (album ID, missed)."""
    return {
        "starts_on": starts_on,
        "entries": [{"album_id": i, "missed": m} for i, m in entries],
    }


def data(*past, current=(), blocked=()):
    albums = {
        a["id"]: a for a in [album("a1", "A"), album("b1", "B"), album("c1", "C")]
    }
    artists = {
        x: {"name": x, "mark": "blocked" if x in blocked else None} for x in "ABC"
    }
    on_desk = session("2026-12-14", *((i, False) for i in current))
    return {"albums": albums, "artists": artists, "spin_sessions": [*past, on_desk]}


def test_never_fills_with_a_blocked_artist():
    for seed in range(4):
        chosen = fill(data(blocked="A"), {**SETTINGS, "hours": 9}, random.Random(seed))
        assert sorted(chosen) == ["b1", "c1"]


def test_an_album_missed_yesterday_can_come_back():
    # b1 was missed yesterday, so it hasn't played; a1 played yesterday.
    yesterday = session("2026-12-13", ("b1", True), ("a1", False))
    assert sorted(fill(data(yesterday), {**SETTINGS, "hours": 9})) == ["b1", "c1"]


def test_keeps_the_sessions_albums_and_skips_the_last_six_days():
    # b1 played four days ago; a1 played a week ago and may come back.
    recent = session("2026-12-10", ("b1", False))
    older = session("2026-12-07", ("a1", False))
    assert fill(data(older, recent, current=["c1"]), SETTINGS) == ["c1", "a1"]


def test_never_fills_with_a_kicked_album():
    kicked = data()
    kicked["albums"]["a1"]["kicked"] = {"on": "2026-12-01", "until": None}
    chosen = fill(kicked, {**SETTINGS, "hours": 9})
    assert sorted(chosen) == ["b1", "c1"]


def test_up_next_goes_first_unless_its_artist_is_blocked():
    queued = data(blocked="A")
    queued["up_next"] = ["a1", "c1", "b1"]
    for seed in range(8):
        chosen = fill(queued, {**SETTINGS, "hours": 1}, random.Random(seed))
        assert chosen == ["c1"]


def test_follow_plays_the_guidance_first_and_keeps_the_sessions_albums():
    # The guidance placed w1 (worship) first and e1 last. c1 was already in the
    # session, so it stays though the plan left it out; b1 played four days
    # ago and k1 is kicked, so neither comes in; a2 repeats a1's artist.
    plan = data(session("2026-12-10", ("b1", False)), current=["c1"])
    plan["albums"] |= {
        "w1": album("w1", "W", seconds=1800),
        "e1": album("e1", "E", seconds=1800),
        "k1": {**album("k1", "K"), "kicked": {"on": "2026-12-01", "until": None}},
        "a2": album("a2", "A"),
    }
    plan["artists"] |= {x: {"name": x, "mark": None} for x in "WEK"}
    wanted = ["w1", "b1", "k1", "a1", "a2", "e1"]
    assert follow(plan, SETTINGS, wanted, ["c1"], False) == ["w1", "a1", "e1", "c1"]
    # Pinned as closer, e1 stays last; the base tops the lineup up before it
    # to the target length, skipping what the plan already holds.
    short = ["w1", "e1"]
    assert follow(plan, {**SETTINGS, "hours": 4}, short, ["c1", "w1", "a1"], True) == [
        "w1",
        "c1",
        "a1",
        "e1",
    ]
