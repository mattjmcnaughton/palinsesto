"""Sign-in, the desk API and the Spotify connection on real Postgres.

Auth0 is the synthetic OIDC fixture and Spotify is tests/fakes/spotify_server.py,
both in process. Needs PALINSESTO_TEST_DATABASE_URL pointing at a migrated,
disposable database whose name contains "test".
"""

import asyncio
import os
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from cryptography.fernet import Fernet
from PIL import Image
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from palinsesto.app import create_app
from palinsesto.config import Settings, settings
from palinsesto.db import get_session
from palinsesto.domains import spotify_budget as budget
from palinsesto.integrations import spotify as spotify_client
from palinsesto.integrations.spotify import SCOPES, SpotifyError
from palinsesto.models.accounts import workspaces
from palinsesto.models.connections import connections
from palinsesto.models.jobs import runs as job_runs
from palinsesto.models.library import albums
from palinsesto.models.maestro import proposals
from palinsesto.models.spin_sessions import spin_entries
from palinsesto.oidc import OIDCProvider
from palinsesto.repositories import jobs
from palinsesto.routers.discover import discover_for
from palinsesto.routers.maestro import prep_for
from palinsesto.routers.schedules import schedules_for
from palinsesto.routers.sources import sources_for
from palinsesto.routers.spotify import connection_for
from palinsesto.routers.trails import trails_for
from palinsesto.services import access_requests as access_inbox
from palinsesto.services import profile as profile_files
from palinsesto.services.browser_auth import DEFAULT_TIME_ZONE, provision
from palinsesto.services.discover import KIND as DISCOVER_KIND
from palinsesto.services.jobs import JobRunner
from palinsesto.services.prep import PREP_KIND
from palinsesto.services.refine import KIND as REFINE_KIND
from palinsesto.services.refine import refine_for
from palinsesto.services.schedules import GENERATE_KIND, SEND_KIND
from palinsesto.services.sources import TAG_KIND, tag_step
from palinsesto.services.spotify import SYNC_KIND, Meter, spotify_turn, sync_step
from palinsesto.services.trails import KIND as TRAILS_KIND
from palinsesto.services.trails import trail_step
from tests.fakes import music_sources
from tests.fakes import spotify_server as spotify
from tests.oidc_fixture import SyntheticOIDC

URL = os.environ.get("PALINSESTO_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Requires isolated Postgres")


class Harness:
    def __init__(self):
        assert URL and "test" in URL.rsplit("/", 1)[-1]
        self.engine = create_async_engine(URL)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.oidc = SyntheticOIDC()
        # A unique issuer gives every test its own User and Workspace.
        self.oidc.issuer += "/" + uuid4().hex
        self.spotify = spotify.FakeSpotify()
        self.config = Settings(
            oidc_issuer=self.oidc.issuer,
            oidc_client_id="synthetic-client",
            oidc_client_secret="synthetic-client-secret",
            browser_origin=self.oidc.origin,
            browser_csrf_secret="synthetic-csrf-secret-at-least-32-characters",
            oidc_allowed_emails=["synthetic@example.test"],
            connection_secret_key=Fernet.generate_key().decode(),
            spotify_accounts_url=spotify.ACCOUNTS,
            spotify_api_url=spotify.API,
            producer_model="stub",
            musicbrainz_url=music_sources.MUSICBRAINZ,
            listenbrainz_url=music_sources.LISTENBRAINZ,
            listenbrainz_api_url=music_sources.LISTENBRAINZ,
            wikidata_sparql_url=music_sources.WIKIDATA_SPARQL,
            wikidata_api_url=music_sources.WIKIDATA_API,
        )
        app = self.app = create_app()
        # Each test starts with Spotify's shared gate open, with no gap for
        # the fake; the real Web API gets half a second between calls.
        spotify_client.GATE.reset(gap=0)
        app.state.auth_settings = self.config
        app.state.sessions = self.sessions
        self.spotify_transport = httpx.ASGITransport(app=self.spotify.app)
        app.state.spotify_transport = self.spotify_transport
        self.sources = music_sources.FakeSources()
        app.state.sources_transport = httpx.ASGITransport(app=self.sources.app)
        # No pause between calls to the fake; the real services get one a second.
        app.state.sources_interval = 0
        app.state.sources_busy_pause = 0
        app.state.oidc_provider = OIDCProvider(
            self.config, transport=httpx.MockTransport(self.oidc_request)
        )

        async def session_dependency():
            async with self.sessions() as db:
                yield db

        app.dependency_overrides[get_session] = session_dependency
        self.browser = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=self.oidc.origin
        )

    async def oidc_request(self, request):
        url = request.url.copy_with(path="/" + request.url.path.split("/", 2)[-1])
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.oidc.app)
        ) as client:
            return await client.request(
                request.method, url, content=request.content, headers=request.headers
            )

    async def provision(self):
        async with self.sessions() as db, db.begin():
            # Each test starts with an empty queue. The runner claims any
            # Workspace's runs, so a run another test left behind would be
            # stepped, and its statements counted, in this one.
            await db.execute(
                update(job_runs)
                .where(job_runs.c.state.in_(["queued", "running"]))
                .values(state="cancelled", claimed_at=None, finished_at=func.now())
            )
            await provision(db, self.oidc.issuer, "synthetic-user")

    async def sign_in(self):
        login = await self.browser.get("/api/auth/login")
        assert login.status_code == 302, login.text
        auth = await self.oidc_request(httpx.Request("GET", login.headers["location"]))
        done = await self.browser.get(auth.headers["location"])
        assert done.status_code == 303, done.text
        session = (await self.browser.get("/api/auth/session")).json()
        self.workspace = session["workspace"]["id"]
        self.headers = {
            "Origin": self.oidc.origin,
            "X-CSRF-Token": session["csrf_token"],
        }
        return session

    def path(self, tail):
        return f"/api/workspaces/{self.workspace}{tail}"

    async def call(self, method, tail, status=200, **kwargs):
        response = await self.browser.request(
            method, self.path(tail), headers=self.headers, **kwargs
        )
        assert response.status_code == status, response.text
        return response.json()

    async def call_root(self, method, path, status=200, **kwargs):
        response = await self.browser.request(
            method, path, headers=self.headers, **kwargs
        )
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    async def connect_spotify(self):
        """Click Connect, follow Spotify's consent, and come back to Settings."""
        start = await self.browser.get(self.path("/spotify/connect"))
        assert start.status_code == 302, start.text
        async with httpx.AsyncClient(transport=self.spotify_transport) as spotify_web:
            consent = await spotify_web.get(start.headers["location"])
        if consent.status_code != 302:
            return consent
        back = await self.browser.get(consent.headers["location"])
        assert back.status_code == 303 and back.headers["location"] == "/#/settings"
        return back

    def my_connection(self):
        """This test's Workspace's Spotify connection; the database keeps others."""
        mine = select(workspaces.c.id).where(workspaces.c.uuid == self.workspace)
        return connections.c.workspace_id == mine.scalar_subquery()

    async def unblock_spotify(self):
        """Forget Spotify's Retry-After, in memory and on the connection."""
        spotify_client.GATE.reset(gap=0)
        async with self.sessions() as db, db.begin():
            await db.execute(update(connections).values(blocked_until=None))

    async def run_jobs(self):
        """Advance queued job runs until none is left, as the lifespan runner would."""
        handlers = {
            SYNC_KIND: sync_step(
                connection_for(self.app), 0, sources_for(self.app).musicbrainz
            ),
            TAG_KIND: tag_step(sources_for(self.app)),
            TRAILS_KIND: trail_step(trails_for(self.app), 0),
            PREP_KIND: prep_for(self.app).step_handler(),
            GENERATE_KIND: schedules_for(self.app).generate_step(),
            SEND_KIND: schedules_for(self.app).send_step(),
            DISCOVER_KIND: discover_for(self.app).step_handler(),
            REFINE_KIND: refine_for(self.app).step_handler(),
        }
        runner = JobRunner(self.config, self.sessions, handlers)
        while True:
            while await runner.tick():
                await runner.registry.join()
            # A run waiting out a Retry-After is not claimable yet.
            async with self.sessions() as db:
                waiting = await db.scalar(
                    select(func.min(job_runs.c.not_before)).where(
                        job_runs.c.state == "queued",
                        job_runs.c.not_before.is_not(None),
                    )
                )
            if waiting is None:
                break
            await asyncio.sleep(0.2)
        return await self.call("GET", "/desk")

    async def close(self):
        await self.browser.aclose()
        await self.engine.dispose()


