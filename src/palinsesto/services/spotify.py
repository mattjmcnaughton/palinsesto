"""The Workspace's Spotify connection: credentials, Connect, sync, import and send.

Bring your own app. The owner's client secret and refresh token are encrypted
together with Fernet (CONNECTION_SECRET_KEY) and never returned to the browser.
A failed call stores its safe error code on the connection, so Settings can say
how to fix it.
"""

import asyncio
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import structlog
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, insert, select, update

from palinsesto.domains.playlist_names import name_pattern
from palinsesto.integrations.spotify import (
    ERRORS,
    SCOPES,
    RemoteAlbum,
    SpotifyAccounts,
    SpotifyApi,
    SpotifyError,
    pkce_pair,
    redirect_problem,
    spotify_id,
)
from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import album_artists, albums, service_links
from palinsesto.models.connections import authorizations, connections
from palinsesto.models.weeks import daily_mixes, weeks
from palinsesto.repositories import desk as repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services.access import RejectionError, digest, owned_workspace
from palinsesto.services.jobs import Step, StepError

log = structlog.get_logger(__name__)

CALLBACK_PATH = "/api/spotify/callback"
# Errors that need the owner to act; the connection stays in error until they do.
BLOCKING = {"invalid_client", "not_allowlisted", "premium_required", "token_revoked"}
SYNC_KIND = "spotify_sync"
# An album from the owner's playlists is imported once this many of its tracks
# appear across them. Saved albums are always imported.
PLAYLIST_TRACKS_TO_IMPORT = 2
# Sync never reads back a playlist Palinsesto sent. Sent ones are skipped by
# their recorded IDs; any other is skipped when its name fits one of the
# owner's name templates, or starts like the names Palinsesto gave before
# templates ("Palinsesto, week 49 …", "Palinsesto, Monday 14 Dec 2026").
OWN_PLAYLIST_PREFIX = "Palinsesto,"
# Bounds on one sync step, so each finishes well inside its lease.
TRACK_PAGES_PER_STEP = 10
ALBUMS_PER_STEP = 20
# When Spotify rate-limits a step, wait this long and try the step again, up
# to RATE_LIMIT_WAITS times in a row before the sync stops.
RATE_LIMIT_PAUSE = 30.0
RATE_LIMIT_WAITS = 5


@dataclass
class Endpoints:
    accounts_url: str
    api_url: str
    transport: httpx.AsyncBaseTransport | None = None


def cipher(key) -> Fernet:
    value = key.get_secret_value() if hasattr(key, "get_secret_value") else key
    try:
        return Fernet(value.encode())
    except ValueError:
        raise RejectionError(
            "connections_unavailable",
            "An operator must set CONNECTION_SECRET_KEY before Spotify can connect.",
            503,
        ) from None


def seal(key, values: dict) -> str:
    return cipher(key).encrypt(json.dumps(values).encode()).decode()


def unseal(key, token: str) -> dict:
    try:
        return json.loads(cipher(key).decrypt(token.encode()))
    except InvalidToken:
        raise RejectionError(
            "secret_unreadable",
            "The stored Spotify secret cannot be decrypted. Enter it again.",
            409,
        ) from None


def needs_reconnect(row) -> bool:
    """True when the stored grant predates a scope Palinsesto now asks for."""
    return not set(SCOPES) <= set((row["scopes"] or "").split())


def redirect_uri(origin: str) -> str:
    return origin.rstrip("/") + CALLBACK_PATH


def rejection(error: SpotifyError) -> RejectionError:
    status = {"rate_limited": 429, "unavailable": 502}.get(error.code, 409)
    return RejectionError(f"spotify_{error.code}", ERRORS[error.code], status)


async def connection_of(session, workspace_id, *, lock=False):
    query = select(connections).where(
        connections.c.workspace_id == workspace_id, connections.c.service == "spotify"
    )
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).mappings().first()


async def require_connection(session, workspace_id, *, lock=False):
    row = await connection_of(session, workspace_id, lock=lock)
    if row is None:
        raise RejectionError(
            "spotify_not_set_up", "Set up Spotify in Settings first.", 409
        )
    return row


async def record_failure(sessions, workspace_id, error: SpotifyError) -> None:
    """Store a blocking error code in its own transaction, then let it raise."""
    if error.code not in BLOCKING:
        return
    async with sessions() as session, session.begin():
        await session.execute(
            update(connections)
            .where(
                connections.c.workspace_id == workspace_id,
                connections.c.service == "spotify",
            )
            .values(state="error", error=error.code)
        )


