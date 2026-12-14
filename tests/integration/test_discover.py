"""Discover, against tests/fakes/music_sources, fake Spotify and the stub model.

Tidal Lamps (Marisol Vane) is marked Heavy. The stub model's web search finds
Night Ferry (Calder Moss, not in the Library) and Glass Choir, which no
database knows. ListenBrainz hears Juniper Static alongside Marisol Vane;
Juniper Static has an old album and a new one.
"""

from datetime import date, timedelta

from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import CREDENTIALS, run
from tests.integration.test_trails import heavy_week


def test_discover_finds_new_albums_and_marks_feed_picks_and_later_batches():
    async def scenario(h):
        titles, number = await heavy_week(h)
        recent = (date.today() - timedelta(days=30)).isoformat()
        h.sources.released["Night Ferry"] = recent
        h.sources.extra += [
            ("Static Bloom", ["Juniper Static"], 100, [("ambient", 3)]),
            ("Old Static", ["Juniper Static"], 100, [("ambient", 3)]),
        ]
        h.sources.released["Static Bloom"] = recent

        assert (await h.call("GET", "/discover"))["waiting"] == []
        queued = await h.call("POST", "/discover", status=202)
        assert queued["run"]["state"] == "queued"
        await h.run_jobs()
        found = await h.call("GET", "/discover")
        assert found["run"]["state"] == "succeeded", found["run"]
        assert found["run"]["counts"] == {"searched": 1, "found": 2, "dropped": 1}
        # The stub reports no cost, so the estimate stands.
        assert found["batch_usd"] == 0.05
        cards = {c["title"]: c for c in found["waiting"]}
        assert list(cards) == ["Night Ferry", "Static Bloom"]
        ferry, bloom = cards["Night Ferry"], cards["Static Bloom"]
        assert (ferry["artists"], ferry["genre"], ferry["minutes"]) == (
            ["Calder Moss"],
            "afrobeat",
            40,
        )
        assert (ferry["source"], ferry["source_url"]) == (
            "The Test Review",
            "https://reviews.example.test/night-ferry",
        )
        assert bloom["reason"] == (
            "ListenBrainz listeners play Juniper Static alongside Marisol Vane, "
            f"whom you marked Heavy in week {number}."
        )
        assert bloom["source"] == "ListenBrainz"

        # Interested: Night Ferry joins the Library and the Picks lane with the
        # card's reason, built from MusicBrainz alone.
        desk = await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert (album["genre"], album["released"]) == ("afrobeat", recent)
        assert [link["service"] for link in album["links"]] == ["musicbrainz"]
        pick = next(c for c in desk["candidates"] if c["album_id"] == album["id"])
        assert (pick["lane"], pick["reason"]) == ("pick", ferry["reason"])
        await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "passed"}, status=409
        )

        # Undo takes the Pick and the album back out.
        desk = await h.call("POST", f"/discover/{ferry['id']}/undo")
        assert "Night Ferry" not in {a["title"] for a in desk["albums"].values()}
        assert all(c["lane"] != "pick" for c in desk["candidates"])
        assert len((await h.call("GET", "/discover"))["waiting"]) == 2

        await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        passed = await h.call(
            "POST", f"/discover/{bloom['id']}", json={"decision": "passed"}
        )
        assert passed["state"] == "passed"

        # The next batch links the Interested album to Spotify, and never
        # brings back an album already shown or a passed artist.
        await h.call("POST", "/discover", status=202)
        desk = await h.run_jobs()
        again = await h.call("GET", "/discover")
        assert again["waiting"] == []
        assert again["run"]["counts"] == {"linked": 1, "searched": 1, "dropped": 2}
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        ref = f"spotify:album:{spotify.sid('Night Ferry')}"
        assert {"service": "spotify", "ref": ref, "matched_by": "search"} in album[
            "links"
        ]

    run(scenario)


def test_discover_never_shows_an_artist_marked_pulled(monkeypatch):
    async def scenario(h):
        from palinsesto.services import stub_model

        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [h.spotify.by_title("Night Ferry")["id"]]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ferry = next(a["id"] for a in desk["albums"].values())
        week = desk["current_week_id"]
        await h.call("POST", "/log/entries", json={"album_id": ferry})
        await h.call("POST", "/log/close")
        await h.call(
            "PATCH", f"/weeks/{week}/entries/{ferry}", json={"verdict": "pulled"}
        )
        # The web search finds a new album by Calder Moss, whom the owner pulled.
        h.sources.extra.append(("Ferry Lights", ["Calder Moss"], 100, []))
        h.sources.released["Ferry Lights"] = (
            date.today() - timedelta(days=30)
        ).isoformat()
        lead = {**stub_model.DISCOVER_LEADS[0], "title": "Ferry Lights"}
        monkeypatch.setattr(stub_model, "DISCOVER_LEADS", [lead])

        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        found = await h.call("GET", "/discover")
        assert found["waiting"] == []
        assert found["run"]["counts"] == {"searched": 1, "dropped": 1}

    run(scenario)