def run(scenario):
    async def wrapped():
        h = Harness()
        try:
            await scenario(h)
        finally:
            await h.close()

    asyncio.run(wrapped())


CREDENTIALS = {"client_id": spotify.CLIENT_ID, "client_secret": spotify.CLIENT_SECRET}


def test_sign_in_needs_an_operator_provisioned_identity():
    async def scenario(h):
        assert (await h.browser.get("/api/auth/session")).status_code == 401
        # An allowlisted email alone is not enough: no account is created.
        login = await h.browser.get("/api/auth/login")
        auth = await h.oidc_request(httpx.Request("GET", login.headers["location"]))
        refused = await h.browser.get(auth.headers["location"])
        # Back to the signed-out page, which offers Request access.
        assert refused.status_code == 303
        assert refused.headers["location"] == "/?refused=not_invited"
        assert (await h.browser.get("/api/auth/session")).status_code == 401

        await h.provision()
        first = await h.sign_in()
        desk = await h.call("GET", "/desk")
        assert desk["spotify"] == {"state": "not_set_up"}
        assert [w["closed"] for w in desk["spin_sessions"]] == [False]
        # Signing in again reuses the same Workspace.
        assert (await h.sign_in())["workspace"] == first["workspace"]
        # Someone else's (or a made-up) Workspace is not found, not forbidden.
        other = await h.browser.get(f"/api/workspaces/{uuid4()}/desk")
        assert other.status_code == 404
        other = await h.browser.get(f"/api/workspaces/{uuid4()}/jobs")
        assert other.status_code == 404
        # Writes need the CSRF token from the session.
        forged = await h.browser.post(h.path("/spin-session/next"))
        assert forged.status_code == 403

    run(scenario)


def test_access_requests_wait_in_the_inbox_until_the_database_is_awake(tmp_path):
    async def scenario(h):
        inbox = tmp_path / "requests.jsonl"
        mine = [f"visitor-{uuid4().hex[:8]}@example.test" for _ in range(2)]
        access_inbox.request_access(inbox, mine[0], hourly_limit=100)
        access_inbox.request_access(inbox, mine[1], hourly_limit=100)
        assert await access_inbox.flush(h.sessions, inbox) == 2
        assert not inbox.exists()
        # Nothing waiting opens no connection; an email asked again stays one row.
        assert await access_inbox.flush(None, inbox) == 0
        access_inbox.request_access(inbox, mine[0], hourly_limit=100)
        assert await access_inbox.flush(h.sessions, inbox) == 1
        rows = await access_inbox.list_requests(h.sessions)
        assert [email for email, _ in rows if email in mine] == mine

    run(scenario)