class SpotifyConnection:
    """One request's view of a Workspace's Spotify connection."""

    def __init__(self, sessions, settings, endpoints: Endpoints):
        self.sessions, self.settings, self.endpoints = sessions, settings, endpoints

    def accounts(self, client_id, client_secret) -> SpotifyAccounts:
        return SpotifyAccounts(
            client_id,
            client_secret,
            base_url=self.endpoints.accounts_url,
            transport=self.endpoints.transport,
        )

    def api(self, access_token) -> SpotifyApi:
        return SpotifyApi(
            access_token,
            base_url=self.endpoints.api_url,
            transport=self.endpoints.transport,
        )

    @property
    def redirect_uri(self) -> str:
        return redirect_uri(self.settings.browser_origin)

    def setup(self) -> dict:
        """What the setup guide shows: the exact redirect URI and whether it works."""
        uri = self.redirect_uri
        return {"redirect_uri": uri, "redirect_problem": redirect_problem(uri)}

    async def save_credentials(self, actor, workspace_uuid, client_id, client_secret):
        """Check the pair with Spotify, then store it. Clears any earlier token."""
        key = self.settings.connection_secret_key
        cipher(key)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
        try:
            await self.accounts(client_id, client_secret).verify()
        except SpotifyError as error:
            raise rejection(error) from None
        sealed = seal(key, {"client_secret": client_secret})
        async with self.sessions() as session, session.begin():
            await owned_workspace(session, actor, workspace_uuid, lock=True)
            await session.execute(
                delete(connections).where(
                    connections.c.workspace_id == workspace["id"],
                    connections.c.service == "spotify",
                )
            )
            await session.execute(
                insert(connections).values(
                    workspace_id=workspace["id"],
                    service="spotify",
                    client_id=client_id,
                    secret=sealed,
                    state="credentials",
                )
            )

    async def begin(self, actor, workspace_uuid) -> tuple[str, str]:
        """The Spotify authorize URL and a browser binding for the callback."""
        problem = redirect_problem(self.redirect_uri)
        if problem:
            raise RejectionError(
                "spotify_redirect_unusable",
                "Spotify only accepts an HTTPS redirect URI, or http://127.0.0.1 "
                "with a port. Open Palinsesto at such an address.",
                409,
            )
        state, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair()
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            row = await require_connection(session, workspace["id"])
            await session.execute(
                delete(authorizations).where(
                    authorizations.c.expires_at <= datetime.now(UTC)
                )
            )
            await session.execute(
                insert(authorizations).values(
                    workspace_id=workspace["id"],
                    state_digest=digest(state),
                    binding_digest=digest(binding),
                    verifier=verifier,
                    expires_at=datetime.now(UTC) + timedelta(minutes=10),
                )
            )
        url = self.accounts(row["client_id"], "").authorize_url(
            self.redirect_uri, state, challenge
        )
        return url, binding

    async def complete(self, actor, state, binding, code, error) -> None:
        """Finish Connect. Failures are stored on the connection for Settings."""
        async with self.sessions() as session, session.begin():
            grant = (
                (
                    await session.execute(
                        delete(authorizations)
                        .where(
                            authorizations.c.state_digest == digest(state or ""),
                            authorizations.c.binding_digest == digest(binding or ""),
                        )
                        .returning(authorizations)
                    )
                )
                .mappings()
                .first()
            )
            if not grant or grant["expires_at"] <= datetime.now(UTC):
                raise RejectionError(
                    "spotify_connect_expired",
                    "Connecting Spotify expired. Click Connect Spotify again.",
                    401,
                )
            workspace_uuid = await session.scalar(
                select(workspaces.c.uuid).where(
                    workspaces.c.id == grant["workspace_id"]
                )
            )
            workspace = await owned_workspace(session, actor, workspace_uuid)
            row = await require_connection(session, workspace["id"])
        failure = None
        if error or not code:
            failure = SpotifyError("access_denied")
        else:
            secret = unseal(self.settings.connection_secret_key, row["secret"])
            try:
                tokens = await self.accounts(
                    row["client_id"], secret["client_secret"]
                ).exchange(code, self.redirect_uri, grant["verifier"])
                me = await self.api(tokens.access_token).me()
            except SpotifyError as caught:
                failure = caught
        async with self.sessions() as session, session.begin():
            if failure:
                values = {"state": "error", "error": failure.code}
            else:
                values = {
                    "state": "connected",
                    "error": None,
                    "account_name": me["name"][:200],
                    "connected_at": datetime.now(UTC),
                    "scopes": tokens.scope[:500],
                    "secret": seal(
                        self.settings.connection_secret_key,
                        {**secret, "refresh_token": tokens.refresh_token},
                    ),
                }
            await session.execute(
                update(connections)
                .where(connections.c.id == row["id"])
                .values(**values)
            )

    async def disconnect(self, actor, workspace_uuid) -> None:
        """Forget the app credentials and token. The catalog and its links stay."""
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            await session.execute(
                delete(connections).where(
                    connections.c.workspace_id == workspace["id"],
                    connections.c.service == "spotify",
                )
            )

    async def _session_api(self, actor, workspace_uuid):
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
        return workspace, await self.workspace_api(workspace["id"])

    async def workspace_api(self, workspace_id: int) -> SpotifyApi:
        """A fresh access token for a connected Workspace; rotates the refresh token.

        Takes no actor: job steps call it for the Workspace that queued them.
        """
        key = self.settings.connection_secret_key
        async with self.sessions() as session, session.begin():
            row = await require_connection(session, workspace_id)
        if row["state"] != "connected":
            code = row["error"] or "not_connected"
            raise RejectionError(
                f"spotify_{code}",
                ERRORS.get(code, "Click Connect Spotify in Settings first."),
                409,
            )
        secret = unseal(key, row["secret"])
        try:
            tokens = await self.accounts(
                row["client_id"], secret["client_secret"]
            ).refresh(secret["refresh_token"])
        except SpotifyError as error:
            await record_failure(self.sessions, workspace_id, error)
            raise rejection(error) from None
        if tokens.refresh_token and tokens.refresh_token != secret["refresh_token"]:
            async with self.sessions() as session, session.begin():
                await session.execute(
                    update(connections)
                    .where(connections.c.id == row["id"])
                    .values(
                        secret=seal(
                            key, {**secret, "refresh_token": tokens.refresh_token}
                        )
                    )
                )
        return self.api(tokens.access_token)

    async def _call(self, workspace, call):
        try:
            return await call
        except SpotifyError as error:
            await record_failure(self.sessions, workspace["id"], error)
            raise rejection(error) from None

    async def search(self, actor, workspace_uuid, query: str) -> list[dict]:
        """Albums on Spotify, each with the catalog album it already maps to."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        found = await self._call(workspace, api.search_albums(query))
        async with self.sessions() as session:
            result = []
            for album in found:
                link = await repo.linked(session, workspace["id"], "spotify", album.ref)
                result.append(
                    {
                        "ref": album.ref,
                        "title": album.title,
                        "artists": [name for _, name in album.artists],
                        "released": album.released.isoformat(),
                        "tracks": album.tracks,
                        "image_url": album.image_url,
                        "in_catalog": bool(link),
                    }
                )
        return result

    async def lookup(self, actor, workspace_uuid, ref: str) -> RemoteAlbum:
        """One Spotify album, read without importing it."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        return await self._call(workspace, api.album(ref))

    async def import_album(self, actor, workspace_uuid, ref: str) -> UUID:
        """Make a catalog record from a Spotify album; Spotify becomes one link."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        album = await self._call(workspace, api.album(ref))
        async with self.sessions() as session, session.begin():
            await owned_workspace(session, actor, workspace_uuid, lock=True)
            return await import_remote(session, workspace["id"], album, "search")

    async def start_sync(self, actor, workspace_uuid) -> tuple[UUID, bool]:
        """Queue a library sync, or return the one already running."""
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            row = await require_connection(session, workspace["id"])
            if row["state"] != "connected":
                code = row["error"] or "not_connected"
                raise RejectionError(
                    f"spotify_{code}",
                    ERRORS.get(code, "Click Connect Spotify in Settings first."),
                    409,
                )
            if needs_reconnect(row):
                raise RejectionError(
                    "spotify_reconnect_required",
                    "Sync reads your saved albums and playlists, and Send sets "
                    "playlist covers. Click Connect Spotify once to allow that.",
                    409,
                )
            return await jobs.start(
                session,
                workspace["id"],
                SYNC_KIND,
                actor.user_id,
                (actor.credential_kind, actor.credential_uuid),
                stale_after=self.settings.job_stale_after,
            )

    async def cancel_sync(self, actor, workspace_uuid) -> None:
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            latest = await jobs.latest(
                session,
                workspace["id"],
                SYNC_KIND,
                stale_after=self.settings.job_stale_after,
            )
            if latest:
                await jobs.cancel(session, workspace["id"], latest["uuid"])

    async def send(
        self,
        actor,
        workspace_uuid,
        name: str,
        description: str,
        cover: bytes,
        album_refs: list[str],
        previous: str | None,
    ):
        """Create or replace a private playlist with every track in order, and
        give it the show sheet's story and cover."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        tracks: list[str] = []
        for ref in album_refs:
            tracks += await self._call(workspace, api.album_track_refs(ref))
        if previous:
            playlist = previous
            # The name too, so a changed name template reaches this playlist.
            await self._call(
                workspace, api.describe_playlist(playlist, name, description)
            )
        else:
            playlist = await self._call(
                workspace, api.create_playlist(name, description)
            )
        await self._call(workspace, api.replace_playlist(playlist, tracks))
        async with self.sessions() as session:
            row = await require_connection(session, workspace["id"])
        # A grant from before covers sends without one until the owner reconnects.
        if "ugc-image-upload" in (row["scopes"] or "").split():
            try:
                await api.upload_cover(playlist, cover)
            except SpotifyError as error:
                # The tracks are already in; a missing cover is not worth failing for.
                log.warning("spotify_cover_failed", code=error.code)
        return playlist, len(tracks)


