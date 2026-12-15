"""Generate: the Tune settings fill the open session from the Library."""

import random

from palinsesto.domains.generate import fill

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
    return {
        "starts_on": starts_on,
        "entries": [{"album_id": i, "verdict": v} for i, v in entries],
    }


def data(*past, current=()):
    albums = {
        a["id"]: a for a in [album("a1", "A"), album("b1", "B"), album("c1", "C")]
    }
    on_desk = session("2026-12-14", *((i, None) for i in current))
    return {"albums": albums, "spin_sessions": [*past, on_desk]}


def test_not_for_me_stands_through_a_neutral_but_not_a_keep():
    not_for_me = session("2026-11-02", ("a1", "not_for_me"))
    assert "a1" not in fill(data(not_for_me), SETTINGS, random.Random(1))
    neutral = session("2026-11-20", ("a1", "neutral"))
    assert "a1" not in fill(data(not_for_me, neutral), SETTINGS, random.Random(1))
    keep = session("2026-11-20", ("a1", "keep"))
    chosen = fill(data(not_for_me, keep), {**SETTINGS, "hours": 3}, random.Random(1))
    assert "a1" in chosen


def test_keeps_the_sessions_albums_and_skips_the_last_six_days():
    # b1 played four days ago; a1 played a week ago and may come back.
    recent = session("2026-12-10", ("b1", None))
    older = session("2026-12-07", ("a1", None))
    assert fill(data(older, recent, current=["c1"]), SETTINGS) == ["c1", "a1"]


def test_never_fills_with_a_kicked_album():
    kicked = data()
    kicked["albums"]["a1"]["kicked"] = {"on": "2026-12-01", "until": None}
    chosen = fill(kicked, {**SETTINGS, "hours": 9})
    assert sorted(chosen) == ["b1", "c1"]


def test_up_next_goes_first_unless_its_artist_is_not_for_me():
    queued = data(session("2026-11-02", ("a1", "not_for_me")))
    queued["up_next"] = ["a1", "c1", "b1"]
    for seed in range(8):
        chosen = fill(queued, {**SETTINGS, "hours": 1}, random.Random(seed))
        assert chosen == ["c1"]