def test_programming_a_session_from_spotify_to_the_history():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        desk = await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        assert desk["spotify"]["state"] == "credentials"
        setup = await h.call("GET", "/spotify/setup")
        assert setup == {
            "redirect_uri": "https://palinsesto.test/api/spotify/callback",
            "redirect_problem": None,
        }
        await h.connect_spotify()
        desk = await h.call("GET", "/desk")
        assert desk["spotify"]["state"] == "connected"
        assert desk["spotify"]["account_name"] == "Synthetic Listener"

        assert desk["spotify"]["needs_reconnect"] is False

        # Saved albums are always imported. A playlist album needs 2 distinct
        # tracks across the listener's own playlists; other people's playlists
        # and Palinsesto's own are skipped. Short pages make sync resume often.
        fake = h.spotify
        fake.max_page = 2
        fake.saved = [fake.by_title(t)["id"] for t in ("Tidal Lamps", "Low Orbit")]
        fake.add_playlist(
            "Late Sunday",
            [("Night Ferry", 0), ("Night Ferry", 1), ("Brass Weather", 1)]
            + [("Paper Harbour", 0), "local"],
        )
        fake.add_playlist("Commute", [("Brass Weather", 0), ("Paper Harbour", 0)])
        fake.add_playlist(
            "Shared", [("Saltmarsh", 0), ("Saltmarsh", 1)], owner="someone-else"
        )
        fake.add_playlist(
            "Palinsesto, week 40 (from 28 Sep)", [("Saltmarsh", 0), ("Saltmarsh", 1)]
        )
        queued = await h.call("POST", "/spotify/sync", status=202)
        assert queued["job"]["created"] is True
        assert queued["desk"]["sync"]["state"] == "queued"
        again = await h.call("POST", "/spotify/sync", status=202)
        assert again["job"] == {"id": queued["job"]["id"], "created": False}

        desk = await h.run_jobs()
        sync = desk["sync"]
        assert sync["state"] == "succeeded", sync
        assert sync["phase"] == "done"
        assert sync["counts"] == {
            "saved_total": 2,
            "saved_albums": 2,
            "imported": 4,
            "already_in_library": 0,
            # Commute and Late Sunday; Shared is someone else's and week 40 is
            # Palinsesto's own.
            "playlists": 2,
            "playlists_unchanged": 0,
            "not_your_playlists": 1,
            "palinsesto_playlists": 1,
            "playlists_read": 2,
            # The local file on Late Sunday.
            "local_or_episode": 1,
            # Paper Harbour: the same track on both playlists counts once.
            "one_track": 1,
            "pending_albums": 2,
            "playlist_albums": 2,
            # Night Ferry, found on MusicBrainz by title, artist and track
            # count; Brass Weather scores too low there, so Spotify brings it.
            "from_musicbrainz": 1,
            "musicbrainz_search": 1,
        }
        assert desk["spotify"]["synced_at"]
        titles = {a["title"]: a for a in desk["albums"].values()}
        assert set(titles) == {
            "Tidal Lamps",
            "Low Orbit",
            "Night Ferry",
            "Brass Weather",
        }
        assert all(a["genre"] == "unsorted" for a in titles.values())
        lanes = {c["album_id"]: c["lane"] for c in desk["candidates"]}
        assert lanes[titles["Night Ferry"]["id"]] == "first_play"
        assert titles["Night Ferry"]["seconds"] == 2400  # MusicBrainz's lengths
        assert titles["Brass Weather"]["seconds"] == 380 + 420 + 360

        # The sync's list in Settings: newest first, a page at a time.
        page = await h.call("GET", "/spotify/sync/imports?limit=3")
        assert len(page) == 3
        rest = await h.call(
            "GET", f"/spotify/sync/imports?limit=3&before={page[-1]['cursor']}"
        )
        listed = page + rest
        assert len(rest) == 1
        by_title = {desk["albums"][i["album_id"]]["title"]: i for i in listed}
        assert {t: i["source"] for t, i in by_title.items()} == {
            "Tidal Lamps": "saved",
            "Low Orbit": "saved",
            "Night Ferry": "playlist",
            "Brass Weather": "playlist",
        }
        end = f"/spotify/sync/imports?before={rest[-1]['cursor']}"
        assert await h.call("GET", end) == []

        # Nothing changed: no playlist or album is read again.
        fake.calls.clear()
        await h.call("POST", "/spotify/sync", status=202)
        again = (await h.run_jobs())["sync"]
        assert again["state"] == "succeeded", again
        assert again["counts"]["imported"] == 0
        assert again["counts"]["saved_albums"] == 0
        assert again["counts"]["playlists_unchanged"] == 2
        assert not [p for p in fake.calls if "/items" in p or "/albums/" in p]
        # One page of saved albums, /me, and two pages of playlists.
        assert sum(fake.calls.values()) == 4, fake.calls

        # A new save and one changed playlist: only those are read.
        commute = next(k for k, p in fake.playlists.items() if p["name"] == "Commute")
        fake.playlists[commute]["items"].append(
            spotify.tracks_of(fake.by_title("Low Orbit"))[0]["uri"]
        )
        fake.saved.append(fake.by_title("Paper Harbour")["id"])
        fake.calls.clear()
        await h.call("POST", "/spotify/sync", status=202)
        again = (await h.run_jobs())["sync"]
        assert again["counts"]["saved_albums"] == 1
        assert again["counts"]["imported"] == 1
        assert again["counts"]["playlists_unchanged"] == 1
        assert [p for p in fake.calls if "/items" in p] == [
            f"/playlists/{commute}/items"
        ]
        listed = await h.call("GET", "/spotify/sync/imports")
        assert [i["source"] for i in listed] == ["saved"]
        desk = await h.call("GET", "/desk")
        titles = {a["title"]: a for a in desk["albums"].values()}

        found = await h.call("POST", "/spotify/search", json={"q": "brass"})
        assert [f["title"] for f in found] == ["Brass Weather"]
        assert "in_library" in found[0] and "in_catalog" not in found[0]
        desk = await h.call(
            "POST", "/spotify/import", json={"ref": found[0]["ref"], "add": True}
        )
        ferry = titles["Night Ferry"]["id"]
        desk = await h.call("POST", "/spin-session/entries", json={"album_id": ferry})
        desk = await h.call(
            "POST", "/spin-session/move", json={"album_id": ferry, "to": 0}
        )
        on_desk = desk["spin_sessions"][-1]
        assert desk["open_spin_session_id"] == on_desk["id"]
        assert [desk["albums"][e["album_id"]]["title"] for e in on_desk["entries"]] == [
            "Night Ferry",
            "Brass Weather",
        ]
        assert on_desk["entries"][0]["lane"] == "first_play"
        assert on_desk["entries"][0]["reason"] == "Never played. Unsorted, 2020."
        brass = on_desk["entries"][1]["album_id"]

        await h.call("PUT", "/spin-session/brief", json={"brief": "long drives"})
        desk = await h.call("POST", "/spotify/send")
        on_desk = desk["spin_sessions"][-1]
        sent = on_desk["sent"]
        # Send finalizes: the lineup is locked until the owner reopens it.
        assert on_desk["finalized"] is True
        await h.call(
            "POST", "/spin-session/entries", status=409, json={"album_id": brass}
        )
        playlist = h.spotify.playlists[sent["playlist_ref"].rsplit(":", 1)[-1]]
        assert len(playlist["items"]) == sent["tracks"] == 4 + 3
        assert playlist["public"] is False
        assert playlist["description"].endswith(
            ". Long drives. 2 whole albums, 59 min, from Night Ferry by Calder Moss"
            " to Brass Weather by Ode Kettle. 2 First plays. Programmed in Palinsesto."
        )
        assert Image.open(BytesIO(playlist["cover"])).size == (640, 640)
        day = datetime.fromisoformat(on_desk["starts_on"])
        assert playlist["name"] == f"Palinsesto, {day:%A %d %b %Y}"
        # A grant from before covers still sends, without a cover.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections)
                .where(connections.c.client_id == spotify.CLIENT_ID)
                .values(scopes="user-library-read playlist-read-private")
            )

        settings = {
            "guidance": "# Monday\nStart quietly.",
            "discovery": 100,
            "era": 0,
            "variety": 80,
            "album_length": 10,
            "track_length": 65,
            "hours": 7,
        }
        await h.call("PUT", "/tune", json=settings)
        await h.call("PUT", "/tune", json={**settings, "discovery": 101}, status=422)
        assert (await h.call("GET", "/desk"))["tune"] == settings

        # Reopen, reorder and resend: the same playlist, rewritten.
        first_items = list(playlist["items"])
        desk = await h.call("PUT", "/spin-session/finalize", json={"final": False})
        assert desk["spin_sessions"][-1]["finalized"] is False
        await h.call(
            "PUT",
            "/spin-session/lineup",
            json={"album_ids": [ferry, ferry]},
            status=422,
        )
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": [brass, ferry]})
        desk = await h.call("POST", "/spotify/send")
        resent = desk["spin_sessions"][-1]["sent"]
        assert resent["playlist_ref"] == sent["playlist_ref"]
        assert resent["album_ids"] == [brass, ferry]
        assert len(h.spotify.playlists) == 4 + 1
        assert playlist["items"] == first_items[4:] + first_items[:4]
        assert playlist["description"].endswith(
            ". Long drives. 2 whole albums, 59 min, from Brass Weather by Ode Kettle"
            " to Night Ferry by Calder Moss. 2 First plays. Programmed in Palinsesto."
        )
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections)
                .where(connections.c.client_id == spotify.CLIENT_ID)
                .values(scopes=" ".join(SCOPES))
            )
            # Templates saved before spin sessions: sync keeps skipping them.
            await db.execute(
                update(workspaces).values(
                    playlist_names={"weekly": "YYYY-MM-DD-weekly", "daily": "Mix DD"}
                )
            )
        # Name templates: the daily one carries over; a resend takes a new name.
        assert (await h.call("GET", "/desk"))["playlist_names"]["daily"] == "Mix DD"
        await h.call("PUT", "/playlist-names", status=422, json={"session": "Mix"})
        desk = await h.call(
            "PUT", "/playlist-names", json={"session": "YYYY MM DD Palinsesto Mix"}
        )
        assert desk["playlist_names"]["session"] == "YYYY MM DD Palinsesto Mix"
        assert desk["playlist_names"]["weekly"] == "YYYY-MM-DD-weekly"
        # The session keeps the name Spotify has until it is sent again.
        assert desk["spin_sessions"][-1]["sent"]["name"] == playlist["name"]
        assert playlist["name"] == f"Palinsesto, {day:%A %d %b %Y}"
        desk = await h.call("POST", "/spotify/send")
        assert playlist["name"] == f"{day:%Y %m %d} Palinsesto Mix"
        assert desk["spin_sessions"][-1]["sent"]["name"] == playlist["name"]
        # Sync never reads back a playlist Palinsesto sent, even renamed, nor
        # one any of its name templates, old or new, could have named.
        saltmarsh = [
            spotify.tracks_of(fake.by_title("Saltmarsh"))[i]["uri"] for i in (0, 1)
        ]
        fake.add_playlist("2026-11-30-weekly", [("Saltmarsh", 0), ("Saltmarsh", 1)])
        playlist["name"] = "Renamed mix"
        playlist["items"] += saltmarsh
        await h.call("POST", "/spotify/sync", status=202)
        resynced = await h.run_jobs()
        assert resynced["sync"]["counts"]["imported"] == 0
        assert "Saltmarsh" not in {a["title"] for a in resynced["albums"].values()}

        # Stars belong on a closed session.
        session_id = desk["open_spin_session_id"]
        entry = f"/spin-sessions/{session_id}/entries/{ferry}"
        await h.call("PATCH", entry, status=409, json={"stars": 5})
        desk = await h.call("POST", "/spin-session/next")
        assert desk["open_spin_session_id"] != session_id
        # With no schedule, the next session is the day after.
        assert desk["spin_sessions"][-1]["starts_on"] > day.date().isoformat()
        desk = await h.call("PATCH", entry, json={"stars": 3})
        closed = next(w for w in desk["spin_sessions"] if w["id"] == session_id)
        assert closed["entries"][1]["stars"] == 3
        desk = await h.call("PATCH", entry, json={"stars": 5, "note": "Loud."})
        closed = next(w for w in desk["spin_sessions"] if w["id"] == session_id)
        assert (closed["entries"][1]["stars"], closed["entries"][1]["note"]) == (
            5,
            "Loud.",
        )
        # The new session starts empty and Night Ferry waits out its cooldown.
        assert desk["spin_sessions"][-1]["entries"] == []
        assert ferry not in {c["album_id"] for c in desk["candidates"]}
        await h.call("POST", "/spin-session/next", status=409)

        # Generate fills from Tune, skipping what played in the last six days.
        desk = await h.call("POST", "/spin-session/generate")
        generated = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        assert generated and not {ferry, brass} & set(generated)
        assert {desk["albums"][i]["title"] for i in generated} <= {
            "Tidal Lamps",
            "Low Orbit",
            "Paper Harbour",
        }

        # No response ever carried the secret or a token.
        async with h.sessions() as db:
            row = (await db.execute(select(connections))).mappings().all()
        stored = next(r for r in row if r["client_id"] == spotify.CLIENT_ID)
        assert spotify.CLIENT_SECRET not in stored["secret"]
        assert spotify.CLIENT_SECRET not in str(desk)

    run(scenario)


