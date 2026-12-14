"""Trails from Heavy rotation, against tests/fakes/music_sources and fake Spotify.

Tidal Lamps (Marisol Vane, 2020 on MusicBrainz) is marked Heavy. On the fake
MusicBrainz it shares the Harbour Sound label with Night Ferry, which is on
Spotify but not in the Library, and Ode Kettle plays bass on it and leads
Brass Weather, which is in the Library and never logged.
"""

from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import CREDENTIALS, run

IN_LIBRARY = ["Tidal Lamps", "Low Orbit", "Paper Harbour", "Saltmarsh", "Brass Weather"]


async def heavy_week(h):
    await h.provision()
    await h.sign_in()
    await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
    await h.connect_spotify()
    h.spotify.saved = [h.spotify.by_title(t)["id"] for t in IN_LIBRARY]
    await h.call("POST", "/spotify/sync", status=202)
    desk = await h.run_jobs()
    titles = {a["title"]: a["id"] for a in desk["albums"].values()}
    week = desk["current_week_id"]
    await h.call("POST", "/log/entries", json={"album_id": titles["Tidal Lamps"]})
    await h.call("POST", "/log/close")
    desk = await h.call(
        "PATCH",
        f"/weeks/{week}/entries/{titles['Tidal Lamps']}",
        json={"verdict": "heavy"},
    )
    return titles, desk["week_numbers"][week]


def test_trails_draft_sourced_picks_once_and_the_owner_applies_them():
    async def scenario(h):
        titles, number = await heavy_week(h)

        queued = await h.call("POST", "/trails", status=202)
        assert queued["desk"]["trails"]["state"] == "queued"
        desk = await h.run_jobs()
        assert desk["trails"]["state"] == "succeeded", desk["trails"]
        assert desk["trails"]["counts"] == {"followed": 1, "drafted": 2}
        drafted = {p["title"]: p for p in desk["proposals"]}
        assert set(drafted) == {"Night Ferry", "Brass Weather"}
        ferry, brass = drafted["Night Ferry"], drafted["Brass Weather"]
        assert {p["interface"] for p in drafted.values()} == {"trails"}

        # The label trail found an album outside the Library, on Spotify.
        assert (ferry["trail"], ferry["album_id"]) == ("label", None)
        assert ferry["spotify_ref"] == f"spotify:album:{spotify.sid('Night Ferry')}"
        assert ferry["reason"] == (
            "Harbour Sound, 2020: the same label and year as Tidal Lamps, "
            f"which you marked Heavy in week {number}."
        )
        # The player trail found a Library album never logged.
        assert (brass["trail"], brass["album_id"]) == (
            "player",
            titles["Brass Weather"],
        )
        assert brass["reason"] == (
            "Led by Ode Kettle, who played bass guitar on Tidal Lamps, "
            f"which you marked Heavy in week {number}."
        )

        # Following again never drafts an album already proposed: the player
        # trail moves on to Ode Kettle's next album.
        await h.call("POST", "/trails", status=202)
        desk = await h.run_jobs()
        assert desk["trails"]["counts"] == {"followed": 1, "drafted": 1}
        assert sorted(p["title"] for p in desk["proposals"]) == [
            "Brass Weather",
            "Night Ferry",
            "Saltmarsh",
        ]

        # The owner applies one, which imports it into the Picks lane with
        # its sourced reason, and dismisses the other.
        desk = await h.call("POST", f"/producer/proposals/{ferry['id']}/apply")
        assert "Night Ferry" not in {p["title"] for p in desk["proposals"]}
        night = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        pick = next(c for c in desk["candidates"] if c["album_id"] == night["id"])
        assert (pick["lane"], pick["reason"]) == ("pick", ferry["reason"])
        await h.call("POST", f"/producer/proposals/{brass['id']}/dismiss")
        left = (await h.call("GET", "/desk"))["proposals"]
        assert [p["title"] for p in left] == ["Saltmarsh"]

    run(scenario)


def test_trails_without_heavy_albums_draft_nothing():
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
