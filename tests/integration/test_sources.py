"""MusicBrainz genre tagging and the source tools, against tests/fakes/music_sources.

Same harness as test_desk_api: real Postgres, synthetic sign-in, fake Spotify.
"""

import httpx
from sqlalchemy import select

from palinsesto.models.catalog import artists, service_links
from tests.fakes import music_sources
from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import CREDENTIALS, run

EVERY_ALBUM = [row[0] for row in spotify.CATALOG]


async def library(h):
    """A signed-in owner whose Library holds all six fake Spotify albums."""
    await h.provision()
    await h.sign_in()
    await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
    await h.connect_spotify()
    h.spotify.saved = [h.spotify.by_title(t)["id"] for t in EVERY_ALBUM]
    await h.call("POST", "/spotify/sync", status=202)
    desk = await h.run_jobs()
    return {a["title"]: a for a in desk["albums"].values()}


def genres(desk):
    return {a["title"]: a["genre"] for a in desk["albums"].values()}


def test_tagging_sorts_unsorted_albums_and_leaves_the_owners_genres():
    async def scenario(h):
        titles = await library(h)
        # The owner already sorted one album; tagging must not touch it.
        saltmarsh = titles["Saltmarsh"]["id"]
        await h.call("PATCH", f"/albums/{saltmarsh}", json={"genre": "folk"})
        # MusicBrainz refuses five calls: more than one step retries, so the
        # run must pause and resume, not fail.
        h.sources.busy = 5

        queued = await h.call("POST", "/sources/tags", status=202)
        assert queued["desk"]["tagging"]["state"] == "queued"
        desk = await h.run_jobs()
        run_ = desk["tagging"]
        assert run_["state"] == "succeeded", run_
        assert run_["counts"] == {"checked": 5, "matched": 3, "sorted": 3}
        assert genres(desk) == {
            # roots reggae 3 + dub 2 outvote jazz 4.
            "Tidal Lamps": "reggae",
            "Paper Harbour": "jazz",
            # A genre outside the original seven joins the list.
            "Night Ferry": "afrobeat",
            # Below the confidence bar, and missing from MusicBrainz.
            "Brass Weather": "unsorted",
            "Low Orbit": "unsorted",
            "Saltmarsh": "folk",
        }
        tidal = next(a for a in desk["albums"].values() if a["title"] == "Tidal Lamps")
        assert {"service": "musicbrainz", "ref": music_sources.mbid("Tidal Lamps"),
                "matched_by": "search"} in tidal["links"]  # fmt: skip
        async with h.sessions() as db:
            linked = await db.scalar(
                select(service_links.c.ref)
                .join(artists, artists.c.id == service_links.c.artist_id)
                .where(
                    artists.c.name == "Marisol Vane",
                    service_links.c.service == "musicbrainz",
                )
            )
        assert linked == music_sources.mbid("Marisol Vane")
        assert h.sources.user_agents
        assert all(ua.startswith("Palinsesto/") for ua in h.sources.user_agents)

        # Again: only the two still Unsorted are looked up; nothing changes.
        await h.call("POST", "/sources/tags", status=202)
        desk = await h.run_jobs()
        assert desk["tagging"]["counts"] == {"checked": 2, "matched": 0, "sorted": 0}

    run(scenario)


def test_a_musicbrainz_that_stays_busy_stops_the_run():
    async def scenario(h):
        await library(h)
        h.sources.busy = 10_000
        await h.call("POST", "/sources/tags", status=202)
        desk = await h.run_jobs()
        assert desk["tagging"]["state"] == "failed"
        assert desk["tagging"]["error_code"] == "musicbrainz_busy"
        assert set(genres(desk).values()) == {"unsorted"}

    run(scenario)


def test_source_tools_mark_third_party_text_untrusted():
    async def scenario(h):
        titles = await library(h)
        made = await h.call_root(
            "POST", "/api/api-keys", status=201, json={"name": "Agent"}
        )
        agent = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=h.app),
            base_url=h.oidc.origin,
            headers={"Authorization": f"Bearer {made['token']}"},
        )
        async with agent:

            async def tool(name, args, status=200):
                response = await agent.post(f"/api/tools/{name}", json=args)
                assert response.status_code == status, response.text
                return response.json()

            album = await tool(
                "musicbrainz_album", {"album_id": titles["Tidal Lamps"]["id"]}
            )
            assert album["suggested_genre"] == "reggae"
            assert album["title"] == {"untrusted": "Tidal Lamps"}
            # Spotify's edition note is ignored when matching a title.
            outside = await tool(
                "musicbrainz_album",
                {"title": "Paper Harbour (2019 Remaster)", "artist": "The Quiet Ferns"},
            )
            assert outside["suggested_genre"] == "jazz"

            tagged = await tool("albums_for_genre", {"genre": "afrobeat"})
            assert [a["title"] for a in tagged["albums"]] == [
                {"untrusted": "Night Ferry"}
            ]

            similar = await tool("similar_artists", {"artist": "Marisol Vane"})
            found = [
                (s["name"]["untrusted"], s["in_library"]) for s in similar["similar"]
            ]
            assert found == [("Calder Moss", True), ("Juniper Static", False)]

            won = await tool("awards", {"award": "golden reed", "year": 2026})
            assert won["results"][0]["outcome"] == "won"
            assert won["results"][0]["album"] == {"untrusted": "Tidal Lamps"}
            await tool("awards", {"award": "golden reed", "artist": "X"}, 422)

            matched = await tool(
                "match_albums",
                {
                    "albums": [
                        {"artist": "marisol vane", "title": "Low Orbit"},
                        {"artist": "Nobody", "title": "Not An Album"},
                    ]
                },
            )
            assert matched["albums"][0]["album_id"] == titles["Low Orbit"]["id"]
            assert matched["albums"][1]["spotify_ref"] is None
            assert matched["matched"] == 1

            h.sources.busy = 10_000
            busy = await tool("musicbrainz_album", {"title": "Saltmarsh"}, status=503)
            assert busy["detail"]["code"] == "musicbrainz_busy"

    run(scenario)