def test_old_verdicts_still_count_beside_stars_marks_and_missed():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        titles = ("Tidal Lamps", "Low Orbit", "Paper Harbour", "Night Ferry")
        h.spotify.saved = [h.spotify.by_title(t)["id"] for t in titles]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        lamps, orbit, ferry = ids["Tidal Lamps"], ids["Low Orbit"], ids["Night Ferry"]
        vane = desk["albums"][lamps]["artist_ids"][0]
        played = desk["open_spin_session_id"]
        for album in (lamps, ferry):
            await h.call("POST", "/spin-session/entries", json={"album_id": album})
        await h.call("POST", "/spin-session/next")
        # Rated Not for me before stars existed.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(spin_entries)
                .where(
                    spin_entries.c.album_id
                    == select(albums.c.id).where(albums.c.uuid == UUID(lamps))
                )
                .values(verdict="not_for_me")
            )

        def entry(desk, album):
            session = next(w for w in desk["spin_sessions"] if w["id"] == played)
            return next(e for e in session["entries"] if e["album_id"] == album)

        def offered(desk):
            return {c["album_id"] for c in desk["candidates"]}

        desk = await h.call("GET", "/desk")
        assert entry(desk, lamps)["stars"] == 1
        assert desk["artists"][vane]["mark"] == "blocked"
        # New stars replace the verdict, and Marisol Vane stays blocked.
        path = f"/spin-sessions/{played}/entries/{lamps}"
        desk = await h.call("PATCH", path, json={"stars": 4})
        assert entry(desk, lamps)["stars"] == 4
        desk = await h.call("PATCH", path, json={"clear_rating": True})
        assert entry(desk, lamps)["stars"] is None
        assert desk["artists"][vane]["mark"] == "blocked"
        # Missed yesterday, Night Ferry still waits out the window: a missed
        # session must not fill the next lineup.
        path = f"/spin-sessions/{played}/entries/{ferry}"
        desk = await h.call("PATCH", path, json={"missed": True})
        assert (entry(desk, ferry)["stars"], entry(desk, ferry)["missed"]) == (
            None,
            True,
        )
        assert desk["up_next"] == []
        desk = await h.call("POST", "/spin-session/generate")
        lineup = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        # Low Orbit's artist is blocked; Tidal Lamps played yesterday.
        assert lineup == [ids["Paper Harbour"]]
        # Favourited by hand, Marisol Vane's unplayed album comes back.
        desk = await h.call("PUT", f"/artists/{vane}/mark", json={"mark": "favourite"})
        lanes = {c["album_id"]: c["lane"] for c in desk["candidates"]}
        assert lanes[orbit] == "kept_artist"
        desk = await h.call("PUT", f"/artists/{vane}/mark", json={"mark": None})
        assert desk["artists"][vane]["mark"] is None

    run(scenario)


def test_must_include_comes_back_once_and_play_again_soon_lasts_until_played():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        titles = ("Tidal Lamps", "Paper Harbour", "Night Ferry")
        h.spotify.saved = [h.spotify.by_title(t)["id"] for t in titles]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        # Night Ferry is there to fill the lineup around Must include.
        lamps, harbour = ids["Tidal Lamps"], ids["Paper Harbour"]
        for album in (lamps, harbour):
            await h.call("POST", "/spin-session/entries", json={"album_id": album})
        await h.call("POST", "/spotify/send")
        await h.call("POST", "/spin-session/next")
        # Both played yesterday, inside the six days Generate leaves them out.
        desk = await h.call("PUT", f"/albums/{lamps}/again", json={"again": "must"})
        assert desk["albums"][lamps]["again"] == "must"
        assert desk["up_next"] == [lamps]
        desk = await h.call("PUT", f"/albums/{harbour}/again", json={"again": "soon"})
        desk = await h.call("POST", "/spin-session/generate")
        lineup = desk["spin_sessions"][-1]["entries"]
        assert [e["album_id"] for e in lineup][0] == lamps
        assert harbour not in [e["album_id"] for e in lineup]
        assert (lineup[0]["lane"], lineup[0]["reason"]) == ("manual", "Must include.")
        # Asked back until the session it plays in closes after a Send;
        # closed unsent, it never played, so the mark stays. Play again soon
        # waits out the six days.
        assert desk["albums"][lamps]["again"] == "must"
        desk = await h.call("POST", "/spin-session/next")
        assert desk["albums"][lamps]["again"] == "must"
        assert desk["up_next"] == [lamps]
        await h.call("POST", "/spin-session/generate")
        await h.call("POST", "/spotify/send")
        desk = await h.call("POST", "/spin-session/next")
        assert desk["albums"][lamps]["again"] is None
        assert desk["albums"][harbour]["again"] == "soon"
        desk = await h.call("PUT", f"/albums/{harbour}/again", json={"again": None})
        assert desk["albums"][harbour]["again"] is None
        await h.call("PUT", f"/albums/{harbour}/again", json={"again": "x"}, status=422)

    run(scenario)