async def album_uuid(session, album_id) -> UUID:
    return await session.scalar(select(albums.c.uuid).where(albums.c.id == album_id))


async def import_remote(session, workspace_id, album: RemoteAlbum, matched_by) -> UUID:
    """A catalog album for a Spotify album, reusing an existing link. Caller owns
    the transaction. Spotify has no album genres, so a new album starts unsorted."""
    found = await repo.linked(session, workspace_id, "spotify", album.ref)
    if found:
        return await album_uuid(session, found["album_id"])
    row = (
        (
            await session.execute(
                insert(albums)
                .values(
                    workspace_id=workspace_id,
                    title=album.title[:500],
                    released=album.released,
                    tracks=max(1, album.tracks),
                    seconds=max(1, album.seconds or 0),
                    genre="unsorted",
                    upc=album.upc,
                    image_url=album.image_url,
                )
                .returning(albums.c.id, albums.c.uuid)
            )
        )
        .mappings()
        .one()
    )
    credited: list[int] = []
    for ref, name in album.artists:
        artist = await repo.artist_for(session, workspace_id, ref, name)
        if artist not in credited:
            credited.append(artist)
    for position, artist in enumerate(credited):
        await session.execute(
            insert(album_artists).values(
                album_id=row["id"], artist_id=artist, position=position
            )
        )
    await session.execute(
        insert(service_links).values(
            workspace_id=workspace_id,
            album_id=row["id"],
            service="spotify",
            ref=album.ref,
            matched_by=matched_by,
        )
    )
    return row["uuid"]


