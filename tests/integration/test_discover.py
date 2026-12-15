"""Discover, against tests/fakes/music_sources, fake Spotify and the stub model.

Tidal Lamps (Marisol Vane) is marked Favourite. The stub model's web search finds
Night Ferry (Calder Moss, not in the Library) and Glass Choir, which no
database knows. ListenBrainz hears Juniper Static alongside Marisol Vane;
Juniper Static has an old album and a new one.
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import update

from palinsesto.models.connections import connections
from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import CREDENTIALS, run
from tests.integration.test_trails import favourite_session


def test_discover_finds_new_albums_and_marks_feed_picks_and_later_batches():
    async def scenario(h):
        titles, marked = await favourite_session(h)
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
        assert "batch_usd" not in found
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
            f"whom you marked Favourite on {marked}."
        )
        assert bloom["source"] == "ListenBrainz"

        # Interested: Night Ferry joins the Library and the Picks lane with the
        # card's reason, built from MusicBrainz, and goes Up next. Spotify is
        # down, so the album waits for a later batch to link it.
        h.spotify.allowlisted = False
        desk = await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        h.spotify.allowlisted = True
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert (album["genre"], album["released"]) == ("afrobeat", recent)
        assert [link["service"] for link in album["links"]] == ["musicbrainz"]
        pick = next(c for c in desk["candidates"] if c["album_id"] == album["id"])
        assert (pick["lane"], pick["reason"]) == ("pick", ferry["reason"])
        assert desk["up_next"] == [album["id"]]
        await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "passed"}, status=409
        )

        # Undo takes the Pick, Up next and the album back out.
        desk = await h.call("POST", f"/discover/{ferry['id']}/undo")
        assert "Night Ferry" not in {a["title"] for a in desk["albums"].values()}
        assert all(c["lane"] != "pick" for c in desk["candidates"])
        assert desk["up_next"] == []
        assert len((await h.call("GET", "/discover"))["waiting"]) == 2

        h.spotify.allowlisted = False
        await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        h.spotify.allowlisted = True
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


def test_discover_never_shows_an_artist_marked_not_for_me(monkeypatch):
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
        session_id = desk["open_spin_session_id"]
        await h.call("POST", "/spin-session/entries", json={"album_id": ferry})
        await h.call("POST", "/spin-session/next")
        await h.call(
            "PATCH",
            f"/spin-sessions/{session_id}/entries/{ferry}",
            json={"verdict": "not_for_me"},
        )
        # The web search finds a new album by Calder Moss, whom the owner
        # marked Not for me.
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


def test_discover_follows_the_ask_and_queues_interested_albums_up_next(monkeypatch):
    """The ask names the 90s and Ode Kettle: the web lead from 1994 shows and
    the new Night Ferry doesn't, and ListenBrainz starts from Ode Kettle and
    takes Juniper Static's album from the 90s, not its new one."""

    async def scenario(h):
        from palinsesto.services import stub_model
        from tests.fakes import music_sources

        await favourite_session(h)
        h.sources.released["Night Ferry"] = (
            date.today() - timedelta(days=30)
        ).isoformat()
        h.sources.extra += [
            ("Old Ferry", ["Calder Moss"], 100, [("afrobeat", 2)]),
            ("Static Nineties", ["Juniper Static"], 100, [("ambient", 3)]),
            ("Static Bloom", ["Juniper Static"], 100, [("ambient", 3)]),
        ]
        h.sources.released |= {
            "Old Ferry": "1994-05-01",
            "Static Nineties": "1996-03-01",
            "Static Bloom": (date.today() - timedelta(days=30)).isoformat(),
        }
        old = ("Old Ferry", ["Calder Moss"], "1994-05-01", [600] * 4, "000000000901")
        h.spotify.albums[spotify.sid("Old Ferry")] = spotify.album_object(*old)
        lead = {**stub_model.DISCOVER_LEADS[0], "title": "Old Ferry", "year": 1994}
        monkeypatch.setattr(
            stub_model, "DISCOVER_LEADS", [stub_model.DISCOVER_LEADS[0], lead]
        )
        monkeypatch.setattr(
            stub_model,
            "DISCOVER_ASKED",
            {"from_year": 1990, "to_year": 1999, "seed_artists": ["Ode Kettle"]},
        )
        monkeypatch.setitem(
            music_sources.SIMILAR, "Ode Kettle", [("Juniper Static", 3000)]
        )

        saved = await h.call(
            "PUT", "/discover/guidance", json={"guidance": "  Afrobeat\n from the 90s "}
        )
        assert saved["guidance"] == "Afrobeat from the 90s"
        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        found = await h.call("GET", "/discover")
        cards = {c["title"]: c for c in found["waiting"]}
        assert list(cards) == ["Old Ferry", "Static Nineties"], found["run"]
        assert cards["Static Nineties"]["reason"] == (
            "ListenBrainz listeners play Juniper Static alongside Ode Kettle."
        )

        # Interested links Spotify at once and puts the album Up next, until
        # it is on a lineup; taken off that lineup, it comes back.
        desk = await h.call(
            "POST",
            f"/discover/{cards['Old Ferry']['id']}",
            json={"decision": "interested"},
        )
        album = next(a for a in desk["albums"].values() if a["title"] == "Old Ferry")
        assert "spotify" in {link["service"] for link in album["links"]}
        assert desk["up_next"] == [album["id"]]
        lineup = "/spin-session/lineup"
        desk = await h.call("PUT", lineup, json={"album_ids": [album["id"]]})
        assert desk["up_next"] == []
        desk = await h.call("PUT", lineup, json={"album_ids": []})
        assert desk["up_next"] == [album["id"]]
        desk = await h.call("DELETE", f"/discover/up-next/{album['id']}")
        assert desk["up_next"] == []
        assert any(c["album_id"] == album["id"] for c in desk["candidates"])

    run(scenario)


def test_interested_waits_out_a_spotify_block_and_the_next_sync_links_it():
    async def scenario(h):
        await favourite_session(h)
        h.sources.released["Night Ferry"] = (
            date.today() - timedelta(days=30)
        ).isoformat()
        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        ferry = next(
            c
            for c in (await h.call("GET", "/discover"))["waiting"]
            if c["title"] == "Night Ferry"
        )

        # Spotify asked everyone to wait, before a deploy: the stored wait
        # holds, and Interested asks Spotify nothing.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections).values(
                    blocked_until=datetime.now(UTC) + timedelta(hours=1)
                )
            )
        h.spotify.calls.clear()
        desk = await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        assert not h.spotify.calls
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert [link["service"] for link in album["links"]] == ["musicbrainz"]

        # Once the wait is over, the next library sync links it.
        await h.unblock_spotify()
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        assert desk["sync"]["counts"]["interested_linked"] == 1, desk["sync"]
        ref = f"spotify:album:{spotify.sid('Night Ferry')}"
        assert ref in {x["ref"] for x in desk["albums"][album["id"]]["links"]}

    run(scenario)