def test_find_adds_an_album_kept_all_week_into_each_session_until_it_ends():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [h.spotify.by_title("Paper Harbour")["id"]]
        await h.call("POST", "/spotify/sync", status=202)
        await h.run_jobs()
        # Night Ferry is on MusicBrainz: found and added with no Spotify call.
        h.spotify.calls.clear()
        ask = {"title": "night ferry", "artist": "Calder Moss"}
        found = (await h.call("POST", "/albums/find", json=ask))["album"]
        assert (found["title"], found["artists"]) == ("Night Ferry", ["Calder Moss"])
        assert found["album_id"] is None and found["spotify_ref"] is None
        add = {"musicbrainz_id": found["musicbrainz_id"], "again": "week"}
        desk = await h.call("POST", "/albums", json=add)
        assert not h.spotify.calls
        ferry = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert [x["service"] for x in ferry["links"]] == ["musicbrainz"]
        on = date.fromisoformat(ferry["again_on"])
        assert ferry["again"] == "week"
        assert ferry["again_until"] == (on + timedelta(days=6)).isoformat()
        # Found again, it is the Library's, never added twice.
        again = (await h.call("POST", "/albums/find", json=ask))["album"]
        assert again["album_id"] == ferry["id"]
        await h.call("POST", "/albums", json=add)
        desk = await h.call("GET", "/desk")
        assert [a["title"] for a in desk["albums"].values()].count("Night Ferry") == 1
        # Unlinked, it still comes into each session Generate builds, the day
        # after it played too, and closing a session keeps the mark.
        for _ in range(2):
            desk = await h.call("POST", "/spin-session/generate")
            lineup = desk["spin_sessions"][-1]["entries"]
            assert lineup[0]["album_id"] == ferry["id"]
            desk = await h.call("POST", "/spin-session/next")
            assert desk["albums"][ferry["id"]]["again"] == "week"
        # Seven days on it ends by itself, and a closing session clears it.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(albums)
                .where(albums.c.uuid == UUID(ferry["id"]))
                .values(again_on=on - timedelta(days=7))
            )
        desk = await h.call("GET", "/desk")
        assert desk["albums"][ferry["id"]]["again"] is None
        assert ferry["id"] not in desk["up_next"]
        await h.call("POST", "/spin-session/entries", json={"album_id": ferry["id"]})
        await h.call("POST", "/spin-session/next")
        async with h.sessions() as db:
            stored = await db.scalar(
                select(albums.c.again).where(albums.c.uuid == UUID(ferry["id"]))
            )
        assert stored is None
        # Low Orbit isn't on MusicBrainz, so one Spotify search finds it: the
        # album, not the single of the same name Spotify lists first.
        single = spotify.album_object(
            "Low Orbit", ["Marisol Vane"], "2021-01-08", [240], "1"
        )
        key = spotify.sid("Low Orbit single")
        single |= {"id": key, "uri": f"spotify:album:{key}", "album_type": "single"}
        h.spotify.albums = {key: single, **h.spotify.albums}
        ask = {"title": "Low Orbit", "artist": "marisol vane"}
        orbit = (await h.call("POST", "/albums/find", json=ask))["album"]
        assert orbit["musicbrainz_id"] is None
        assert orbit["spotify_ref"] == f"spotify:album:{spotify.sid('Low Orbit')}"
        add = {"spotify_ref": orbit["spotify_ref"], "again": "must"}
        desk = await h.call("POST", "/albums", json=add)
        orbit = next(a for a in desk["albums"].values() if a["title"] == "Low Orbit")
        assert orbit["again"] == "must"
        # Undone, it is an album like any other.
        desk = await h.call("PUT", f"/albums/{orbit['id']}/again", json={"again": None})
        assert desk["albums"][orbit["id"]]["again"] is None
        nothing = {"title": "Glass Choir", "artist": "Ivo Lantern"}
        assert (await h.call("POST", "/albums/find", json=nothing))["album"] is None
        await h.call("POST", "/albums", json={"again": "week"}, status=422)
        # Saved later on Spotify as a remaster, the album found on MusicBrainz
        # gains its Spotify link instead of a twin.
        remaster = spotify.album_object(
            "Night Ferry - 2024 Remaster", ["Calder Moss"], "2024-03-01", [300], "7"
        )
        key = spotify.sid("Night Ferry remaster")
        remaster |= {"id": key, "uri": f"spotify:album:{key}"}
        h.spotify.albums[key] = remaster
        h.spotify.saved = [key]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ferries = [a for a in desk["albums"].values() if "Night Ferry" in a["title"]]
        assert [a["id"] for a in ferries] == [ferry["id"]]
        assert {x["service"] for x in ferries[0]["links"]} == {"musicbrainz", "spotify"}

    run(scenario)


def test_rules_validation():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        rules = (await h.call("GET", "/desk"))["rules"]
        desk = await h.call("PUT", "/rules", json={**rules, "min_favourites": 3})
        assert desk["rules"]["min_favourites"] == 3
        assert any(c["label"] == "At least 3 five-star albums" for c in desk["checks"])
        refused = await h.call(
            "PUT", "/rules", status=422, json={**rules, "min_hours": 9}
        )
        assert refused["detail"]["code"] == "invalid_rules"
        # The column keeps the keys it was first written with.
        async with h.sessions() as db:
            stored = await db.scalar(
                select(workspaces.c.policy).where(
                    workspaces.c.uuid == UUID(h.workspace)
                )
            )
        assert stored["min_gold"] == 3 and "min_favourites" not in stored
        assert set(stored) >= {
            "min_currents",
            "gold_cooldown_weeks",
            "current_window_days",
        }

    run(scenario)


def test_each_setup_error_is_stored_with_its_fix():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        wrong = {**CREDENTIALS, "client_secret": "0" * 32}
        refused = await h.call("PUT", "/spotify/credentials", status=409, json=wrong)
        assert refused["detail"]["code"] == "spotify_invalid_client"
        assert "Copy both again" in refused["detail"]["message"]

        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        h.spotify.redirect_uris = set()
        page = await h.connect_spotify()
        # Spotify stops on its own page; Palinsesto stays at "credentials".
        assert "Invalid redirect URI" in page.text
        h.spotify.redirect_uris = {"https://palinsesto.test/api/spotify/callback"}

        h.spotify.allowlisted = False
        await h.connect_spotify()
        assert (await h.call("GET", "/desk"))["spotify"]["error"] == "not_allowlisted"

        h.spotify.allowlisted = True
        await h.connect_spotify()
        h.spotify.premium = False
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        assert desk["sync"]["state"] == "failed"
        assert desk["sync"]["error_code"] == "spotify_premium_required"
        state = desk["spotify"]
        assert (state["state"], state["error"]) == ("error", "premium_required")
        refused = await h.call("POST", "/spotify/sync", status=409)
        assert refused["detail"]["code"] == "spotify_premium_required"

        h.spotify.premium = True
        await h.connect_spotify()
        h.spotify.revoke()
        refused = await h.call("POST", "/spotify/search", status=409, json={"q": "x"})
        assert refused["detail"]["code"] == "spotify_token_revoked"
        await h.connect_spotify()
        assert (await h.call("GET", "/desk"))["spotify"]["state"] == "connected"

        desk = await h.call("DELETE", "/spotify")
        assert desk["spotify"] == {"state": "not_set_up"}

    run(scenario)


def test_cancelled_consent_is_access_denied():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        start = await h.browser.get(h.path("/spotify/connect"))
        query = parse_qs(urlsplit(start.headers["location"]).query)
        denied = (
            query["redirect_uri"][0] + "?error=access_denied&state=" + query["state"][0]
        )
        assert (await h.browser.get(denied)).status_code == 303
        state = (await h.call("GET", "/desk"))["spotify"]
        assert (state["state"], state["error"]) == ("error", "access_denied")

    run(scenario)


def test_a_grant_from_before_library_sync_must_reconnect():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        # Connections made before 0003 have no recorded scopes.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections)
                .where(connections.c.client_id == spotify.CLIENT_ID)
                .values(scopes=None)
            )
        desk = await h.call("GET", "/desk")
        assert desk["spotify"]["needs_reconnect"] is True
        refused = await h.call("POST", "/spotify/sync", status=409)
        assert refused["detail"]["code"] == "spotify_reconnect_required"
        await h.connect_spotify()
        assert (await h.call("GET", "/desk"))["spotify"]["needs_reconnect"] is False
        await h.call("POST", "/spotify/sync", status=202)

    run(scenario)


