"""Read a Workspace's Library and spin sessions; write Library records."""

import re
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import String, any_, bindparam, func, insert, select
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by

from palinsesto.domains import generate, profile
from palinsesto.models.accounts import workspaces
from palinsesto.models.connections import connections
from palinsesto.models.discovery import SHOWN, discoveries
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.spin_sessions import (
    spin_entries,
    spin_sessions,
    upcoming_sessions,
)


def today_in(time_zone: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(time_zone)).date()


def monday_of(day: date) -> date:
    return date.fromordinal(day.toordinal() - day.weekday())


async def rows(session, query):
    return (await session.execute(query)).mappings().all()


async def settings(
    session, workspace_id: int
) -> tuple[dict, dict, str, int, dict, dict, list[dict]]:
    """The open session's Tune (the Workspace's with the day's own sliders
    over it), playlist names, time zone, how many Discover albums wait, the
    public profile, the Workspace's own Tune and the upcoming sessions, in
    one read."""
    waiting = (
        select(func.count())
        .select_from(discoveries)
        .where(
            discoveries.c.workspace_id == workspace_id,
            SHOWN,
        )
        .scalar_subquery()
    )
    days_tune = (
        select(spin_sessions.c.tune)
        .where(
            spin_sessions.c.workspace_id == workspace_id,
            spin_sessions.c.closed_at.is_(None),
        )
        .scalar_subquery()
    )
    upcoming = (
        select(
            func.jsonb_agg(
                aggregate_order_by(
                    func.jsonb_build_object(
                        "starts_on",
                        upcoming_sessions.c.starts_on,
                        "brief",
                        upcoming_sessions.c.brief,
                        "tune",
                        upcoming_sessions.c.tune,
                    ),
                    upcoming_sessions.c.starts_on,
                )
            )
        )
        .where(upcoming_sessions.c.workspace_id == workspace_id)
        .scalar_subquery()
    )
    tuned, rules, stored, time_zone, discover_waiting, public, own, ahead = (
        await session.execute(
            select(
                workspaces.c.mix_settings,
                workspaces.c.policy,
                workspaces.c.playlist_names,
                workspaces.c.time_zone,
                waiting,
                workspaces.c.public_profile,
                days_tune,
                upcoming,
            ).where(workspaces.c.id == workspace_id)
        )
    ).one()
    usual = tune_of(tuned, rules)
    return (
        {**usual, **(own or {})},
        stored,
        time_zone,
        discover_waiting,
        public,
        usual,
        ahead or [],
    )


async def tune(session, workspace_id: int) -> dict:
    """The open session's Tune: the Workspace's, with the day's own sliders."""
    return (await settings(session, workspace_id))[0]


async def playlist_names(session, workspace_id: int) -> dict:
    """The stored templates, old ones included (domains/playlist_names)."""
    return (await settings(session, workspace_id))[1]


def kick_of(row, today: date) -> dict | None:
    """An album's kick while it holds, else None: a timed kick ends on its own."""
    if row["kicked_on"] is None:
        return None
    until = row["kicked_until"]
    if until is not None and until <= today:
        return None
    return {"on": row["kicked_on"].isoformat(), "until": until and until.isoformat()}


def again_of(row, today: date) -> dict:
    """An album's Play again soon, Must include or Keep all week, with the
    last day Keep all week holds; a Keep all week past it reads as no mark."""
    again, on = row["again"], row["again_on"]
    until = on + timedelta(days=generate.WEEK_DAYS - 1) if again == "week" else None
    if until is not None and until < today:
        again = on = until = None
    return {
        "again": again,
        "again_on": on and on.isoformat(),
        "again_until": until and until.isoformat(),
    }


def tune_of(stored: dict, rules: dict) -> dict:
    """Tune as the `mix_settings` column stores it, with its defaults; `rules`
    is the stored `policy` column, whose `min_hours` key is unchanged."""
    return {
        "guidance": "",
        "discovery": 50,
        "era": 50,
        "variety": 50,
        "album_length": 50,
        "track_length": 50,
        "hours": rules.get("min_hours", 4),
        **stored,
    }


def pins_of(row, entries, album_uuid) -> list[str]:
    """The session's pinned albums, as album UUIDs in lineup order. A stored
    opener or closer, from before row pins, counts as pinned."""
    legacy = {str(row[f"{slot}_album_id"]) for slot in ("opener", "closer")}
    return [
        album_uuid[e["album_id"]]
        for e in entries
        if e["pinned"] or album_uuid[e["album_id"]] in legacy
    ]


