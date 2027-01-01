"""Discover, against tests/fakes/music_sources, fake Spotify and the stub model.

Tidal Lamps (Marisol Vane) has five stars. The stub model's web search finds
Night Ferry (Calder Moss, not in the Library) and Glass Choir, which no
database knows. ListenBrainz hears Juniper Static alongside Marisol Vane;
Juniper Static has an old album and a new one.
"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import event, insert, select, update

from palinsesto.models.accounts import workspaces
from palinsesto.models.connections import connections
from palinsesto.models.library import album_artists, albums, artists
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.routers.schedules import schedules_for
from tests.fakes import music_sources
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
            f"whose album you gave 5 stars on {marked}."
        )
        assert bloom["source"] == "ListenBrainz"
        # MusicBrainz links both to Spotify, so each card plays a clip.
        assert ferry["spotify_ref"] == f"spotify:album:{spotify.sid('Night Ferry')}"

        # Interested: Night Ferry joins the Library and the Picks lane with the
        # card's reason, built from MusicBrainz, and goes Up next, linked to the
        # Spotify album its card plays. Spotify is down, and is not asked.
        h.spotify.allowlisted = False
        desk = await h.call(
            "POST", f"/discover/{ferry['id']}", json={"decision": "interested"}
        )
        h.spotify.allowlisted = True
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert (album["genre"], album["released"]) == ("afrobeat", recent)
        assert [link["service"] for link in album["links"]] == [
            "musicbrainz",
            "spotify",
        ]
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

        # The next batch has nothing to link, and never brings back an album
        # already shown or a passed artist.
        await h.call("POST", "/discover", status=202)
        desk = await h.run_jobs()
        again = await h.call("GET", "/discover")
        assert again["waiting"] == []
        assert again["run"]["counts"] == {"searched": 1, "dropped": 2}
        album = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        ref = f"spotify:album:{spotify.sid('Night Ferry')}"
        assert {"service": "spotify", "ref": ref, "matched_by": "search"} in album[
            "links"
        ]

    run(scenario)


def test_the_discover_schedule_starts_a_batch_and_the_desk_counts_it():
    async def scenario(h):
        await favourite_session(h)
        recent = (date.today() - timedelta(days=30)).isoformat()
        h.sources.released["Night Ferry"] = recent
        scheduler = schedules_for(h.app)
        listed = await h.call("GET", "/schedules")
        default = next(s for s in listed["schedules"] if s["kind"] == "discover")
        assert (default["enabled"], default["days"], default["time"]) == (
            False,
            [3],
            "20:00",
        )
        # A Thursday at least a week ahead, 8:05 p.m. in New York.
        today = datetime.now(UTC).date()
        thursday = today + timedelta(days=(3 - today.weekday()) % 7 + 7)
        due = datetime(thursday.year, thursday.month, thursday.day, 20, 5)
        due = due.replace(tzinfo=ZoneInfo("America/New_York"))
        try:
            await h.call(
                "PUT",
                "/schedules/discover",
                json={"enabled": True, "days": [3], "time": "20:00"},
            )
            assert await scheduler.tick(due - timedelta(minutes=10)) == 0
            assert await scheduler.tick(due) == 1
            assert await scheduler.tick(due + timedelta(minutes=5)) == 0
            desk = await h.run_jobs()
            found = await h.call("GET", "/discover")
            assert found["run"]["state"] == "succeeded", found["run"]
            assert desk["discover_waiting"] == len(found["waiting"]) > 0
            # Not for me leaves the count one lower; the cards still waiting stay.
            card = found["waiting"][0]
            await h.call("POST", f"/discover/{card['id']}", json={"decision": "passed"})
            desk = await h.call("GET", "/desk")
            assert desk["discover_waiting"] == len(found["waiting"]) - 1
        finally:
            await h.call(
                "PUT",
                "/schedules/discover",
                json={"enabled": False, "days": [3], "time": "20:00"},
            )

    run(scenario)


def test_discover_never_shows_a_blocked_artist(monkeypatch):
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
        await h.call("POST", "/spin-session/entries", json={"album_id": ferry})
        await h.call("POST", "/spin-session/next")
        artist = desk["albums"][ferry]["artist_ids"][0]
        await h.call("PUT", f"/artists/{artist}/mark", json={"mark": "blocked"})
        # The web search finds a new album by Calder Moss, whom the owner
        # blocked.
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

        # Interested links Spotify from the card and puts the album Up next, until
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


def test_interested_links_spotify_from_the_card_without_asking_spotify():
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

        # Spotify asked everyone to wait: Interested still links the album,
        # from the card MusicBrainz linked, and asks Spotify nothing.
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
        assert ferry["spotify_ref"] in {x["ref"] for x in album["links"]}

    run(scenario)


async def grow(h, sessions: int, per_session: int) -> None:
    """Synthetic history: closed sessions of albums by artists of their own."""
    async with h.sessions() as db, db.begin():
        ws = await db.scalar(
            select(workspaces.c.id).where(workspaces.c.uuid == h.workspace)
        )
        for k in range(sessions):
            session_id = await db.scalar(
                insert(spin_sessions)
                .values(
                    workspace_id=ws,
                    starts_on=date(2001, 1, 1) + timedelta(weeks=k),
                    closed_at=datetime.now(UTC),
                )
                .returning(spin_sessions.c.id)
            )
            for p in range(per_session):
                artist = await db.scalar(
                    insert(artists)
                    .values(workspace_id=ws, name=f"Synthetic {k}-{p}")
                    .returning(artists.c.id)
                )
                album = await db.scalar(
                    insert(albums)
                    .values(
                        workspace_id=ws,
                        title=f"Album {k}-{p}",
                        released=date(2001, 1, 1),
                        tracks=8,
                        seconds=2400,
                        genre="jazz",
                    )
                    .returning(albums.c.id)
                )
                await db.execute(
                    insert(album_artists).values(
                        album_id=album, artist_id=artist, position=0
                    )
                )
                await db.execute(
                    insert(spin_entries).values(
                        session_id=session_id,
                        album_id=album,
                        position=p,
                        lane="manual",
                        reason="Added by hand.",
                        stars=4,
                    )
                )


def test_a_batch_reads_the_same_however_long_the_history(monkeypatch):
    """Each lead is checked with a few small reads, never the whole desk, and
    MusicBrainz is asked nothing about a lead named twice or an album
    Discover has already shown."""
    from palinsesto.services import stub_model

    found = {}
    night_ferry, glass_choir = stub_model.DISCOVER_LEADS
    # Night Ferry twice, as a model sometimes repeats itself, and an album
    # already in the Library.
    harbour = {**night_ferry, "artist": "The Quiet Ferns", "title": "Paper Harbour"}
    monkeypatch.setattr(
        stub_model, "DISCOVER_LEADS", [night_ferry, glass_choir, night_ferry, harbour]
    )

    def batch(name, sessions):
        async def scenario(h):
            await favourite_session(h)
            await grow(h, sessions, 6)
            recent = (date.today() - timedelta(days=30)).isoformat()
            h.sources.released |= {"Night Ferry": recent, "Paper Harbour": recent}
            h.sources.extra.append(
                ("Static Bloom", ["Juniper Static"], 100, [("ambient", 3)])
            )
            h.sources.released["Static Bloom"] = recent
            statements = 0

            def count(*_):
                nonlocal statements
                statements += 1

            costs = []
            for _ in range(2):
                await h.call("POST", "/discover", status=202)
                h.sources.paths.clear()
                statements = 0
                event.listen(h.engine.sync_engine, "before_cursor_execute", count)
                await h.run_jobs()
                event.remove(h.engine.sync_engine, "before_cursor_execute", count)
                costs.append(
                    (
                        statements,
                        h.sources.paths.count("/ws/2/release-group/"),
                        [
                            x
                            for x in h.sources.paths
                            if x.startswith("/ws/2/release-group/")
                            and x != "/ws/2/release-group/"
                        ],
                    )
                )
            found[name] = costs
            waiting = (await h.call("GET", "/discover"))["waiting"]
            assert [c["title"] for c in waiting] == ["Night Ferry", "Static Bloom"]

        return scenario

    run(batch("short", 1))
    run(batch("long", 25))
    assert found["short"] == found["long"]
    (first, searches, fetched), (again, searched_again, fetched_again) = found["long"]
    # Three searches for three different leads; each new album fetched once.
    assert searches == 3 and len(fetched) == len(set(fetched)) == 3, found
    # The next batch: Night Ferry's artist already has a card waiting, so it is
    # never searched. The Library's Paper Harbour has no MusicBrainz link, so
    # only its title rules it out.
    harbour_group = f"/ws/2/release-group/{music_sources.mbid('Paper Harbour')}"
    assert (searched_again, fetched_again) == (2, [harbour_group]), found
    # Two albums wait, short of 12, so each batch looks once more for
    # ListenBrainz neighbours before it stops. The Fresh Releases step reads
    # the owner's taste once more and finds its seeds' MusicBrainz IDs.
    assert (first, again) == (147, 125), found


def test_discover_shows_only_albums_with_a_player_and_keeps_looking(monkeypatch):
    """An album MusicBrainz does not link to Spotify never shows or counts,
    and the batch goes back for more neighbours to fill the queue."""
    from palinsesto.services import discover

    monkeypatch.setattr(discover, "NEIGHBOURS", 1)
    monkeypatch.setitem(
        music_sources.SIMILAR,
        "Marisol Vane",
        [("Calder Moss", 4200), ("Juniper Static", 3100), ("Wren Ashby", 2000)],
    )

    async def scenario(h):
        await favourite_session(h)
        recent = (date.today() - timedelta(days=30)).isoformat()
        h.sources.released["Night Ferry"] = recent
        h.sources.extra += [
            ("Static Bloom", ["Juniper Static"], 100, [("ambient", 3)]),
            ("Kettle Songs", ["Wren Ashby"], 100, [("folk", 3)]),
        ]
        h.sources.released |= {"Static Bloom": recent, "Kettle Songs": recent}
        h.sources.unlinked.add("Static Bloom")

        # The first pass finds Static Bloom, which has no player; the second
        # finds Kettle Songs.
        await h.call("POST", "/discover", status=202)
        desk = await h.run_jobs()
        found = await h.call("GET", "/discover")
        assert found["run"]["state"] == "succeeded", found["run"]
        titles = [c["title"] for c in found["waiting"]]
        assert titles == ["Night Ferry", "Kettle Songs"]
        assert desk["discover_waiting"] == 2
        assert found["run"]["counts"]["found"] == 2

        # The next batch skips Static Bloom without asking MusicBrainz again.
        h.sources.paths.clear()
        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        bloom = music_sources.mbid("Static Bloom")
        assert not any(bloom in p for p in h.sources.paths)
        again = (await h.call("GET", "/discover"))["waiting"]
        assert [c["title"] for c in again] == titles

    run(scenario)


def test_discover_fills_your_artists_and_new_artists_with_one_card_per_seed(
    monkeypatch,
):
    """Fresh Releases gives two sections. Your artists: Marisol Vane, in the
    Library with five stars, has a new album. New artists: two neighbours of
    Marisol Vane have new albums, but only one card may come from her, and the
    next batch adds none from her while that card waits. An album by an
    artist near no starred artist stays out."""
    monkeypatch.setitem(
        music_sources.SIMILAR,
        "Marisol Vane",
        [("Juniper Static", 3100), ("Wren Ashby", 2000)],
    )

    async def scenario(h):
        _, marked = await favourite_session(h)
        h.sources.extra += [
            ("Quiet Static", ["Juniper Static"], 100, [("ambient", 3)]),
            ("Kettle Songs", ["Wren Ashby"], 100, [("folk", 3)]),
            ("Lamps Again", ["Marisol Vane"], 100, [("roots reggae", 3)]),
            ("Far Field", ["Una Distant"], 100, [("folk", 3)]),
        ]
        recent = (date.today() - timedelta(days=20)).isoformat()
        h.sources.released |= dict.fromkeys(
            ["Quiet Static", "Kettle Songs", "Lamps Again", "Far Field"], recent
        )
        h.sources.fresh = ["Quiet Static", "Kettle Songs", "Lamps Again", "Far Field"]

        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        found = await h.call("GET", "/discover")
        assert found["run"]["state"] == "succeeded", found["run"]
        sections = {c["title"]: c["section"] for c in found["waiting"]}
        assert sections.pop("Lamps Again") == "your_artists", found["waiting"]
        assert list(sections.values()) == ["new_artists"], found["waiting"]
        assert set(sections) < {"Quiet Static", "Kettle Songs"}
        cards = {c["title"]: c for c in found["waiting"]}
        assert cards["Lamps Again"]["reason"] == (
            f"New from Marisol Vane, whose album you gave 5 stars on {marked}."
        )
        (new,) = sections
        group = music_sources.mbid(new)
        assert cards[new]["source_url"] == f"https://listenbrainz.org/album/{group}/"
        assert cards[new]["reason"].endswith(
            f"alongside Marisol Vane, whose album you gave 5 stars on {marked}."
        )
        assert "/1/explore/fresh-releases/" in h.sources.paths

        await h.call("POST", "/discover", status=202)
        await h.run_jobs()
        again = await h.call("GET", "/discover")
        assert [c["title"] for c in again["waiting"]] == list(cards)

    run(scenario)