def test_a_kicked_album_stays_out_through_syncs_until_it_comes_back():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        fake = h.spotify
        fake.saved = [fake.by_title(t)["id"] for t in ("Tidal Lamps", "Night Ferry")]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        lamps, ferry = ids["Tidal Lamps"], ids["Night Ferry"]
        assert {c["album_id"] for c in desk["candidates"]} == {lamps, ferry}

        # Drafts naming a kicked album by ID or Spotify ref are dismissed.
        lamps_ref = fake.by_title("Tidal Lamps")["uri"]
        drafts = {
            "ferry": {"album_id": ferry, "spotify_ref": None},
            "lamps": {"albums": [{"album_id": None, "spotify_ref": lamps_ref}]},
            "other": {"album_id": None, "spotify_ref": "spotify:album:" + "x" * 22},
        }
        async with h.sessions() as db, db.begin():
            workspace = await db.scalar(
                select(albums.c.workspace_id).where(albums.c.uuid == UUID(ferry))
            )
            for key, given in drafts.items():
                await db.execute(
                    insert(proposals).values(
                        workspace_id=workspace,
                        interface="trails",
                        tool="propose_feature" if key == "lamps" else "propose_pick",
                        input=given,
                        display={"title": key},
                    )
                )

        today = datetime.now(UTC).astimezone(ZoneInfo(DEFAULT_TIME_ZONE)).date()
        desk = await h.call("PUT", f"/albums/{ferry}/kick", json={"weeks": 2})
        assert desk["albums"][ferry]["kicked"] == {
            "on": today.isoformat(),
            "until": (today + timedelta(weeks=2)).isoformat(),
        }
        desk = await h.call("PUT", f"/albums/{lamps}/kick", json={})
        assert desk["albums"][lamps]["kicked"]["until"] is None
        assert desk["candidates"] == []
        assert [p["title"] for p in desk["proposals"]] == ["other"]

        # Saved again as another edition under a new Spotify ID and UPC, the
        # kicked-out album gains no twin and stays out.
        reissue = spotify.album_object(
            "Tidal Lamps (Deluxe Edition)",
            ["Marisol Vane"],
            "2026-11-13",
            [312, 240],
            "000000000999",
        )
        reissue.update(
            id=spotify.sid("reissue"), uri=f"spotify:album:{spotify.sid('reissue')}"
        )
        fake.albums[reissue["id"]] = reissue
        # A live album of the same name is another album.
        live = spotify.album_object(
            "Tidal Lamps (Live)", ["Marisol Vane"], "2026-12-01", [400], "2"
        )
        live.update(id=spotify.sid("live"), uri=f"spotify:album:{spotify.sid('live')}")
        fake.albums[live["id"]] = live
        # So is another recording of it, crediting another performer.
        other = spotify.album_object(
            "Tidal Lamps", ["Marisol Vane", "Orrin Pell"], "2026-12-02", [300], "3"
        )
        other.update(
            id=spotify.sid("other"), uri=f"spotify:album:{spotify.sid('other')}"
        )
        fake.albums[other["id"]] = other
        fake.saved += [reissue["id"], live["id"], other["id"]]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        assert desk["sync"]["counts"]["imported"] == 2
        new = [a for a in desk["albums"].values() if a["id"] not in ids.values()]
        assert sorted(a["title"] for a in new) == ["Tidal Lamps", "Tidal Lamps (Live)"]
        assert desk["albums"][lamps]["kicked"]["until"] is None
        for album in new:
            desk = await h.call("PUT", f"/albums/{album['id']}/kick", json={})
        assert desk["candidates"] == []

        # A timed kick ends on its own on its last day.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(albums)
                .where(albums.c.uuid == UUID(ferry))
                .values(kicked_on=today - timedelta(days=14), kicked_until=today)
            )
        desk = await h.call("GET", "/desk")
        assert desk["albums"][ferry]["kicked"] is None
        assert [c["album_id"] for c in desk["candidates"]] == [ferry]

        desk = await h.call("DELETE", f"/albums/{lamps}/kick")
        assert desk["albums"][lamps]["kicked"] is None
        assert {c["album_id"] for c in desk["candidates"]} == {lamps, ferry}
        await h.call("PUT", f"/albums/{lamps}/kick", json={"weeks": 0}, status=422)

    run(scenario)


def test_cancelling_a_sync_keeps_what_it_imported():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        await h.call("POST", "/spotify/sync", status=202)
        handlers = {
            SYNC_KIND: sync_step(
                connection_for(h.app), 0, sources_for(h.app).musicbrainz
            )
        }
        runner = JobRunner(h.config, h.sessions, handlers)
        await runner.tick()
        await runner.registry.join()
        # The progress read carries the desk's runs, alone.
        progress = await h.call("GET", "/jobs")
        assert progress["sync"]["steps"] == 1
        assert progress == {k: (await h.call("GET", "/desk"))[k] for k in progress}
        desk = await h.call("DELETE", "/spotify/sync")
        assert desk["sync"]["state"] == "cancelled"
        assert (await h.call("GET", "/jobs"))["sync"] == desk["sync"]
        assert {a["title"] for a in desk["albums"].values()} == {"Tidal Lamps"}
        assert await runner.tick() == 0

    run(scenario)


def test_an_expired_lease_cannot_settle_and_reads_as_interrupted():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        # Claims span Workspaces, so a kind of its own keeps other runs out.
        kind = f"test-{uuid4().hex}"
        async with h.sessions() as db, db.begin():
            workspace = await db.scalar(
                select(workspaces.c.id).where(workspaces.c.uuid == UUID(h.workspace))
            )
            first, created = await jobs.start(db, workspace, kind, stale_after=600)
            assert created
            run = await jobs.claim(db, [kind])
            assert run and run.uuid == first and run.claims == 1
            # Nothing else is queued while it runs.
            assert await jobs.claim(db, [kind]) is None
        async with h.sessions() as db, db.begin():
            # With a zero lease the claim has already expired: it changes nothing.
            settled = await jobs.settle(
                db, run, stale_after=0, counts={"x": 1}, state="succeeded"
            )
            assert settled is False
            latest = await jobs.latest(db, workspace, kind, stale_after=0)
            assert (latest["state"], latest["error_code"]) == ("failed", "interrupted")
            second, created = await jobs.start(db, workspace, kind, stale_after=0)
            assert created and second != first
        async with h.sessions() as db, db.begin():
            # The old claim stays superseded even once its lease would be valid.
            assert not await jobs.settle(
                db, run, stale_after=600, counts={}, state="succeeded"
            )

    run(scenario)


def test_a_rate_limited_sync_waits_out_retry_after(monkeypatch):
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        # Two 429s with Retry-After 0: the step runs again twice, then finishes.
        await h.call("POST", "/spotify/sync", status=202)
        h.spotify.rate_limited = 2
        desk = await h.run_jobs()
        assert desk["sync"]["state"] == "succeeded", desk["sync"]
        assert desk["sync"]["counts"]["rate_limited"] == 2
        assert desk["sync"]["counts"]["imported"] == 1

        # Spotify's day-long album lockout (Retry-After 83214): the run is
        # queued but not claimable until then, so it holds no lease meanwhile.
        await h.call("POST", "/spotify/sync", status=202)
        h.spotify.rate_limited, h.spotify.retry_after = 1, "83214"
        handlers = {
            SYNC_KIND: sync_step(
                connection_for(h.app), 0, sources_for(h.app).musicbrainz
            )
        }
        runner = JobRunner(h.config, h.sessions, handlers)
        await runner.tick()
        await runner.registry.join()
        sync = (await h.call("GET", "/desk"))["sync"]
        assert sync["state"] == "queued" and sync["counts"]["rate_limited"] == 1
        wait = datetime.fromisoformat(sync["not_before"]) - datetime.now(UTC)
        assert 83200 < wait.total_seconds() <= 83214
        assert await runner.tick() == 0
        # Every other Spotify caller waits it out too, without asking Spotify.
        h.spotify.calls.clear()
        refused = await h.call("POST", "/spotify/search", status=429, json={"q": "x"})
        assert refused["detail"]["code"] == "spotify_rate_limited"
        assert not h.spotify.calls
        await h.call("DELETE", "/spotify/sync")
        await h.unblock_spotify()

        # Eight in a row stop it with a code Settings explains.
        h.spotify.retry_after = "0"
        await h.call("POST", "/spotify/sync", status=202)
        h.spotify.rate_limited = 8
        desk = await h.run_jobs()
        assert desk["sync"]["state"] == "failed"
        assert desk["sync"]["error_code"] == "spotify_rate_limited"
        assert desk["sync"]["counts"]["rate_limited"] == 7

        # A Retry-After of days is not worth waiting for: it stops at once.
        await h.call("POST", "/spotify/sync", status=202)
        h.spotify.rate_limited, h.spotify.retry_after = 1, "999999"
        desk = await h.run_jobs()
        await h.unblock_spotify()
        assert desk["sync"]["state"] == "failed"
        assert "rate_limited" not in desk["sync"]["counts"]
        # A rate limit is not the owner's to fix: the connection stays usable.
        assert desk["spotify"]["state"] == "connected"

    run(scenario)