async def load(session, workspace_id: int) -> dict:
    """Every record the desk shows, keyed by public UUID strings."""
    tuned, named, time_zone, discover_waiting, public, usual, ahead = await settings(
        session, workspace_id
    )
    today = today_in(time_zone, datetime.now(UTC))
    links = await rows(
        session,
        select(service_links).where(service_links.c.workspace_id == workspace_id),
    )
    artist_rows = await rows(
        session, select(artists).where(artists.c.workspace_id == workspace_id)
    )
    artist_uuid = {r["id"]: str(r["uuid"]) for r in artist_rows}
    # Oldest added first: the Library's "Recently added" reads this order.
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
    credited_ids: dict[int, list[int]] = {}
    for c in credit_rows:
        credited.setdefault(c["album_id"], []).append(artist_uuid[c["artist_id"]])
        credited_ids.setdefault(c["album_id"], []).append(c["artist_id"])

    # The open session last; the history in the order played before it.
    session_rows = await rows(
        session,
        select(spin_sessions)
        .where(spin_sessions.c.workspace_id == workspace_id)
        .order_by(
            spin_sessions.c.closed_at.is_(None),
            spin_sessions.c.starts_on,
            spin_sessions.c.id,
        ),
    )
    entry_rows = await rows(
        session,
        select(spin_entries)
        .join(spin_sessions, spin_sessions.c.id == spin_entries.c.session_id)
        .where(spin_sessions.c.workspace_id == workspace_id)
        .order_by(spin_entries.c.position),
    )
    entries_by_session: dict[int, list] = {}
    for e in entry_rows:
        entries_by_session.setdefault(e["session_id"], []).append(e)
    marks = artist_marks(
        artist_rows, session_rows, entries_by_session, credited_ids, time_zone
    )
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
                **marks[r["id"]],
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
                **again_of(r, today),
            }
            for r in album_rows
        },
        "tune": tuned,
        "usual_tune": usual,
        "upcoming_sessions": ahead,
        "playlist_names": named,
        "discover_waiting": discover_waiting,
        "public_profile": profile.settings_of(public),
        "spin_sessions": [
            session_of(w, entries_by_session.get(w["id"], []), album_uuid)
            for w in session_rows
        ],
        "connection": connection,
    }


# Verdicts from before stars, read as stars; the album's own stars win.
VERDICT_STARS = {"favourite": 5, "keep": 4, "neutral": 3, "not_for_me": 1}
# What a verdict from before stars said about the artist. Neutral said nothing.
VERDICT_MARKS = {"favourite": None, "keep": "favourite", "not_for_me": "blocked"}


def stars_of(entry) -> int | None:
    if entry["stars"] is not None or entry["missed"]:
        return entry["stars"]
    return VERDICT_STARS.get(entry["verdict"])


def artist_marks(
    artist_rows, session_rows, entries_by_session, credited, time_zone: str
) -> dict:
    """Each artist's mark and the day it was set. One the owner set stands;
    otherwise the artist's latest verdict from before stars, Neutral aside, so
    an artist rated Not for me stays blocked and a kept one stays a favourite."""
    legacy: dict[int, tuple[str | None, str]] = {}
    for w in sorted(
        (w for w in session_rows if w["closed_at"] is not None),
        key=lambda w: (w["starts_on"], w["id"]),
    ):
        for e in entries_by_session.get(w["id"], ()):
            if e["verdict"] in VERDICT_MARKS:
                for artist in credited.get(e["album_id"], ()):
                    legacy[artist] = (
                        VERDICT_MARKS[e["verdict"]],
                        w["starts_on"].isoformat(),
                    )
    marks = {}
    for r in artist_rows:
        if r["marked_at"] is not None:
            mark = r["mark"]
            on = today_in(time_zone, r["marked_at"]).isoformat()
        else:
            mark, on = legacy.get(r["id"], (None, None))
        marks[r["id"]] = {"mark": mark, "marked_on": on if mark else None}
    return marks


def played(row, entries) -> bool:
    """Closed after it was sent to Spotify: only then is it in History and
    are its albums played. A closed session rated without a send, copied
    from before Send or rated before this rule, counts too, so no stars go."""
    return row["closed_at"] is not None and (
        row["sent"] is not None
        or any(stars_of(e) is not None or e["missed"] for e in entries)
    )


