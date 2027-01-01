"""Find the albums a Library holds more than once, and merge each into one.

Copies are albums whose titles match with edition notes aside
(`repo.album_key`) and that have the same credited artists, or that share a
UPC. The
copy kept is the plain edition (no edition note in its title), then one with
a Spotify link, the fewest tracks, a MusicBrainz link, a genre, the oldest.
Merging moves every session entry, star, note, Pick, Discover card, sync
record, service link the kept copy lacks, mark on the album and stored album
ID onto it, then deletes the other copies. A
single or EP beside the album (at most 3 tracks) is listed but never merged.

Imports stop making new copies through `repo.twin`; this is for the ones
made before it.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import Text, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.models.connections import sync_imports
from palinsesto.models.discovery import discoveries
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.maestro import messages, picks, prep_sheets, proposals
from palinsesto.models.spin_sessions import refine_turns, spin_entries, spin_sessions
from palinsesto.repositories.desk import album_key

SHORT_TRACKS = 3
# Columns that hold album UUIDs inside JSON: a sent lineup, Refine drafts,
# proposals, Maestro drafts and Prep.
JSON_COLUMNS = (
    spin_sessions.c.sent,
    refine_turns.c.draft,
    proposals.c.input,
    proposals.c.display,
    messages.c.drafted,
    prep_sheets.c.content,
)


@dataclass
class Copy:
    id: int
    uuid: str
    title: str
    tracks: int
    upc: str | None
    genre: str
    artists: list[str]
    links: dict[str, str] = field(default_factory=dict)
    entries: int = 0
    rated: int = 0
    came_from: str = "other"

    def rank(self):
        # The plain edition first, since Send plays every track of the copy
        # kept; history moves onto it, so it never decides.
        return (
            album_key(self.title) != _plain(self.title),
            "spotify" not in self.links,
            self.tracks,
            "musicbrainz" not in self.links,
            self.genre == "unsorted",
            self.id,
        )


def _plain(title: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", title.casefold())


@dataclass
class Group:
    keep: Copy
    merge: list[Copy]
    short: list[Copy]
    cause: str


def _cause(keep: Copy, merge: list[Copy]) -> str:
    """Why these copies exist, in the words of the report."""
    every = [keep, *merge]
    if len({c.title.casefold().strip() for c in every}) > 1:
        return "edition"
    if all("spotify" in c.links for c in every):
        return "spotify_ids"
    return "two_paths"


async def find(session, workspace_id: int) -> list[Group]:
    """Every album held more than once, in a few reads whatever the size."""
    rows = (
        await session.execute(
            select(
                albums.c.id,
                albums.c.uuid,
                albums.c.title,
                albums.c.tracks,
                albums.c.upc,
                albums.c.genre,
            )
            .where(albums.c.workspace_id == workspace_id)
            .order_by(albums.c.id)
        )
    ).all()
    copies = {
        r.id: Copy(r.id, str(r.uuid), r.title, r.tracks, r.upc, r.genre, [])
        for r in rows
    }
    for album_id, name in await session.execute(
        select(album_artists.c.album_id, artists.c.name)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(artists.c.workspace_id == workspace_id)
        .order_by(album_artists.c.album_id, album_artists.c.position)
    ):
        copies[album_id].artists.append(name)
    for album_id, service, ref in await session.execute(
        select(
            service_links.c.album_id, service_links.c.service, service_links.c.ref
        ).where(
            service_links.c.workspace_id == workspace_id,
            service_links.c.album_id.is_not(None),
        )
    ):
        copies[album_id].links[service] = ref
    for album_id, entries, rated in await session.execute(
        select(
            spin_entries.c.album_id,
            func.count(),
            func.count().filter(
                spin_entries.c.stars.is_not(None) | spin_entries.c.verdict.is_not(None)
            ),
        )
        .join(spin_sessions, spin_sessions.c.id == spin_entries.c.session_id)
        .where(spin_sessions.c.workspace_id == workspace_id)
        .group_by(spin_entries.c.album_id)
    ):
        copies[album_id].entries, copies[album_id].rated = entries, rated
    for album_id, source in await session.execute(
        select(sync_imports.c.album_id, sync_imports.c.source).where(
            sync_imports.c.workspace_id == workspace_id
        )
    ):
        copies[album_id].came_from = f"sync_{source}"
    for (album_id,) in await session.execute(
        select(discoveries.c.album_id).where(
            discoveries.c.workspace_id == workspace_id,
            discoveries.c.album_id.is_not(None),
        )
    ):
        copies[album_id].came_from = "discover"
    for c in copies.values():
        if c.came_from == "other" and "spotify" not in c.links:
            c.came_from = "musicbrainz"

    # Union copies sharing a title key and an artist, or a UPC.
    parent = {i: i for i in copies}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first: dict[tuple, int] = {}
    for c in copies.values():
        key = album_key(c.title)
        credited = ",".join(sorted({a.casefold() for a in c.artists}))
        marks = [("t", key, credited)] if key and credited else []
        if c.upc:
            marks.append(("u", c.upc, ""))
        for mark in marks:
            if mark in first:
                parent[root(c.id)] = root(first[mark])
            else:
                first[mark] = c.id
    together: dict[int, list[Copy]] = defaultdict(list)
    for c in copies.values():
        together[root(c.id)].append(c)

    groups = []
    for members in together.values():
        if len(members) < 2:
            continue
        full = [c for c in members if c.tracks > SHORT_TRACKS]
        short = [c for c in members if c not in full]
        if not full:
            continue
        full.sort(key=Copy.rank)
        keep, merge = full[0], full[1:]
        if not merge and not short:
            continue
        cause = _cause(keep, merge) if merge else "single_or_ep"
        groups.append(Group(keep, merge, short, cause))
    return groups


async def merge(session, workspace_id: int, group: Group) -> None:
    """Fold each copy in `group.merge` into `group.keep`. Caller owns the
    transaction and holds the Workspace lock."""
    keep = group.keep.id
    for gone in group.merge:
        # Entries: one per session; where both copies were in one session the
        # kept entry takes the other's stars, Missed and note when it has none.
        kept_in = {
            s: e
            for s, e in await session.execute(
                select(spin_entries.c.session_id, spin_entries.c.id).where(
                    spin_entries.c.album_id == keep
                )
            )
        }
        for entry in (
            (
                await session.execute(
                    select(spin_entries).where(spin_entries.c.album_id == gone.id)
                )
            )
            .mappings()
            .all()
        ):
            if entry["session_id"] not in kept_in:
                await session.execute(
                    update(spin_entries)
                    .where(spin_entries.c.id == entry["id"])
                    .values(album_id=keep)
                )
                continue
            other = spin_entries.c
            await session.execute(
                update(spin_entries)
                .where(
                    other.id == kept_in[entry["session_id"]],
                    other.stars.is_(None),
                    other.missed.is_(False),
                    other.verdict.is_(None),
                )
                .values(
                    stars=entry["stars"],
                    missed=entry["missed"],
                    verdict=entry["verdict"],
                )
            )
            if entry["note"]:
                note = await session.scalar(
                    select(other.note).where(other.id == kept_in[entry["session_id"]])
                )
                await session.execute(
                    update(spin_entries)
                    .where(other.id == kept_in[entry["session_id"]])
                    .values(note="\n".join(n for n in (note, entry["note"]) if n))
                )
            await session.execute(
                delete(spin_entries).where(spin_entries.c.id == entry["id"])
            )

        # A Pick per album: the kept one stays, taking Up next.
        kept_pick = await session.scalar(
            select(picks.c.id).where(
                picks.c.workspace_id == workspace_id, picks.c.album_id == keep
            )
        )
        if kept_pick is None:
            await session.execute(
                update(picks).where(picks.c.album_id == gone.id).values(album_id=keep)
            )
        else:
            up_next = await session.scalar(
                select(picks.c.up_next).where(picks.c.album_id == gone.id)
            )
            if up_next:
                await session.execute(
                    update(picks).where(picks.c.id == kept_pick).values(up_next=True)
                )
            await session.execute(delete(picks).where(picks.c.album_id == gone.id))

        for table in (discoveries, sync_imports):
            await session.execute(
                update(table).where(table.c.album_id == gone.id).values(album_id=keep)
            )
        await session.execute(
            update(service_links)
            .where(
                service_links.c.album_id == gone.id,
                service_links.c.service.not_in(
                    select(service_links.c.service).where(
                        service_links.c.album_id == keep
                    )
                ),
            )
            .values(album_id=keep)
        )

        # The album's own marks: a kick, an ask to come back, a genre, a note.
        kept, other = (
            (
                await session.execute(
                    select(albums).where(albums.c.id.in_([keep, gone.id]))
                )
            )
            .mappings()
            .all()
        )
        if kept["id"] != keep:
            kept, other = other, kept
        values = {
            name: other[name]
            for name in ("label", "upc", "image_url")
            if kept[name] is None and other[name] is not None
        }
        if kept["genre"] == "unsorted" and other["genre"] != "unsorted":
            values["genre"] = other["genre"]
        if other["note"]:
            values["note"] = "\n".join(n for n in (kept["note"], other["note"]) if n)
        if kept["kicked_on"] is None and other["kicked_on"] is not None:
            values |= {k: other[k] for k in ("kicked_on", "kicked_until")}
        if kept["again"] is None and other["again"] is not None:
            values |= {k: other[k] for k in ("again", "again_on")}
        if values:
            await session.execute(
                update(albums).where(albums.c.id == keep).values(values)
            )

        # Album IDs stored as UUIDs: old pins, and inside JSON.
        for column in (
            spin_sessions.c.opener_album_id,
            spin_sessions.c.closer_album_id,
        ):
            await session.execute(
                update(spin_sessions)
                .where(column == gone.uuid)
                .values({column.name: group.keep.uuid})
            )
        for column in JSON_COLUMNS:
            text = cast(column, Text)
            await session.execute(
                update(column.table)
                .where(text.contains(gone.uuid))
                .values(
                    {
                        column.name: cast(
                            func.replace(text, gone.uuid, group.keep.uuid), JSONB
                        )
                    }
                )
            )
        await session.execute(delete(albums).where(albums.c.id == gone.id))