def test_a_send_that_fails_partway_fills_the_same_playlist_next_time():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        fake = h.spotify
        suite = spotify.album_object(
            "Synthetic Long Suite", ["Iris Fallow"], "2018-04-20", [60] * 130, "501"
        )
        fake.albums[suite["id"]] = suite
        for query in ("long suite", "night ferry"):
            found = await h.call("POST", "/spotify/search", json={"q": query})
            desk = await h.call(
                "POST", "/spotify/import", json={"ref": found[0]["ref"], "add": True}
            )
        titles = [
            desk["albums"][e["album_id"]]["title"]
            for e in desk["spin_sessions"][-1]["entries"]
        ]
        expected = [
            t["uri"]
            for title in titles
            for t in spotify.tracks_of(fake.by_title(title))
        ]
        assert len(expected) == 134

        # Spotify takes the first 100 tracks, then fails the second batch.
        fake.item_writes_left = 1
        refused = await h.call("POST", "/spotify/send", status=502)
        assert refused["detail"]["code"] == "spotify_unavailable"
        [(key, partial)] = fake.playlists.items()
        assert partial["items"] == expected[:100]
        on_desk = (await h.call("GET", "/desk"))["spin_sessions"][-1]
        # Not sent, and the lineup is still the owner's to change.
        assert on_desk["sent"] is None and not on_desk["finalized"]

        # Sending again fills that playlist instead of creating another.
        fake.item_writes_left = None
        fake.calls.clear()
        desk = await h.call("POST", "/spotify/send")
        sent = desk["spin_sessions"][-1]["sent"]
        assert sent["playlist_ref"] == f"spotify:playlist:{key}"
        assert list(fake.playlists) == [key]
        assert fake.playlists[key]["items"] == expected and sent["tracks"] == 134
        assert "cover" in fake.playlists[key]
        assert fake.calls["/me/playlists"] == 0

    run(scenario)


def test_a_playlist_backlog_carries_over_to_the_next_sync(monkeypatch):
    monkeypatch.setattr("palinsesto.services.spotify.SPOTIFY_ALBUMS_PER_RUN", 1)

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        fake = h.spotify
        fake.saved = []
        fake.add_playlist(
            "Late Sunday",
            [("Low Orbit", 0), ("Low Orbit", 1)]
            + [("Brass Weather", 0), ("Brass Weather", 1)],
        )
        # Two playlist albums qualify that MusicBrainz cannot match, but one
        # sync looks up only one on Spotify.
        await h.call("POST", "/spotify/sync", status=202)
        first = (await h.run_jobs())["sync"]
        assert first["state"] == "succeeded", first
        assert first["counts"]["imported"] == 1
        assert first["counts"]["carried_over"] == 1

        # The next sync picks up the other without reading the playlist again.
        fake.calls.clear()
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        second = desk["sync"]
        assert second["counts"]["imported"] == 1
        assert "carried_over" not in second["counts"]
        assert not [p for p in fake.calls if "/items" in p]
        titles = {a["title"] for a in desk["albums"].values()}
        assert {"Low Orbit", "Brass Weather"} <= titles

    run(scenario)


def test_playlist_albums_come_from_musicbrainz_first():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        fake = h.spotify
        fake.saved = []
        ferry = fake.by_title("Night Ferry")
        h.sources.spotify_links[ferry["id"]] = "Night Ferry"
        fake.add_playlist(
            "Late Sunday",
            [("Night Ferry", 0), ("Night Ferry", 1)]
            + [("Brass Weather", 0), ("Brass Weather", 1)]
            + [("Paper Harbour", 0), ("Paper Harbour", 1)],
        )
        # Night Ferry is linked on MusicBrainz and Paper Harbour is found there
        # by title, artist and track count, so Spotify is never asked for
        # either; Brass Weather scores too low, so a Spotify lookup brings it.
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        sync = desk["sync"]
        assert sync["state"] == "succeeded", sync
        assert sync["counts"]["imported"] == 3
        assert sync["counts"]["from_musicbrainz"] == 2
        assert sync["counts"]["musicbrainz_search"] == 1
        harbour = fake.by_title("Paper Harbour")
        asked = [p for p in fake.calls if "/albums/" in p]
        assert not [p for p in asked if ferry["id"] in p or harbour["id"] in p]
        assert [p for p in asked if fake.by_title("Brass Weather")["id"] in p]
        by_title = {a["title"]: a for a in desk["albums"].values()}
        night = by_title["Night Ferry"]
        assert night["seconds"] == 2400
        assert {x["service"] for x in night["links"]} == {"spotify", "musicbrainz"}

        # Kicked out, then on a playlist again under another Spotify ID that
        # MusicBrainz links to the same release: it gains no twin and stays out.
        await h.call("PUT", f"/albums/{night['id']}/kick", json={})
        reissue = spotify.album_object(
            "Night Ferry (Remaster)", ["Calder Moss"], "2026-11-13", [300, 310], None
        )
        reissue.update(
            id=spotify.sid("reissue"), uri=f"spotify:album:{spotify.sid('reissue')}"
        )
        fake.albums[reissue["id"]] = reissue
        h.sources.spotify_links[reissue["id"]] = "Night Ferry"
        fake.add_playlist("Remasters", [])
        remasters = next(
            k for k, p in fake.playlists.items() if p["name"] == "Remasters"
        )
        fake.playlists[remasters]["items"] += [
            t["uri"] for t in spotify.tracks_of(reissue)
        ]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        assert desk["sync"]["counts"]["imported"] == 0
        assert len(desk["albums"]) == 3
        assert desk["albums"][night["id"]]["kicked"]["until"] is None

    run(scenario)