def session_of(row, entries, album_uuid: dict[int, str]) -> dict:
    """A session as `load` shows it, from its row and its entry rows in order."""
    return {
        "id": str(row["uuid"]),
        "starts_on": row["starts_on"].isoformat(),
        "name": row["name"],
        "closed": row["closed_at"] is not None,
        "played": played(row, entries),
        "finalized": row["finalized_at"] is not None,
        "sent": row["sent"],
        "skipped": [str(s) for s in row["skipped"]],
        "brief": row["brief"],
        "tune": row["tune"],
        "pinned": pins_of(row, entries, album_uuid),
        "entries": [
            {
                "album_id": album_uuid[e["album_id"]],
                "lane": e["lane"],
                "reason": e["reason"],
                "stars": stars_of(e),
                "missed": e["missed"],
                "note": e["note"],
                "feature": e["feature"],
            }
            for e in entries
        ],
    }


async def album_id(session, workspace_id: int, album_uuid: UUID) -> int | None:
    return await session.scalar(
        select(albums.c.id).where(
            albums.c.workspace_id == workspace_id, albums.c.uuid == album_uuid
        )
    )


async def open_session(session, workspace_id: int):
    return (
        (
            await session.execute(
                select(spin_sessions).where(
                    spin_sessions.c.workspace_id == workspace_id,
                    spin_sessions.c.closed_at.is_(None),
                )
            )
        )
        .mappings()
        .first()
    )


async def linked_each(
    session, workspace_id: int, service: str, refs
) -> dict[str, int | None]:
    """The Library album each of these service refs is linked to, in one read;
    refs without a link are left out."""
    refs = list(set(refs))
    if not refs:
        return {}
    rows = await session.execute(
        select(service_links.c.ref, service_links.c.album_id).where(
            service_links.c.workspace_id == workspace_id,
            service_links.c.service == service,
            service_links.c.ref == any_(bindparam("refs", refs, type_=ARRAY(String))),
        )
    )
    return dict(rows.tuples().all())


async def linked(session, workspace_id: int, service: str, ref: str):
    """The Library record (album_id, artist_id) a service ref is linked to."""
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
    """The Library artist for a Spotify (or MusicBrainz) artist, matched by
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


# Edition notes that make another copy of the same album: "(Deluxe Edition)",
# "[Explicit]", " - 2011 Remaster". Other notes, such as "(Live)", "(Vol. 2)"
# or "(Taylor's Version)", name a different album and stay.
EDITION = re.compile(
    r"\s*[\(\[][^\)\]]*\b(remaster\w*|deluxe|edition|expanded|anniversary|bonus"
    r"|explicit|clean|mono|stereo|reissue)\b[^\)\]]*[\)\]]"
    r"|\s+-\s+.*\b(remaster\w*|deluxe|edition|expanded|anniversary|mono|stereo)\b.*$",
    re.IGNORECASE,
)


def album_key(title: str) -> str:
    """A title reduced to letters and digits without edition notes, so every
    copy of one album shares it."""
    return re.sub(r"[^0-9a-z]+", "", EDITION.sub("", title).casefold())


async def twin(
    session,
    workspace_id: int,
    title: str,
    names: list[str],
    *,
    upc: str | None = None,
    mbid: str | None = None,
) -> int | None:
    """The Library album this one is another copy of, or None when it is new:
    the one linked to the same MusicBrainz release group, else one with the
    same UPC, else the oldest with the same title, edition notes aside, and
    the same credited artists, so another recording of a work stays apart.
    Reads only the albums of these artists."""
    if mbid:
        found = await linked(session, workspace_id, "musicbrainz", mbid)
        if found and found["album_id"]:
            return found["album_id"]
    lowered = sorted({n.lower() for n in names})
    near = (
        select(album_artists.c.album_id)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(
            artists.c.workspace_id == workspace_id,
            func.lower(artists.c.name).in_(lowered),
        )
    )
    same = albums.c.id.in_(near)
    if upc:
        same = same | (albums.c.upc == upc)
    rows = (
        await session.execute(
            select(
                albums.c.id,
                albums.c.title,
                albums.c.upc,
                func.array_agg(func.lower(artists.c.name)).label("names"),
            )
            .join(album_artists, album_artists.c.album_id == albums.c.id)
            .join(artists, artists.c.id == album_artists.c.artist_id)
            .where(albums.c.workspace_id == workspace_id, same)
            .group_by(albums.c.id)
            .order_by(albums.c.id)
        )
    ).all()
    key, credited = album_key(title), set(lowered)
    return next((r.id for r in rows if upc and r.upc == upc), None) or next(
        (
            r.id
            for r in rows
            if key and album_key(r.title) == key and set(r.names) == credited
        ),
        None,
    )
