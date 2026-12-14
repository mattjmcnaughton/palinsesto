"""SQL statements per request: pinned, and flat as a Workspace's history grows.

In production each statement is a round trip to Neon (about 30 ms), so a request's
statement count is most of its time. A change to BUDGET should be deliberate.
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import event, insert, select

from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import album_artists, albums, artists, service_links
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from tests.integration.test_desk_api import run

BUDGET = {
    "GET /api/auth/session": 3,
    # A fixed read for Workspace tuning, one for the Producer's Picks and one
    # for the drafted Picks in the Picks lane, regardless of size.
    "GET /desk": 15,
    "POST /session/move": 20,
    "DELETE /session/entries": 21,
}


async def seed(h, closed: int, per_session: int) -> None:
    """A synthetic desk: closed weeks in the log book and a full open week."""
    n_albums = (closed + 1) * per_session
    async with h.sessions() as db, db.begin():
        ws = await db.scalar(
            select(workspaces.c.id).where(workspaces.c.uuid == h.workspace)
        )
        artist = await db.scalar(
            insert(artists)
            .values(workspace_id=ws, name="Synthetic Artist")
            .returning(artists.c.id)
        )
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
            [{"album_id": a, "artist_id": artist, "position": 0} for a in album_ids],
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
                }
                for k, w in enumerate(week_ids)
                for p in range(per_session)
            ],
        )


async def costs(h, closed: int, per_session: int) -> dict[str, int]:
    await h.provision()
    await h.sign_in()
    await seed(h, closed, per_session)
    first = (await h.call("GET", "/desk"))["spin_sessions"][-1]["entries"][0][
        "album_id"
    ]
    statements = 0

    def count(*_):
        nonlocal statements
        statements += 1

    requests = {
        "GET /api/auth/session": lambda: h.browser.get("/api/auth/session"),
        "GET /desk": lambda: h.call("GET", "/desk"),
        "POST /session/move": lambda: h.call(
            "POST", "/spin-session/move", json={"album_id": first, "to": per_session}
        ),
        "DELETE /session/entries": lambda: h.call(
            "DELETE", f"/spin-session/entries/{first}"
        ),
    }
    found = {}
    event.listen(h.engine.sync_engine, "before_cursor_execute", count)
    for name, request in requests.items():
        statements = 0
        await request()
        found[name] = statements
    event.remove(h.engine.sync_engine, "before_cursor_execute", count)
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