def test_automated_and_manual_spotify_requests_have_separate_caps(monkeypatch):
    monkeypatch.setattr("palinsesto.services.spotify.TURN_REQUESTS", 1)

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        # Automated work has spent its whole cap today.
        hour = datetime.now(UTC).strftime("%Y-%m-%dT%H")
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections)
                .where(h.my_connection())
                .values(spent={"automated": {hour: budget.AUTOMATED}})
            )

        # A sync parks until requests free up, without asking Spotify.
        h.spotify.calls.clear()
        await h.call("POST", "/spotify/sync", status=202)
        handlers = {
            SYNC_KIND: sync_step(
                connection_for(h.app), 0, sources_for(h.app).musicbrainz
            )
        }
        runner = JobRunner(h.config, h.sessions, handlers)
        await runner.tick()
        await runner.registry.join()
        sync = (await h.call("GET", "/desk"))["sync"]
        assert sync["state"] == "queued", sync
        assert datetime.fromisoformat(sync["not_before"]) > datetime.now(UTC)
        assert not h.spotify.calls
        # The runner sleeps until then, with no query in between.
        async with h.sessions() as db:
            wait = await jobs.next_due(db, [SYNC_KIND])
        assert wait is not None and 0 < wait <= budget.WINDOW.total_seconds()
        await h.call("DELETE", "/spotify/sync")

        # The owner's own request spends the manual cap, untouched by jobs.
        await h.call("POST", "/spotify/search", json={"q": "brass"})

        async def spent():
            async with h.sessions() as db:
                return await db.scalar(
                    select(connections.c.spent).where(h.my_connection())
                )

        now = datetime.now(UTC)
        assert budget.used(await spent(), True, now) == budget.AUTOMATED
        assert budget.used(await spent(), False, now) == 1

        # One turn the owner starts gets only a few of the manual requests.
        async with h.sessions() as db:
            workspace_id = await db.scalar(
                select(workspaces.c.id).where(workspaces.c.uuid == h.workspace)
            )
        meter = Meter(h.sessions, workspace_id, automated=False)
        with spotify_turn():
            await meter.charge()
            with pytest.raises(SpotifyError) as refused:
                await meter.charge()
        assert refused.value.code == "turn_spent"
        await meter.charge()  # outside the turn, the manual cap has room

        # A full manual cap refuses the owner, and leaves the automated one be.
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(connections)
                .where(h.my_connection())
                .values(spent={"manual": {hour: budget.MANUAL}})
            )
        await h.call("POST", "/spotify/search", status=429, json={"q": "x"})
        await Meter(h.sessions, workspace_id, automated=True).charge()

    run(scenario)


def test_public_profile_shows_only_what_the_owner_turned_on(tmp_path, monkeypatch):

    monkeypatch.setattr(settings, "public_profile_dir", str(tmp_path))
    png = BytesIO()
    Image.new("RGB", (640, 640), "#3366aa").save(png, "PNG")
    broken: set[str] = set()
    fetched: list[str] = []

    def covers(request):
        fetched.append(str(request.url))
        if str(request.url) in broken:
            return httpx.Response(404)
        return httpx.Response(200, content=png.getvalue())

    monkeypatch.setattr(profile_files, "cover_transport", httpx.MockTransport(covers))
    monkeypatch.setattr(profile_files, "COVER_HOSTS", ("i.scdn.test",))
    monkeypatch.setattr(profile_files, "failed", set())

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        titles = ("Tidal Lamps", "Paper Harbour", "Night Ferry")
        h.spotify.saved = [h.spotify.by_title(t)["id"] for t in titles]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        lamps, harbour, ferry = (ids[t] for t in titles)
        broken.add(desk["albums"][harbour]["image_url"])
        played = desk["open_spin_session_id"]
        for album in (lamps, harbour):
            await h.call("POST", "/spin-session/entries", json={"album_id": album})
        await h.call("PUT", "/spin-session/brief", json={"brief": "secret brief"})
        await h.call("POST", "/spotify/send")
        await h.call("POST", "/spin-session/next")
        rated = f"/spin-sessions/{played}/entries"
        await h.call("PATCH", f"{rated}/{lamps}", json={"stars": 5, "note": "hush"})
        await h.call("PATCH", f"{rated}/{harbour}", json={"stars": 1})
        await h.call("PATCH", f"/albums/{ferry}", json={"note": "private note"})
        # The open session, not sent yet, stays private.
        await h.call("POST", "/spin-session/entries", json={"album_id": ferry})

        # The test database keeps other runs' Workspaces, so addresses are unique.
        mine = uuid4().hex[:8]

        async def visit(handle, **headers):
            return await h.browser.get(f"/p/{handle}-{mine}", headers=headers)

        # Off: no page, the same 404 as an address that never existed.
        assert (await visit("matt")).status_code == 404
        assert list(tmp_path.glob("*.html")) == []
        await h.call("PUT", "/public-profile", status=422, json={
            "on": True, "handle": "", "name": "", "sections": []
        })  # fmt: skip
        await h.call("PUT", "/public-profile", status=422, json={
            "on": True, "handle": "../etc", "name": "", "sections": []
        })  # fmt: skip
        desk = await h.call("PUT", "/public-profile", json={
            "on": True, "handle": f"matt-{mine}", "name": "<b>Matt</b>",
            "sections": ["most_played", "session", "five_stars"],
        })  # fmt: skip
        await asyncio.gather(*profile_files.fetching.values())
        assert desk["public_profile"]["sections"] == [
            "session", "five_stars", "most_played"
        ]  # fmt: skip

        # Visitors read the file alone: a broken database changes nothing.
        async def no_database():
            raise AssertionError("a visitor opened the database")
            yield

        h.app.dependency_overrides[get_session] = no_database
        h.app.state.sessions = None
        page = await visit("matt")
        assert page.status_code == 200, page.text
        text = page.text
        for shown in ("Latest session", "Five stars", "Most played", "Tidal Lamps"):
            assert shown in text
        assert "&lt;b&gt;Matt&lt;/b&gt;" in text and "<b>Matt" not in text
        lineup = text.split("Five stars")[0]
        assert "Paper Harbour" in lineup and "Night Ferry" not in text
        five = text.split("Five stars")[1].split("Most played")[0]
        assert "Tidal Lamps" in five and "Paper Harbour" not in five
        for private in ("secret brief", "hush", "private note", "spotify", "<script"):
            assert private not in text.lower()
        assert page.headers["x-robots-tag"] == "noindex, nofollow"
        assert "default-src 'none'" in page.headers["content-security-policy"]
        assert "set-cookie" not in page.headers
        assert "img-src 'self'" in page.headers["content-security-policy"]
        # Lamps' cover is a saved copy; Harbour's failed, so it shows its genre.
        lamps_row = five.split("Tidal Lamps")[0].rsplit("<li>", 1)[1]
        cover = lamps_row.split('src="')[1].split('"')[0]
        assert cover.startswith("/p/covers/")
        harbour_row = lineup.split("Paper Harbour")[0].rsplit("<li>", 1)[1]
        assert "<img" not in harbour_row and 'class="dot tile' in harbour_row
        assert f'src="{cover}"' in lineup.split("Tidal Lamps")[0].rsplit("<li>", 1)[1]
        image = await h.browser.get(cover)
        assert image.headers["content-type"] == "image/jpeg"
        assert Image.open(BytesIO(image.content)).size == (160, 160)
        assert all(u.startswith("https://i.scdn.test/") for u in fetched)
        assert (await h.browser.get("/p/covers/../owners.jpg")).status_code == 404
        again = await visit("matt", **{"If-None-Match": page.headers["etag"]})
        assert again.status_code == 304
        assert (await visit("someone")).status_code == 404
        assert profile_files.read(f"../owners/{h.workspace}") is None

        # Sections off leave the page; turning it off deletes it at once.
        h.app.dependency_overrides.pop(get_session)
        h.app.state.sessions = h.sessions

        async def session_dependency():
            async with h.sessions() as db:
                yield db

        h.app.dependency_overrides[get_session] = session_dependency
        await h.call("PUT", "/public-profile", json={
            "on": True, "handle": f"matt-{mine}", "name": "Matt",
            "sections": ["most_played"],
        })  # fmt: skip
        text = (await visit("matt")).text
        assert "Most played" in text and "Latest session" not in text
        assert "Five stars" not in text
        await h.call("PUT", "/public-profile", json={
            "on": True, "handle": f"matt-m-{mine}", "name": "Matt", "sections": []
        })  # fmt: skip
        assert (await visit("matt")).status_code == 404
        assert (await visit("matt-m")).status_code == 200
        await h.call("PUT", "/public-profile", json={
            "on": False, "handle": f"matt-m-{mine}", "name": "Matt", "sections": []
        })  # fmt: skip
        assert (await visit("matt-m")).status_code == 404
        assert list(tmp_path.glob("*.html")) == []

    run(scenario)
