"""Generate: the Tune settings fill the open session from the Library."""

import random

from palinsesto.domains.generate import again, fill, follow, keep_places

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


def session(starts_on, *entries, sent=True):
    """A session that closed, sent unless `sent` is False. Entries are
    (album ID, missed)."""
    return {
        "starts_on": starts_on,
        "closed": True,
        "played": sent,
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


def test_an_album_missed_yesterday_waits_out_the_window_too():
    # b1 was missed yesterday and a1 played: both were suggested that recently.
    yesterday = session("2026-12-13", ("b1", True), ("a1", False))
    assert fill(data(yesterday), {**SETTINGS, "hours": 9}) == ["c1"]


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


def library(n: int, *current, opener=None) -> dict:
    """n one-hour albums by n artists, x0 to x<n-1>, with these in the open
    session and a two-hour target."""
    albums = {f"x{i}": album(f"x{i}", f"X{i}") for i in range(n)}
    artists = {f"X{i}": {"name": f"X{i}", "mark": None} for i in range(n)}
    on_desk = {**session("2026-12-14", *((i, False) for i in current))}
    on_desk |= {"pinned": [opener] if opener else []}
    return {
        "albums": albums,
        "artists": artists,
        "spin_sessions": [on_desk],
        "tune": {**SETTINGS, "hours": 2},
    }


def test_generate_again_on_a_full_lineup_keeps_the_pins_and_picks_others():
    for seed in range(8):
        full = library(8, "x0", "x1", "x2", opener="x0")
        chosen = fill(again(full), full["tune"], random.Random(seed))
        # The opener stays first; x1 and x2, already heard, give way.
        assert chosen[0] == "x0" and len(chosen) == 2
        assert not {"x1", "x2"} & set(chosen)


def test_generate_again_takes_back_set_aside_albums_only_to_fill_the_length():
    # One other album: it comes in, then one set aside fills the length.
    full = library(4, "x0", "x1", "x2", opener="x0")
    chosen = fill(again(full), {**full["tune"], "hours": 3}, random.Random(1))
    assert chosen[:2] == ["x0", "x3"] and len(chosen) == 3
    assert chosen[2] in {"x1", "x2"}


def test_a_session_closed_unsent_holds_nothing_back():
    # Yesterday's lineup never went to Spotify: a1 and its artist A are new.
    yesterday = session("2026-12-13", ("a1", False), sent=False)
    assert sorted(fill(data(yesterday), {**SETTINGS, "hours": 9})) == [
        "a1",
        "b1",
        "c1",
    ]
    # Sent, it would wait out the six days.
    assert "a1" not in fill(
        data({**yesterday, "played": True}), SETTINGS | {"hours": 9}
    )


def test_generate_fills_around_a_short_lineup_as_before():
    short = library(8, "x5")
    assert again(short) is short
    assert fill(short, short["tune"], random.Random(2))[0] == "x5"


def test_consecutive_days_never_repeat_an_album():
    """As on 15 and 17 Dec: each day's session closes with most albums
    Missed, and the next day's Generate must still pick others."""
    lib = library(40)
    sessions = []
    for day in range(14, 21):
        on_desk = {**session(f"2026-12-{day}"), "opener": None, "closer": None}
        lib["spin_sessions"] = [*sessions, on_desk]
        chosen = fill(lib, lib["tune"], random.Random(day))
        assert len(chosen) == 2
        recent = {
            e["album_id"]
            for s in sessions
            if s["starts_on"] >= f"2026-12-{day - 6:02d}"
            for e in s["entries"]
        }
        assert not recent & set(chosen), day
        sessions.append(session(f"2026-12-{day}", *((i, True) for i in chosen)))


def test_must_include_comes_past_the_last_six_days_and_a_full_lineup():
    # m1 was missed two days ago, and the lineup already holds its two hours.
    full = library(8, "x0", "x1")
    full["albums"]["m1"] = {**album("m1", "X0"), "again": "must"}
    full["artists"]["X0"] = {"name": "X0", "mark": None}
    full["spin_sessions"].insert(0, session("2026-12-12", ("m1", True)))
    full["up_next"] = ["m1"]
    for seed in range(4):
        assert fill(full, full["tune"], random.Random(seed)) == ["x0", "x1", "m1"]
        assert "m1" in fill(again(full), full["tune"], random.Random(seed))
    # A plan that leaves it out still gets it from the plain fill.
    base = ["x0", "x1", "m1"]
    assert follow(full, full["tune"], ["x2"], base, False)[-1] == "m1"


def test_keep_all_week_comes_into_each_session_through_its_last_day():
    # w1, just found and not linked to Spotify yet, was in yesterday's session
    # and shares an artist with the lineup, which already holds its two hours.
    week = library(8, "x0", "x1")
    week["albums"]["w1"] = {
        **album("w1", "X0"),
        "links": [],
        "again": "week",
        "again_on": "2026-12-10",
        "again_until": "2026-12-16",
    }
    week["spin_sessions"].insert(0, session("2026-12-13", ("w1", False)))
    week["up_next"] = ["w1"]
    for day in ("2026-12-14", "2026-12-16"):
        week["spin_sessions"][-1]["starts_on"] = day
        for seed in range(4):
            assert fill(week, week["tune"], random.Random(seed)) == ["x0", "x1", "w1"]
    # The day after its last, it is like any other album and stays out.
    week["spin_sessions"][-1]["starts_on"] = "2026-12-17"
    assert "w1" not in fill(week, {**week["tune"], "hours": 12}, random.Random(0))


def test_generate_again_keeps_a_marked_album_already_in_the_lineup():
    # Up next leaves out what the lineup holds, so only the mark brings w1
    # back when Generate on a full lineup sets its albums aside.
    for mark in ("must", "week"):
        full = library(8, "x0", "w1")
        full["albums"]["w1"] = {**album("w1", "W"), "again": mark}
        full["albums"]["w1"]["again_until"] = "2026-12-16"
        full["artists"]["W"] = {"name": "W", "mark": None}
        for seed in range(4):
            assert "w1" in fill(again(full), full["tune"], random.Random(seed)), mark


def test_play_again_soon_is_likely_but_never_forced():
    def rate(asked: bool) -> float:
        hits = 0
        for seed in range(400):
            lib = library(30)
            if asked:
                lib["albums"]["x3"]["again"] = "soon"
            hits += "x3" in fill(lib, lib["tune"], random.Random(seed))
        return hits / 400

    # Two albums of thirty: by chance x3 comes about one time in fifteen.
    assert rate(False) < 0.15
    assert 0.3 < rate(True) < 0.9


def test_generate_again_keeps_a_pinned_album_in_its_place_in_the_middle():
    for seed in range(8):
        full = library(12, "x0", "x1", "x2", "x3", opener="x2")
        full["tune"]["hours"] = 4
        chosen = keep_places(full, fill(again(full), full["tune"], random.Random(seed)))
        assert chosen[2] == "x2" and len(chosen) == 4
        assert not {"x0", "x1", "x3"} & set(chosen)
