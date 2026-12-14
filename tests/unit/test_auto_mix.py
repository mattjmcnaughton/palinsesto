"""The server's Auto-fill: the same rules as the browser's autoFill.ts."""

import random
from datetime import date

from palinsesto.domains.auto_mix import auto_fill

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


def data(verdicts=(), daily=None):
    albums = {
        a["id"]: a for a in [album("a1", "A"), album("b1", "B"), album("c1", "C")]
    }
    week = {
        "starts_on": "2026-11-02",
        "entries": [{"album_id": i, "verdict": v} for i, v in verdicts],
    }
    return {"albums": albums, "weeks": [week], "daily": daily or {}}


def test_pulled_stays_pulled_through_a_neutral_but_not_a_keep():
    day = date(2026, 12, 14)
    pulled = auto_fill(data([("a1", "pulled")]), day, SETTINGS, random.Random(1))
    assert "a1" not in pulled
    still = data([("a1", "pulled")])
    still["daily"]["2026-11-20"] = {
        "album_ids": [],
        "marks": {"a1": {"verdict": "neutral"}},
    }
    assert "a1" not in auto_fill(still, day, SETTINGS, random.Random(1))
    back = data([("a1", "pulled")])
    back["daily"]["2026-11-20"] = {
        "album_ids": [],
        "marks": {"a1": {"verdict": "keep"}},
    }
    assert "a1" in auto_fill(back, day, {**SETTINGS, "hours": 3}, random.Random(1))


def test_keeps_the_days_albums_and_skips_the_weeks_others():
    daily = {
        "2026-12-14": {"album_ids": ["c1"], "marks": {}},
        "2026-12-16": {"album_ids": ["b1"], "marks": {}},
    }
    assert auto_fill(data(daily=daily), date(2026, 12, 14), SETTINGS) == ["c1", "a1"]


def test_never_fills_with_a_kicked_album():
    kicked = data()
    kicked["albums"]["a1"]["kicked"] = {"on": "2026-12-01", "until": None}
    chosen = auto_fill(kicked, date(2026, 12, 14), {**SETTINGS, "hours": 9})
    assert sorted(chosen) == ["b1", "c1"]


def test_up_next_goes_first_unless_its_artist_is_pulled():
    queued = data([("a1", "pulled")])
    queued["up_next"] = ["a1", "c1", "b1"]
    for seed in range(8):
        chosen = auto_fill(
            queued, date(2026, 12, 14), {**SETTINGS, "hours": 1}, random.Random(seed)
        )
        assert chosen == ["c1"]
