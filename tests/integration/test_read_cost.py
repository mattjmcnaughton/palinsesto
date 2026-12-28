"""SQL statements per request: pinned, and flat as a Workspace's history grows.

In production each statement is a round trip to Neon (about 30 ms), so a request's
statement count is most of its time. A change to BUDGET should be deliberate.
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import event, insert, select

from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from tests.integration.test_desk_api import run

BUDGET = {
    "GET /api/auth/session": 3,
    # A fixed read for Workspace tuning, one for the Maestro's Picks and one
    # for the drafted Picks in the Picks lane, regardless of size.
    "GET /desk": 15,
    # What the browser polls every few seconds while a job runs.
    "GET /jobs": 4,
    "POST /session/move": 20,
    "DELETE /session/entries": 21,
    # The desk is read once, before the change, and the new entries go in with
    # one statement however many there are.
    "PUT /session/lineup": 23,
    "POST /session/generate": 21,
}


async def seed(h, closed: int, per_session: int) -> None:
    """A synthetic desk: closed weeks in the history and a full open week."""
    n_albums = (closed + 1) * per_session
    async with h.sessions() as db, db.begin():
        ws = await db.scalar(
            select(workspaces.c.id).where(workspaces.c.uuid == h.workspace)
        )
        # One artist each, so Generate can add more than one album.
        artist_ids = (
            await db.execute(
                insert(artists).returning(artists.c.id),
                [
                    {"workspace_id": ws, "name": f"Synthetic Artist {i}"}
                    for i in range(n_albums)
                ],
            )
        ).scalars()
        album_ids = (
            await db.execute(
                insert(albums).returning(albums.c.id),
                [
                    {
                        "workspace_id": ws,
                        "title": f"Album {i}",
                        "released": date(2001, 1, 1),
                        "tracks": 8,
                        "seconds": 2400,
                        "genre": "jazz",
                    }
                    for i in range(n_albums)
                ],
            )
        ).scalars()
        album_ids = list(album_ids)
        await db.execute(
            insert(album_artists),
            [
                {"album_id": a, "artist_id": r, "position": 0}
                for a, r in zip(album_ids, artist_ids, strict=True)
            ],
        )
        await db.execute(
            insert(service_links),
            [
                {
                    "workspace_id": ws,
                    "album_id": a,
                    "service": "spotify",
                    "ref": f"spotify:album:{a}",
                    "matched_by": "import",
                }
                for a in album_ids
            ],
        )
        today = datetime.now(UTC).date()
        monday = today - timedelta(days=today.weekday())
        week_ids = (
            await db.execute(
                insert(spin_sessions).returning(spin_sessions.c.id),
                [
                    {
                        "workspace_id": ws,
                        "starts_on": monday - timedelta(weeks=closed - k),
                        "closed_at": None if k == closed else datetime.now(UTC),
                    }
                    for k in range(closed + 1)
                ],
            )
        ).scalars()
        await db.execute(
            insert(spin_entries),
            [
                {
                    "session_id": w,
                    "album_id": album_ids[k * per_session + p],
                    "position": p,
                    "lane": "manual",
                    "reason": "Added by hand.",
                    # The open week's second and third albums play as a Feature.
                    "feature": "Side by side" if k == closed and p in (1, 2) else None,
                }
                for k, w in enumerate(week_ids)
                for p in range(per_session)
            ],
        )


async def costs(h, closed: int, per_session: int) -> dict[str, int]:
    await h.provision()
    await h.sign_in()
    await seed(h, closed, per_session)
    desk = await h.call("GET", "/desk")
    first, featured, _ = (
        e["album_id"] for e in desk["spin_sessions"][-1]["entries"][:3]
    )
    # The oldest closed week's albums, new to the lineup: 3 or 12 of them.
    history = [e["album_id"] for e in desk["spin_sessions"][0]["entries"]]
    statements = 0

    def count(*_):
        nonlocal statements
        statements += 1

    async def clear():
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": []})

    # Keeps one of the Feature's albums, so the Feature dissolves, and pins it.
    lineup = {"album_ids": [featured, *history], "pinned": [featured]}
    requests = {
        "GET /api/auth/session": lambda: h.browser.get("/api/auth/session"),
        "GET /desk": lambda: h.call("GET", "/desk"),
        "GET /jobs": lambda: h.call("GET", "/jobs"),
        "POST /session/move": lambda: h.call(
            "POST", "/spin-session/move", json={"album_id": first, "to": per_session}
        ),
        "DELETE /session/entries": lambda: h.call(
            "DELETE", f"/spin-session/entries/{first}"
        ),
        "PUT /session/lineup": lambda: h.call(
            "PUT", "/spin-session/lineup", json=lineup
        ),
        "POST /session/generate": lambda: h.call("POST", "/spin-session/generate"),
    }
    found = {}
    for name, request in requests.items():
        if name == "POST /session/generate":
            await clear()
        statements = 0
        event.listen(h.engine.sync_engine, "before_cursor_execute", count)
        answer = await request()
        event.remove(h.engine.sync_engine, "before_cursor_execute", count)
        found[name] = statements
        if name in ("PUT /session/lineup", "POST /session/generate"):
            # These answer without reading the desk again: the same desk.
            assert answer == await h.call("GET", "/desk"), name
            on_desk = answer["spin_sessions"][-1]
            assert len(on_desk["entries"]) > 1, name
        if name == "PUT /session/lineup":
            assert on_desk["pinned"] == [featured]
            assert [e["album_id"] for e in on_desk["entries"]] == lineup["album_ids"]
            assert {e["feature"] for e in on_desk["entries"]} == {None}
    return found


def test_statements_per_request_do_not_grow_with_history():
    found = {}

    async def small(h):
        found["small"] = await costs(h, closed=1, per_session=3)

    async def large(h):
        found["large"] = await costs(h, closed=30, per_session=12)

    run(small)
    run(large)
    assert found["small"] == BUDGET
    assert found["large"] == BUDGET


async def unchanged_sync(h, n: int) -> int:
    """Statements for a sync after the last one, with nothing new on Spotify."""
    from tests.fakes import spotify_server as spotify
    from tests.integration.test_desk_api import CREDENTIALS

    await h.provision()
    await h.sign_in()
    await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
    await h.connect_spotify()
    fake = h.spotify
    titles = [f"Synthetic Record {i}" for i in range(n)]
    for title in titles:
        album = spotify.album_object(
            title, ["Synthetic Band"], "2001-01-01", [200, 210], None
        )
        fake.albums[album["id"]] = album
    fake.saved = [fake.by_title(t)["id"] for t in titles]
    fake.add_playlist("Synthetic Mix", [(t, k) for t in titles for k in (0, 1)])
    await h.call("POST", "/spotify/sync", status=202)
    first = (await h.run_jobs())["sync"]
    assert first["state"] == "succeeded", first

    statements = 0

    def count(*_):
        nonlocal statements
        statements += 1

    await h.call("POST", "/spotify/sync", status=202)
    event.listen(h.engine.sync_engine, "before_cursor_execute", count)
    second = (await h.run_jobs())["sync"]
    event.remove(h.engine.sync_engine, "before_cursor_execute", count)
    assert second["state"] == "succeeded", second
    return statements


def test_an_unchanged_sync_reads_links_once_however_large_the_library():
    found = {}

    async def small(h):
        found["small"] = await unchanged_sync(h, 2)

    async def large(h):
        found["large"] = await unchanged_sync(h, 40)

    run(small)
    run(large)
    assert found["small"] == found["large"], found
