"""Music sources beyond Spotify: MusicBrainz, ListenBrainz and Wikidata.

None needs a key, and none can go through OpenRouter: they are open databases
Palinsesto calls directly, politely (integrations/pacing.py). Web search and
page fetch are different: they run inside OpenRouter on the User's own key
(services/openrouter.py).

- The `musicbrainz_tags` job sorts Unsorted albums. For each one it finds the
  MusicBrainz release group, links the album and its artists to their MBIDs,
  and sets the genre MusicBrainz voters gave it (domains/genres.py). It only
  ever changes an album that is still Unsorted, so the owner's choices stand.
- The tool catalog reads the same sources for the Maestro and outside agents:
  genres, albums for a genre, similar artists and awards. Tools never write.

What these services return is third-party text; tools wrap it as untrusted.
"""

import asyncio
import re
from collections.abc import Iterable
from uuid import UUID

import httpx
from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains.genres import genre_from
from palinsesto.integrations.listenbrainz import ListenBrainz
from palinsesto.integrations.musicbrainz import MusicBrainz, ReleaseGroup
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.wikidata import Wikidata
from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.jobs import Step, StepError

TAG_KIND = "musicbrainz_tags"
# About two MusicBrainz calls per album at one a second: well inside a step.
ALBUMS_PER_STEP = 12
# When MusicBrainz is busy, a step waits this long, then tries again; after
# BUSY_STEPS busy steps in a row the run stops with musicbrainz_busy.
BUSY_PAUSE = 20.0
BUSY_STEPS = 6
MIN_SCORE = 90

MESSAGES = {
    "busy": "{name} is busy right now. Try again in a few minutes.",
    "unavailable": "{name} could not be reached.",
    "not_found": "{name} has no such record.",
}
NAMES = {
    "musicbrainz": "MusicBrainz",
    "listenbrainz": "ListenBrainz",
    "wikidata": "Wikidata",
}

# Edition words Spotify adds to titles that MusicBrainz keeps off the group.
EDITION = re.compile(
    r"\s*[\(\[][^\)\]]*[\)\]]"
    r"|\s+-\s+.*\b(remaster\w*|edition|version|deluxe|anniversary|expanded|mono|stereo)\b.*$",
    re.IGNORECASE,
)


def plain_title(title: str) -> str:
    """A title without edition notes, for searching."""
    return EDITION.sub("", title).strip() or title.strip()


def title_key(title: str) -> str:
    """A title reduced to letters and digits, without edition notes."""
    return re.sub(r"[^0-9a-z]+", "", plain_title(title).casefold())


def same_title(a: str, b: str) -> bool:
    return title_key(a) == title_key(b) != ""


def rejection(error: SourceError) -> RejectionError:
    name = NAMES.get(error.service, error.service)
    status = {"not_found": 404, "busy": 503}.get(error.code, 502)
    message = MESSAGES.get(error.code, "{name} failed.").format(name=name)
    return RejectionError(f"{error.service}_{error.code}", message, status)


class Sources:
    """The open music databases, for one app; clients are cheap to build."""

    def __init__(
        self,
        sessions,
        config,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        interval: float = 1.0,
        busy_pause: float = BUSY_PAUSE,
    ):
        self.sessions, self.config, self.busy_pause = sessions, config, busy_pause
        agent = config.sources_user_agent
        self.musicbrainz = MusicBrainz(
            agent,
            base_url=config.musicbrainz_url,
            transport=transport,
            interval=interval,
        )
        self.listenbrainz = ListenBrainz(
            agent,
            base_url=config.listenbrainz_url,
            api_url=config.listenbrainz_api_url,
            transport=transport,
            interval=interval,
        )
        self.wikidata = Wikidata(
            agent,
            sparql_url=config.wikidata_sparql_url,
            api_url=config.wikidata_api_url,
            transport=transport,
            interval=interval,
        )

    # --- the tagging job --------------------------------------------------------

    async def start_tagging(self, actor, workspace_uuid) -> tuple[UUID, bool]:
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            return await jobs.start(
                session,
                workspace["id"],
                TAG_KIND,
                actor.user_id,
                (actor.credential_kind, actor.credential_uuid),
                stale_after=self.config.job_stale_after,
            )

    async def cancel_tagging(self, actor, workspace_uuid) -> None:
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            latest = await jobs.latest(
                session,
                workspace["id"],
                TAG_KIND,
                stale_after=self.config.job_stale_after,
            )
            if latest:
                await jobs.cancel(session, workspace["id"], latest["uuid"])

    async def match(
        self, title: str, artist: str | None, mbid: str | None = None
    ) -> ReleaseGroup | None:
        """The release group for an album, with its genres, or None."""
        mbid = mbid or await self.find(title, artist)
        return await self.musicbrainz.album(mbid) if mbid else None

    async def find(self, title: str, artist: str | None) -> str | None:
        """The release group ID of the best confident search hit, or None."""
        found = await self.musicbrainz.find_albums(plain_title(title), artist, 5)
        fits = [g for g in found if g.score >= MIN_SCORE and same_title(g.title, title)]
        fits.sort(key=lambda g: (g.primary_type != "Album", -g.score))
        return fits[0].mbid if fits else None

    # --- reads for the tool catalog ---------------------------------------------

    async def guard(self, call):
        try:
            return await call
        except SourceError as error:
            raise rejection(error) from None

    async def artist_mbid(self, workspace_id: int, name: str) -> str | None:
        """An artist's MBID: the Library's link first, then a confident search."""
        async with self.sessions() as session:
            linked = await session.scalar(
                select(service_links.c.ref)
                .join(artists, artists.c.id == service_links.c.artist_id)
                .where(
                    artists.c.workspace_id == workspace_id,
                    func.lower(artists.c.name) == name.lower(),
                    service_links.c.service == "musicbrainz",
                )
                .limit(1)
            )
        if linked:
            return linked
        found = await self.guard(self.musicbrainz.find_artists(name, 3))
        best = [a for a in found if a.score >= MIN_SCORE]
        return best[0].mbid if best else None