def sync_step(connection: SpotifyConnection):
    """The step handler for SYNC_KIND: read saved albums, then the owner's own
    playlists, then import every playlist album with enough tracks on them.

    The cursor carries the phase and where to resume, so a restart continues
    instead of starting over. Every import is idempotent.
    """

    async def step(run: JobRun) -> Step:
        cursor: dict = dict(run.cursor or {"phase": "saved", "offset": 0})
        waits: int = cursor.pop("waits", 0)
        try:
            api = await connection.workspace_api(run.workspace_id)
            phase = PHASES[cursor["phase"]]
            return await phase(connection, api, run.workspace_id, cursor)
        except RejectionError as error:
            code = error.code
        except SpotifyError as error:
            await record_failure(connection.sessions, run.workspace_id, error)
            code = f"spotify_{error.code}"
        if code != "spotify_rate_limited" or waits + 1 >= RATE_LIMIT_WAITS:
            raise StepError(code)
        # Nothing from the failed step was saved, so it runs again from the
        # same cursor once Spotify has had a rest.
        await asyncio.sleep(RATE_LIMIT_PAUSE)
        return Step({"rate_limited": 1}, False, {**cursor, "waits": waits + 1})

    return step


async def import_all(connection, workspace_id, found: list[RemoteAlbum]) -> int:
    """Import albums under the Workspace lock; returns how many were new."""
    new = 0
    async with connection.sessions() as session, session.begin():
        await session.execute(
            select(workspaces.c.id)
            .where(workspaces.c.id == workspace_id)
            .with_for_update()
        )
        for album in found:
            if not await repo.linked(session, workspace_id, "spotify", album.ref):
                await import_remote(session, workspace_id, album, "import")
                new += 1
    return new


async def saved_phase(connection, api, workspace_id, cursor) -> Step:
    found, following, total = await api.saved_albums(cursor["offset"])
    imported = await import_all(connection, workspace_id, found)
    counts = {
        "saved_albums": len(found),
        "imported": imported,
        "already_in_library": len(found) - imported,
    }
    if cursor["offset"] == 0 and total is not None:
        counts["saved_total"] = total
    if following is not None:
        return Step(counts, False, {**cursor, "offset": following})
    return Step(counts, False, {"phase": "playlists", "offset": 0, "queue": []})


