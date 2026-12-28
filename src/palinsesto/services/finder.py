"""Find an album the Library lacks, by title and artist, and add it.

The owner finds one from the Library screen, and the Maestro proposes one
with propose_include. MusicBrainz confirms it first, paced like every open
source, with no Spotify call. Only when MusicBrainz has no confident match
does one Spotify search, on the cap of whoever asked (CONSTITUTION §5:
Spotify for what only Spotify has), look for it. An album MusicBrainz
confirms is added with its MusicBrainz link alone; its Spotify link follows
at the next library sync or Send (services/spotify.link_albums). An album the
Library already holds, by its link or by title and artist, is found again,
never added twice.

Generate and Refine add the albums the Maestro names through the same
`add_from_musicbrainz` (services/guided.py).
"""

from uuid import UUID

import structlog
from sqlalchemy import func, select

from palinsesto.domains.genres import genre_from
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import SpotifyError
from palinsesto.models.library import album_artists, albums, artists
from palinsesto.repositories import desk as repo
from palinsesto.services.access import RejectionError
from palinsesto.services.discover import COVER, _album_for
from palinsesto.services.sources import rejection, same_title

log = structlog.get_logger(__name__)


async def _uuid(session, album_id: int) -> str:
    return str(
        await session.scalar(select(albums.c.uuid).where(albums.c.id == album_id))
    )


async def held(session, workspace_id: int, title: str, names: list[str]):
    """The Library album with this title by one of these artists, or None."""
    rows = await session.execute(
        select(albums.c.id, albums.c.title)
        .join(album_artists, album_artists.c.album_id == albums.c.id)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(
            albums.c.workspace_id == workspace_id,
            func.lower(artists.c.name).in_([n.lower() for n in names]),
        )
        .order_by(albums.c.id)
    )
    return next((i for i, t in rows if same_title(t, title)), None)


async def look_up(
    sessions, sources, spotify, actor, workspace: dict, title: str, artist: str | None
) -> dict | None:
    """The album named, without adding it: its MusicBrainz or Spotify ID, its
    facts and cover, and `album_id` when the Library already holds it. None
    when neither source has it."""
    title, artist = title.strip(), (artist or "").strip() or None
    busy = None
    try:
        mbid = await sources.find(title, artist)
        group = await sources.musicbrainz.album(mbid) if mbid else None
    except SourceError as error:
        busy, group = error, None
    if group is not None and group.first_release and group.artists:
        names = [name for _, name in group.artists]
        async with sessions() as session:
            known = await repo.linked(session, workspace["id"], "musicbrainz", mbid)
            album = (known and known["album_id"]) or await held(
                session, workspace["id"], group.title, names
            )
            album_id = album and await _uuid(session, album)
        return {
            "musicbrainz_id": group.mbid,
            "spotify_ref": None,
            "title": group.title,
            "artists": names,
            "year": group.year,
            "image_url": COVER.format(group.mbid),
            "album_id": album_id,
        }
    query = f"{title} {artist}" if artist else title
    try:
        found = await spotify.search(actor, workspace["uuid"], query)
    except (RejectionError, SpotifyError) as error:
        log.info(
            "find_album", outcome="spotify_refused", code=getattr(error, "code", "")
        )
        found = []
    by = (artist or "").casefold()
    fits = [
        r
        for r in found
        if same_title(r["title"], title)
        and (not by or any(n.casefold() == by for n in r["artists"]))
    ]
    # The title as asked before an edition of it, then the album before a
    # single of the same name.
    fits.sort(key=lambda r: (r["title"].casefold() != title.casefold(), -r["tracks"]))
    for remote in fits[:1]:
        names = remote["artists"]
        async with sessions() as session:
            known = await repo.linked(
                session, workspace["id"], "spotify", remote["ref"]
            )
            album = (known and known["album_id"]) or await held(
                session, workspace["id"], remote["title"], names
            )
            album_id = album and await _uuid(session, album)
        return {
            "musicbrainz_id": None,
            "spotify_ref": remote["ref"],
            "title": remote["title"],
            "artists": names,
            "year": int(remote["released"][:4]),
            "image_url": remote["image_url"],
            "album_id": album_id,
        }
    if busy is not None:
        raise rejection(busy)
    return None


async def add(
    sessions,
    sources,
    spotify,
    actor,
    workspace: dict,
    musicbrainz_id: str | None,
    spotify_ref: str | None,
) -> UUID:
    """The Library album for a MusicBrainz release group or, failing that, a
    Spotify album, added when the Library lacks it. Runs outside the Workspace
    lock: a source call never holds it."""
    if musicbrainz_id:
        try:
            album = await add_from_musicbrainz(
                sessions, sources, workspace["id"], musicbrainz_id
            )
        except SourceError as error:
            raise rejection(error) from None
        if album is None:
            raise RejectionError("album_not_found", "That album can't be added.", 404)
        return UUID(album)
    if spotify_ref:
        return await spotify.import_album(actor, workspace["uuid"], spotify_ref)
    raise RejectionError("album_not_found", "That album can't be added.", 404)


async def add_from_musicbrainz(
    sessions, sources, workspace_id: int, mbid: str
) -> str | None:
    """The Library album for a MusicBrainz release group, added with its
    MusicBrainz link, or None where MusicBrainz lacks its date, artists or
    tracks. Needs no Spotify."""
    mb = sources.musicbrainz
    async with sessions() as session:
        known = await repo.linked(session, workspace_id, "musicbrainz", mbid)
        if known and known["album_id"]:
            return await _uuid(session, known["album_id"])
    group = await mb.album(mbid)
    if group is None or not group.first_release or not group.artists:
        return None
    async with sessions() as session:
        album = await held(
            session, workspace_id, group.title, [name for _, name in group.artists]
        )
        if album is not None:
            return await _uuid(session, album)
    releases = await mb.releases(group.mbid)
    dated = sorted((x for x in releases if x.date), key=lambda x: x.date)
    if not (dated or releases):
        return None
    tracks, seconds = await mb.tracklist((dated or releases)[0].mbid)
    if tracks < 1 or seconds < 60:
        return None
    async with sessions() as session, session.begin():
        row = {
            "mbid": group.mbid,
            "title": group.title[:500],
            "artists": [list(a) for a in group.artists],
            "first_release": group.first_release[:10],
            "genre": genre_from(group.genres) or "unsorted",
            "tracks": tracks,
            "seconds": seconds,
            "image_url": COVER.format(group.mbid),
        }
        album, _ = await _album_for(session, workspace_id, row)
        return await _uuid(session, album)