def tag_step(sources: Sources):
    """The step handler for TAG_KIND: sort up to ALBUMS_PER_STEP Unsorted albums.

    The cursor holds the last album ID done, so a run passes each album once
    and a restart resumes. Writes are idempotent.
    """

    async def step(run: JobRun) -> Step:
        cursor = run.cursor or {"after": 0, "busy": 0}
        batch = await unsorted_after(
            sources.sessions, run.workspace_id, cursor["after"], ALBUMS_PER_STEP
        )
        if not batch:
            return Step({}, True, {"after": cursor["after"], "busy": 0})
        found: list[tuple[dict, ReleaseGroup | None]] = []
        busy = False
        for album in batch:
            first = album["artists"][0][1] if album["artists"] else None
            try:
                found.append(
                    (album, await sources.match(album["title"], first, album["mbid"]))
                )
            except SourceError as error:
                if error.code == "not_found" and album["mbid"]:
                    found.append((album, None))
                    continue
                if error.code != "busy":
                    raise StepError(f"{error.service}_{error.code}") from None
                busy = True
                break
        counts = await save(sources.sessions, run.workspace_id, found)
        after = found[-1][0]["id"] if found else cursor["after"]
        if not busy:
            return Step(counts, False, {"after": after, "busy": 0})
        streak = 0 if found else cursor["busy"] + 1
        if streak >= BUSY_STEPS:
            raise StepError("musicbrainz_busy")
        await asyncio.sleep(sources.busy_pause)
        return Step(counts, False, {"after": after, "busy": streak})

    return step


async def unsorted_after(sessions, workspace_id: int, after: int, limit: int):
    """Unsorted albums after an ID, with credits and any MusicBrainz link."""
    async with sessions() as session:
        rows = (
            await session.execute(
                select(albums.c.id, albums.c.title, service_links.c.ref)
                .outerjoin(
                    service_links,
                    and_(
                        service_links.c.album_id == albums.c.id,
                        service_links.c.service == "musicbrainz",
                    ),
                )
                .where(
                    albums.c.workspace_id == workspace_id,
                    albums.c.id > after,
                    albums.c.genre == "unsorted",
                )
                .order_by(albums.c.id)
                .limit(limit)
            )
        ).all()
        credit_rows = (
            await session.execute(
                select(album_artists.c.album_id, artists.c.id, artists.c.name)
                .join(artists, artists.c.id == album_artists.c.artist_id)
                .where(album_artists.c.album_id.in_([r.id for r in rows]))
                .order_by(album_artists.c.album_id, album_artists.c.position)
            )
        ).all()
    credited: dict[int, list[tuple[int, str]]] = {}
    for c in credit_rows:
        credited.setdefault(c.album_id, []).append((c.id, c.name))
    return [
        {"id": r.id, "title": r.title, "mbid": r.ref, "artists": credited.get(r.id, [])}
        for r in rows
    ]


def _link(workspace_id: int, column: str, record: int, mbid: str):
    return (
        pg_insert(service_links)
        .values(
            workspace_id=workspace_id,
            service="musicbrainz",
            ref=mbid,
            matched_by="search",
            **{column: record},
        )
        .on_conflict_do_nothing()
    )


async def save(sessions, workspace_id: int, found: Iterable) -> dict[str, int]:
    """Link matched albums and artists, and sort albums still Unsorted."""
    counts = {"checked": 0, "matched": 0, "sorted": 0}
    async with sessions() as session, session.begin():
        await session.execute(
            select(workspaces.c.id)
            .where(workspaces.c.id == workspace_id)
            .with_for_update()
        )
        for album, group in found:
            counts["checked"] += 1
            if group is None:
                continue
            counts["matched"] += 1
            await session.execute(
                _link(workspace_id, "album_id", album["id"], group.mbid)
            )
            by_name = {name.casefold(): mbid for mbid, name in group.artists}
            for artist_id, name in album["artists"]:
                if name.casefold() in by_name:
                    await session.execute(
                        _link(
                            workspace_id,
                            "artist_id",
                            artist_id,
                            by_name[name.casefold()],
                        )
                    )
            genre = genre_from(group.genres)
            if genre and genre != "unsorted":
                changed = await session.execute(
                    update(albums)
                    .where(albums.c.id == album["id"], albums.c.genre == "unsorted")
                    .values(genre=genre)
                )
                counts["sorted"] += changed.rowcount or 0
    return counts
