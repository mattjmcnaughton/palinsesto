"""SQL statements per request: pinned, and flat as a Workspace's history grows.

In production each statement is a round trip to Neon (about 30 ms), so a request's
statement count is most of its time. A change to BUDGET should be deliberate.
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import event, insert, select

from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import album_artists, albums, artists, service_links
from palinsesto.models.weeks import log_entries, weeks
from tests.integration.test_desk_api import run

BUDGET = {
    "GET /api/auth/session": 3,
    # Two fixed reads for daily mixes and Workspace tuning, one for the
    # Producer's Picks and one for the drafted Picks in the Picks lane,
    # regardless of size.
    "GET /desk": 16,
    "POST /log/move": 21,
    "DELETE /log/entries": 22,
}


async def seed(h, closed_weeks: int, per_week: int) -> None:
    """A synthetic desk: closed weeks in the log book and a full open week."""
    n_albums = (closed_weeks + 1) * per_week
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
                insert(weeks).returning(weeks.c.id),
                [
                    {
                        "workspace_id": ws,
                        "starts_on": monday - timedelta(weeks=closed_weeks - k),
                        "closed_at": None if k == closed_weeks else datetime.now(UTC),
                    }
                    for k in range(closed_weeks + 1)
                ],
            )
        ).scalars()
        await db.execute(
            insert(log_entries),
            [
                {
                    "week_id": w,
                    "album_id": album_ids[k * per_week + p],
                    "position": p,
                    "lane": "manual",
                    "reason": "Added by hand.",
                }
                for k, w in enumerate(week_ids)
                for p in range(per_week)
            ],
        )


async def costs(h, closed_weeks: int, per_week: int) -> dict[str, int]:
    await h.provision()
    await h.sign_in()
    await seed(h, closed_weeks, per_week)
    first = (await h.call("GET", "/desk"))["weeks"][-1]["entries"][0]["album_id"]
    statements = 0

    def count(*_):
        nonlocal statements
        statements += 1

    requests = {
        "GET /api/auth/session": lambda: h.browser.get("/api/auth/session"),
        "GET /desk": lambda: h.call("GET", "/desk"),
        "POST /log/move": lambda: h.call(
            "POST", "/log/move", json={"album_id": first, "to": per_week}
        ),
        "DELETE /log/entries": lambda: h.call("DELETE", f"/log/entries/{first}"),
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
        found["small"] = await costs(h, closed_weeks=1, per_week=3)

    async def large(h):
        found["large"] = await costs(h, closed_weeks=30, per_week=12)

    run(small)
    run(large)
    assert found["small"] == BUDGET
    assert found["large"] == BUDGET