async def playlists_phase(connection, api, workspace_id, cursor) -> Step:
    """List the owner's own playlists, leaving out the ones Palinsesto sent."""
    me = await api.me()
    found, following = await api.playlists(cursor["offset"])
    async with connection.sessions() as session:
        sent = await sent_playlist_ids(session, workspace_id)
        templates = (await repo.playlist_names(session, workspace_id)).values()
    named = [name_pattern(t) for t in templates]
    others = [p for p in found if p["owner_id"] != me["id"]]
    ours = [
        p
        for p in found
        if p["owner_id"] == me["id"]
        and (
            p["id"] in sent
            or p["name"].startswith(OWN_PLAYLIST_PREFIX)
            or any(n.fullmatch(p["name"]) for n in named)
        )
    ]
    skip = {p["id"] for p in others + ours}
    queue = cursor["queue"] + [p["id"] for p in found if p["id"] not in skip]
    counts = {
        "playlists": len(queue) - len(cursor["queue"]),
        "not_your_playlists": len(others),
        "palinsesto_playlists": len(ours),
    }
    if following is not None:
        return Step(counts, False, {**cursor, "offset": following, "queue": queue})
    return Step(
        counts, False, {"phase": "tracks", "queue": queue, "offset": 0, "albums": {}}
    )


async def tracks_phase(connection, api, workspace_id, cursor) -> Step:
    """Count each album's distinct tracks across the queued playlists.

    `albums` maps an album ID to its first track ID, or to True once a second
    distinct track is seen, so the cursor stays small.
    """
    queue, offset, seen = list(cursor["queue"]), cursor["offset"], cursor["albums"]
    pages = skipped = 0
    while queue and pages < TRACK_PAGES_PER_STEP:
        pairs, unplayable, following = await api.playlist_tracks(queue[0], offset)
        pages += 1
        skipped += unplayable
        for album_ref, track_ref in pairs:
            album, track = spotify_id(album_ref), spotify_id(track_ref)
            first = seen.get(album)
            if first is None:
                seen[album] = track
            elif first is not True and first != track:
                seen[album] = True
        if following is not None:
            offset = following
        else:
            queue.pop(0)
            offset = 0
    counts = {"playlists_read": len(cursor["queue"]) - len(queue)}
    if skipped:
        counts["local_or_episode"] = skipped
    if queue:
        return Step(
            counts, False, {**cursor, "queue": queue, "offset": offset, "albums": seen}
        )
    wanted = [f"spotify:album:{a}" for a, n in seen.items() if n is True]
    async with connection.sessions() as session:
        pending = [
            ref
            for ref in wanted
            if not await repo.linked(session, workspace_id, "spotify", ref)
        ]
    counts |= {
        "one_track": len(seen) - len(wanted),
        "already_in_library": len(wanted) - len(pending),
        "pending_albums": len(pending),
    }
    return Step(counts, False, {"phase": "albums", "pending": pending})


async def albums_phase(connection, api, workspace_id, cursor) -> Step:
    """Import the playlist albums that passed, one Spotify album call each."""
    batch, rest = (
        cursor["pending"][:ALBUMS_PER_STEP],
        cursor["pending"][ALBUMS_PER_STEP:],
    )
    found = [await api.album(ref) for ref in batch]
    imported = await import_all(connection, workspace_id, found)
    counts = {
        "playlist_albums": len(found),
        "imported": imported,
        "already_in_library": len(found) - imported,
    }
    if rest:
        return Step(counts, False, {"phase": "albums", "pending": rest})
    async with connection.sessions() as session, session.begin():
        await session.execute(
            update(connections)
            .where(
                connections.c.workspace_id == workspace_id,
                connections.c.service == "spotify",
            )
            .values(synced_at=datetime.now(UTC))
        )
    return Step(counts, True, {"phase": "done"})


PHASES = {
    "saved": saved_phase,
    "playlists": playlists_phase,
    "tracks": tracks_phase,
    "albums": albums_phase,
}


async def sent_playlist_ids(session, workspace_id) -> set[str]:
    """IDs of every playlist Palinsesto created for this Workspace: weekly
    and daily."""
    refs: set[str] = set()
    for t in (weeks, daily_mixes):
        sent = await session.scalars(
            select(t.c.sent["playlist_ref"].astext).where(
                t.c.workspace_id == workspace_id, t.c.sent.is_not(None)
            )
        )
        refs |= {spotify_id(ref) for ref in sent if ref}
    return refs
