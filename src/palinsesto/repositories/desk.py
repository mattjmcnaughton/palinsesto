"""Read a Workspace's catalog and weeks; write catalog records."""

from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select

from palinsesto.domains import playlist_names as names
from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import album_artists, albums, artists, service_links
from palinsesto.models.connections import connections
from palinsesto.models.weeks import daily_mixes, log_entries, weeks


def today_in(time_zone: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(time_zone)).date()


def monday_of(day: date) -> date:
    return date.fromordinal(day.toordinal() - day.weekday())


async def rows(session, query):
    return (await session.execute(query)).mappings().all()


async def settings(session, workspace_id: int) -> tuple[dict, dict, str]:
    """The Workspace's mix settings, playlist names and time zone, in one read."""
    mix, policy, stored, time_zone = (
        await session.execute(
            select(
                workspaces.c.mix_settings,
                workspaces.c.policy,
                workspaces.c.playlist_names,
                workspaces.c.time_zone,
            ).where(workspaces.c.id == workspace_id)
        )
    ).one()
    return mix_settings_of(mix, policy), {**names.DEFAULTS, **stored}, time_zone


async def mix_settings(session, workspace_id: int) -> dict:
    return (await settings(session, workspace_id))[0]


async def playlist_names(session, workspace_id: int) -> dict:
    return (await settings(session, workspace_id))[1]


def kick_of(row, today: date) -> dict | None:
    """An album's kick while it holds, else None: a timed kick ends on its own."""
    if row["kicked_on"] is None:
        return None
    until = row["kicked_until"]
    if until is not None and until <= today:
        return None
    return {"on": row["kicked_on"].isoformat(), "until": until and until.isoformat()}


def mix_settings_of(stored: dict, policy: dict) -> dict:
    return {
        "guidance": "",
        "discovery": 50,
        "era": 50,
        "variety": 50,
        "album_length": 50,
        "track_length": 50,
        "hours": policy.get("min_hours", 4),
        **stored,
    }


def slots_of(row) -> dict:
    """The pinned opener and closer of a week or daily mix, as album UUIDs."""
    return {
        slot: row[f"{slot}_album_id"] and str(row[f"{slot}_album_id"])
        for slot in ("opener", "closer")
    }


async def load(session, workspace_id: int) -> dict:
    """Every record the desk shows, keyed by public UUID strings."""
    mix, named, time_zone = await settings(session, workspace_id)
    today = today_in(time_zone, datetime.now(UTC))
    links = await rows(
        session,
        select(service_links).where(service_links.c.workspace_id == workspace_id),
    )
    artist_rows = await rows(
        session, select(artists).where(artists.c.workspace_id == workspace_id)
    )
    artist_uuid = {r["id"]: str(r["uuid"]) for r in artist_rows}
    # Oldest added first: the record crate's "Recently added" reads this order.
    album_rows = await rows(
        session,
        select(albums)
        .where(albums.c.workspace_id == workspace_id)
        .order_by(albums.c.id),
    )
    album_uuid = {r["id"]: str(r["uuid"]) for r in album_rows}
    credit_rows = await rows(
        session,
        select(album_artists)
        .join(albums, albums.c.id == album_artists.c.album_id)
        .where(albums.c.workspace_id == workspace_id)
        .order_by(album_artists.c.position),
    )

    # Group once: scanning every row per record grows with the square of the data.
    linked: dict[tuple[str, int], list[dict]] = {}
    for r in links:
        column = "album_id" if r["album_id"] is not None else "artist_id"
        linked.setdefault((column, r[column]), []).append(
            {"service": r["service"], "ref": r["ref"], "matched_by": r["matched_by"]}
        )

    def links_of(column, key):
        return linked.get((column, key), [])

    credited: dict[int, list[str]] = {}
    for c in credit_rows:
        credited.setdefault(c["album_id"], []).append(artist_uuid[c["artist_id"]])

    week_rows = await rows(
        session,
        select(weeks)
        .where(weeks.c.workspace_id == workspace_id)
        .order_by(weeks.c.starts_on),
    )
    entry_rows = await rows(
        session,
        select(log_entries)
        .join(weeks, weeks.c.id == log_entries.c.week_id)
        .where(weeks.c.workspace_id == workspace_id)
        .order_by(log_entries.c.position),
    )
    entries_by_week: dict[int, list] = {}
    for e in entry_rows:
        entries_by_week.setdefault(e["week_id"], []).append(e)
    connection = (
        (
            await session.execute(
                select(connections).where(
                    connections.c.workspace_id == workspace_id,
                    connections.c.service == "spotify",
                )
            )
        )
        .mappings()
        .first()
    )
    return {
        "artists": {
            artist_uuid[r["id"]]: {
                "id": artist_uuid[r["id"]],
                "name": r["name"],
                "links": links_of("artist_id", r["id"]),
            }
            for r in artist_rows
        },
        "albums": {
            album_uuid[r["id"]]: {
                "id": album_uuid[r["id"]],
                "title": r["title"],
                "artist_ids": credited.get(r["id"], []),
                "released": r["released"].isoformat(),
                "label": r["label"],
                "tracks": r["tracks"],
                "seconds": r["seconds"],
                "genre": r["genre"],
                "upc": r["upc"],
                "image_url": r["image_url"],
                "note": r["note"],
                "links": links_of("album_id", r["id"]),
                "kicked": kick_of(r, today),
            }
            for r in album_rows
        },
        "mix_settings": mix,
        "playlist_names": named,
        "daily": {
            m["day"].isoformat(): {
                "album_ids": [str(a) for a in m["album_ids"]],
                "sent": m["sent"],
                "marks": m["marks"],
                **slots_of(m),
            }
            for m in await rows(
                session,
                select(daily_mixes).where(daily_mixes.c.workspace_id == workspace_id),
            )
        },
        "weeks": [
            {
                "id": str(w["uuid"]),
                "starts_on": w["starts_on"].isoformat(),
                "closed": w["closed_at"] is not None,
                "sent": w["sent"],
                "skipped": [str(s) for s in w["skipped"]],
                "brief": w["brief"],
                **slots_of(w),
                "entries": [
                    {
                        "album_id": album_uuid[e["album_id"]],
                        "lane": e["lane"],
                        "reason": e["reason"],
                        "verdict": e["verdict"],
                        "note": e["note"],
                        "feature": e["feature"],
                    }
                    for e in entries_by_week.get(w["id"], [])
                ],
            }
            for w in week_rows
        ],
        "connection": connection,
    }


