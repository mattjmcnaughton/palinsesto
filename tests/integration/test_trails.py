"""Trails from Favourites, against tests/fakes/music_sources and fake Spotify.

Tidal Lamps (Marisol Vane, 2020 on MusicBrainz) is marked Favourite. On the fake
MusicBrainz it shares the Harbour Sound label with Night Ferry, which is on
Spotify but not in the Library, and Ode Kettle plays bass on it and leads
Brass Weather, which is in the Library and never played.
"""

from datetime import date

from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import CREDENTIALS, run

IN_LIBRARY = ["Tidal Lamps", "Low Orbit", "Paper Harbour", "Saltmarsh", "Brass Weather"]


async def favourite_session(h):
    await h.provision()
    await h.sign_in()
    await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
    await h.connect_spotify()
    h.spotify.saved = [h.spotify.by_title(t)["id"] for t in IN_LIBRARY]
    await h.call("POST", "/spotify/sync", status=202)
    desk = await h.run_jobs()
    titles = {a["title"]: a["id"] for a in desk["albums"].values()}
    session_id = desk["open_spin_session_id"]
    await h.call(
        "POST", "/spin-session/entries", json={"album_id": titles["Tidal Lamps"]}
    )
    await h.call("POST", "/spin-session/next")
    desk = await h.call(
        "PATCH",
        f"/spin-sessions/{session_id}/entries/{titles['Tidal Lamps']}",
        json={"verdict": "favourite"},
    )
    closed = next(w for w in desk["spin_sessions"] if w["id"] == session_id)
    day = date.fromisoformat(closed["starts_on"])
    return titles, f"{day:%a} {day.day} {day:%b}"


def test_trails_draft_sourced_picks_and_a_feature_that_plays_as_a_block():
    async def scenario(h):
        titles, marked = await favourite_session(h)

        queued = await h.call("POST", "/trails", status=202)
        assert queued["desk"]["trails"]["state"] == "queued"
        desk = await h.run_jobs()
        assert desk["trails"]["state"] == "succeeded", desk["trails"]
        assert desk["trails"]["counts"] == {"followed": 1, "drafted": 2}
        drafted = {p["title"]: p for p in desk["proposals"]}
        feature_title = "Harbour Sound, 2020"
        assert set(drafted) == {feature_title, "Brass Weather"}
        feature, brass = drafted[feature_title], drafted["Brass Weather"]
        assert {p["interface"] for p in drafted.values()} == {"trails"}

        # The label trail drafts a Feature: the Favourite album with an album
        # from its label, found on Spotify.
        assert (feature["tool"], feature["trail"]) == ("propose_feature", "label")
        assert [
            (a["title"], a["album_id"], a["spotify_ref"]) for a in feature["albums"]
        ] == [
            ("Tidal Lamps", titles["Tidal Lamps"], None),
            ("Night Ferry", None, f"spotify:album:{spotify.sid('Night Ferry')}"),
        ]
        assert feature["reason"] == (
            "A Harbour Sound block: Tidal Lamps, which you marked Favourite on "
            f"{marked}, with Night Ferry (2020) from the same label in the same years."
        )
        # The player trail drafts a Pick from the Library, never played.
        assert (brass["tool"], brass["trail"], brass["album_id"]) == (
            "propose_pick",
            "player",
            titles["Brass Weather"],
        )
        assert brass["reason"] == (
            "Led by Ode Kettle, who played bass guitar on Tidal Lamps, "
            f"which you marked Favourite on {marked}."
        )

        # Following again never drafts an album already proposed: the player
        # trail moves on to Ode Kettle's next album.
        await h.call("POST", "/trails", status=202)
        desk = await h.run_jobs()
        assert desk["trails"]["counts"] == {"followed": 1, "drafted": 1}
        assert sorted(p["title"] for p in desk["proposals"]) == [
            "Brass Weather",
            feature_title,
            "Saltmarsh",
        ]

        # Applying the Feature imports Night Ferry and puts both albums on the
        # lineup together under the Feature's title.
        await h.call(
            "POST", "/spin-session/entries", json={"album_id": titles["Low Orbit"]}
        )
        desk = await h.call("POST", f"/producer/proposals/{feature['id']}/apply")
        lineup = desk["spin_sessions"][-1]["entries"]
        named = {a["id"]: a["title"] for a in desk["albums"].values()}
        assert [(named[e["album_id"]], e["feature"]) for e in lineup] == [
            ("Low Orbit", None),
            ("Tidal Lamps", feature_title),
            ("Night Ferry", feature_title),
        ]
        # Moving Low Orbit down past the Feature moves past both its albums.
        await h.call(
            "POST",
            "/spin-session/move",
            json={"album_id": titles["Low Orbit"], "to": 1},
        )
        desk = await h.call("GET", "/desk")
        assert [named[e["album_id"]] for e in desk["spin_sessions"][-1]["entries"]] == [
            "Tidal Lamps",
            "Night Ferry",
            "Low Orbit",
        ]
        # Removing one album leaves no Feature behind.
        desk = await h.call("DELETE", f"/spin-session/entries/{titles['Tidal Lamps']}")
        assert [e["feature"] for e in desk["spin_sessions"][-1]["entries"]] == [
            None,
            None,
        ]

        # The owner dismisses a Pick; the other stays proposed.
        await h.call("POST", f"/producer/proposals/{brass['id']}/dismiss")
        left = (await h.call("GET", "/desk"))["proposals"]
        assert [p["title"] for p in left] == ["Saltmarsh"]

    run(scenario)


def test_trails_without_favourite_albums_draft_nothing():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("POST", "/trails", status=202)
        desk = await h.run_jobs()
        assert desk["trails"]["state"] == "succeeded"
        assert desk["trails"]["counts"] == {}
        assert desk["proposals"] == []
        assert h.sources.user_agents == []

    run(scenario)
