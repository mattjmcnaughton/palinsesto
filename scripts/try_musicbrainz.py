"""Try MusicBrainz for the playlist albums a library sync is waiting to import.

Read-only trial for the sync's album step: can MusicBrainz, at one request a
second, supply the album lengths Spotify's album lookups would? For each
playlist album that qualifies (2 or more tracks on the owner's playlists) and
is not in the Library yet, it:

1. reads the album's title, first artist and track count from the owner's
   playlist pages on Spotify (the same reads a sync makes; album lookups are
   not used),
2. asks MusicBrainz for the release linked to the Spotify album URL, and
   otherwise searches releases by title, artist and track count (score 90+),
3. reads that release's tracks and checks every one has a length.

When Spotify refuses the playlist reads, only the URL match is tried.

Prints a summary and a few misses. Writes nothing to the Library; like any
sync, it saves a new Spotify refresh token if Spotify issues one. Run where
the app's environment is set (DATABASE_URL, CONNECTION_SECRET_KEY), such as
the Box deployment:

    python3 scripts/try_musicbrainz.py [workspace_id] [--limit N]
"""

import asyncio
import collections
import sys
import time

import httpx
from sqlalchemy import select

from palinsesto.config import settings
from palinsesto.db import async_session
from palinsesto.integrations.musicbrainz import MusicBrainz, lucene
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import SpotifyError
from palinsesto.models.connections import connections, playlists
from palinsesto.repositories import desk as repo
from palinsesto.services.access import RejectionError
from palinsesto.services.spotify import (
    PLAYLIST_TRACKS_TO_IMPORT,
    SYNC_PACE,
    Endpoints,
    SpotifyConnection,
    playlist_albums,
)

statuses: collections.Counter = collections.Counter()


class Counting(httpx.AsyncHTTPTransport):
    """Counts MusicBrainz response codes, including the 503 "busy" ones."""

    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        statuses[response.status_code] += 1
        return response


async def album_details(api, playlist_ids, wanted):
    """{album id: (title, first artist, total tracks)} from playlist pages."""
    found = {}
    for playlist_id in playlist_ids:
        offset = 0
        while offset is not None:
            page = await api._get(
                "playlist_items",
                f"/playlists/{playlist_id}/items",
                {"limit": 50, "offset": offset},
            )
            for entry in page["items"]:
                track = entry.get("item") or entry.get("track") or {}
                album = track.get("album") or {}
                ref = (album.get("uri") or "").rsplit(":", 1)[-1]
                if ref in wanted and ref not in found:
                    artists = album.get("artists") or [{}]
                    found[ref] = (
                        album.get("name") or "",
                        artists[0].get("name") or "",
                        album.get("total_tracks") or 0,
                    )
            following = page.get("next") and page["items"]
            offset = offset + len(page["items"]) if following else None
    return found


async def by_url(mb, album_id):
    try:
        data = await mb._get(
            "url",
            "/url",
            {
                "resource": f"https://open.spotify.com/album/{album_id}",
                "inc": "release-rels",
            },
        )
    except SourceError as error:
        if error.code == "not_found":
            return None
        raise
    for relation in data.get("relations") or []:
        if (relation.get("release") or {}).get("id"):
            return relation["release"]["id"]
    return None


async def by_search(mb, title, artist, tracks):
    query = f"release:{lucene(title)} AND artist:{lucene(artist)}"
    if tracks:
        query += f" AND tracks:{tracks}"
    data = await mb._get("find_release", "/release", {"query": query, "limit": 5})
    for release in data.get("releases") or []:
        if int(release.get("score") or 0) >= 90:
            return release["id"]
    return None


async def lengths(mb, release_id):
    """(track count, seconds or None when any track has no length)."""
    data = await mb._get(
        "release_tracks", f"/release/{release_id}", {"inc": "recordings"}
    )
    tracks = [t for m in data.get("media") or [] for t in m.get("tracks") or []]
    ms = [t.get("length") or (t.get("recording") or {}).get("length") for t in tracks]
    known = [m for m in ms if m]
    return len(tracks), (
        round(sum(known) / 1000) if ms and len(known) == len(ms) else None
    )


async def main(workspace_id: int | None, limit: int | None) -> None:
    async with async_session() as session:
        if workspace_id is None:
            workspace_id = await session.scalar(
                select(connections.c.workspace_id).where(
                    connections.c.service == "spotify",
                    connections.c.state == "connected",
                )
            )
        playlist_ids = list(
            await session.scalars(
                select(playlists.c.playlist_id).where(
                    playlists.c.workspace_id == workspace_id
                )
            )
        )
    connection = SpotifyConnection(
        async_session,
        settings,
        Endpoints(settings.spotify_accounts_url, settings.spotify_api_url),
    )
    seen = await playlist_albums(connection, workspace_id)
    async with async_session() as session:
        pending = [
            a
            for a, tracks in seen.items()
            if len(tracks) >= PLAYLIST_TRACKS_TO_IMPORT
            and not await repo.linked(
                session, workspace_id, "spotify", f"spotify:album:{a}"
            )
        ]
    pending = pending[:limit] if limit else pending
    print(f"waiting playlist albums: {len(pending)}", flush=True)

    started = time.monotonic()
    try:
        api = await connection.workspace_api(workspace_id, SYNC_PACE)
        details = await album_details(api, playlist_ids, set(pending))
        print(f"read playlist pages in {time.monotonic() - started:.0f}s", flush=True)
    except (SpotifyError, RejectionError) as error:
        # Without titles, only the Spotify URL match can be tried.
        print(f"spotify unavailable ({error}); URL matches only", flush=True)
        details = {}

    mb = MusicBrainz(settings.sources_user_agent, transport=Counting())
    outcome: collections.Counter = collections.Counter()
    misses, started = [], time.monotonic()
    for n, album_id in enumerate(pending, 1):
        if n % 25 == 1 and n > 1:
            took = time.monotonic() - started
            print(f"{n - 1}/{len(pending)} {dict(outcome)} {took:.0f}s", flush=True)
        title, artist, tracks = details.get(album_id, ("", "", 0))
        try:
            release = await by_url(mb, album_id)
            how = "url"
            if release is None and title:
                release = await by_search(mb, title, artist, tracks)
                how = "search"
            if release is None:
                outcome["no_match"] += 1
                misses.append((artist, title, tracks, album_id))
                continue
            outcome[f"matched_{how}"] += 1
            count, seconds = await lengths(mb, release)
            if seconds is None:
                outcome["missing_lengths"] += 1
            elif tracks and count != tracks:
                outcome["track_count_differs"] += 1
            else:
                outcome["full_lengths"] += 1
        except SourceError as error:
            outcome[f"error_{error.code}"] += 1

    print("\nRESULT", flush=True)
    print(f"albums tried: {len(pending)}")
    print(f"outcomes: {dict(outcome)}")
    print(f"musicbrainz responses: {dict(statuses)}")
    print(f"musicbrainz time: {time.monotonic() - started:.0f}s")
    print("some misses:")
    for artist, title, tracks, album_id in misses[:8]:
        name = f"{artist} - {title} ({tracks} tracks)" if title else album_id
        print(f"  {name} https://open.spotify.com/album/{album_id}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    limit = (
        int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    )
    if limit is not None and str(limit) in args:
        args.remove(str(limit))
    asyncio.run(main(int(args[0]) if args else None, limit))