async def album_id(session, workspace_id: int, album_uuid: UUID) -> int | None:
    return await session.scalar(
        select(albums.c.id).where(
            albums.c.workspace_id == workspace_id, albums.c.uuid == album_uuid
        )
    )


async def open_week(session, workspace_id: int):
    return (
        (
            await session.execute(
                select(weeks).where(
                    weeks.c.workspace_id == workspace_id, weeks.c.closed_at.is_(None)
                )
            )
        )
        .mappings()
        .first()
    )


async def linked(session, workspace_id: int, service: str, ref: str):
    """The catalog record (album_id, artist_id) a service ref is linked to."""
    return (
        (
            await session.execute(
                select(service_links.c.album_id, service_links.c.artist_id).where(
                    service_links.c.workspace_id == workspace_id,
                    service_links.c.service == service,
                    service_links.c.ref == ref,
                )
            )
        )
        .mappings()
        .first()
    )


async def artist_for(
    session, workspace_id: int, ref: str, name: str, service: str = "spotify"
) -> int:
    """The catalog artist for a Spotify (or MusicBrainz) artist, matched by
    link then name."""
    found = await linked(session, workspace_id, service, ref)
    if found:
        return found["artist_id"]
    artist = await session.scalar(
        select(artists.c.id)
        .where(
            artists.c.workspace_id == workspace_id,
            func.lower(artists.c.name) == name.lower(),
        )
        .order_by(artists.c.id)
        .limit(1)
    )
    if artist is None:
        artist = await session.scalar(
            insert(artists)
            .values(workspace_id=workspace_id, name=name[:300])
            .returning(artists.c.id)
        )
    has_link = await session.scalar(
        select(service_links.c.id).where(
            service_links.c.artist_id == artist, service_links.c.service == service
        )
    )
    if not has_link:
        await session.execute(
            insert(service_links).values(
                workspace_id=workspace_id,
                artist_id=artist,
                service=service,
                ref=ref,
                matched_by="import",
            )
        )
    return artist


async def kicked_twin(
    session, workspace_id: int, title: str, lead_artist: str, upc: str | None
) -> tuple[date, date | None] | None:
    """The kick of an album already kicked out that this one duplicates, by UPC
    or by title and lead artist, so an import under a new ID stays out too."""
    same = (func.lower(albums.c.title) == title.lower()) & (
        func.lower(artists.c.name) == lead_artist.lower()
    )
    if upc:
        same = same | (albums.c.upc == upc)
    found = (
        await session.execute(
            select(albums.c.kicked_on, albums.c.kicked_until)
            .join(
                album_artists,
                (album_artists.c.album_id == albums.c.id)
                & (album_artists.c.position == 0),
            )
            .join(artists, artists.c.id == album_artists.c.artist_id)
            .where(
                albums.c.workspace_id == workspace_id,
                albums.c.kicked_on.is_not(None),
                same,
            )
            .order_by(albums.c.kicked_on.desc())
            .limit(1)
        )
    ).first()
    return (found[0], found[1]) if found else None
