"""The Workspace's Spotify connection: credentials, Connect, sync, import and send.

Bring your own app. The owner's client secret and refresh token are encrypted
together with Fernet (CONNECTION_SECRET_KEY) and never returned to the browser.
A failed call stores its safe error code on the connection, so Settings can say
how to fix it.
"""

import contextlib
import json
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import structlog
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains import spotify_budget as budget
from palinsesto.domains.playlist_names import every_template, name_pattern
from palinsesto.integrations.musicbrainz import (
    LinkedRelease,
    MusicBrainz,
    searched_release,
    spotify_release,
)
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import (
    DEFAULT_BLOCK,
    ERRORS,
    SCOPES,
    RemoteAlbum,
    SpotifyAccounts,
    SpotifyApi,
    SpotifyError,
    pkce_pair,
    redirect_problem,
    released_on,
    spotify_id,
)
from palinsesto.models.accounts import workspaces
from palinsesto.models.connections import (
    authorizations,
    connections,
    playlists,
    sync_imports,
)
from palinsesto.models.discovery import discoveries
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.repositories import desk as repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services.access import RejectionError, digest, owned_workspace
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.sources import plain_title, same_title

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
# Playlist albums come from MusicBrainz, matched by their Spotify link and
# paced at one request a second; MB_ALBUMS_PER_STEP keeps a step short. Only
# albums MusicBrainz cannot match fall back to Spotify album lookups: at most
# SPOTIFY_ALBUMS_PER_RUN per sync, and never more than half of what is left of
# the automated cap of the daily budget (domains/spotify_budget), so prep,
# Trails and Discover keep room. The rest carry over to the next sync.
MB_ALBUMS_PER_STEP = 3
SPOTIFY_ALBUMS_PER_RUN = 100
# Interested albums from Discover a sync links to Spotify, inside that budget.
INTERESTED_PER_RUN = 8
# Lineup albums a Send links first, one search each.
MAX_LINEUP_LINKS = 12
# Requests a Send makes beyond one per album: the playlist, its tracks in
# pages of 100, and its cover.
SEND_REQUESTS = 6
# Seconds between Spotify requests during a sync. Production was throttled
# at about 1.5 requests a second, so sync stays well under that.
SYNC_PACE = 0.8
# When Spotify rate-limits a step, the run waits out Retry-After (or this long
# without one) and tries the step again, up to RATE_LIMIT_WAITS times in a row.
# A Retry-After longer than RATE_LIMIT_MAX_WAIT stops the sync instead. Spotify
# has answered album reads with a Retry-After of about 23 hours, so the run
# waits out anything up to a day rather than failing.
RATE_LIMIT_PAUSE = 30.0
RATE_LIMIT_WAITS = 8
RATE_LIMIT_MAX_WAIT = 25 * 3600.0
# Seconds a sync reuses one access token; Spotify's last 3600.
TOKEN_REUSE = 45 * 60.0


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
    status = {
        "rate_limited": 429,
        "budget_spent": 429,
        "turn_spent": 429,
        "unavailable": 502,
    }.get(error.code, 409)
    return RejectionError(
        f"spotify_{error.code}", ERRORS[error.code], status, error.retry_after
    )


# A turn the owner starts in the browser (a Maestro or Refine reply, or a
# guided Generate) may spend at most TURN_REQUESTS of the manual cap, so a
# Send by hand always has room.
TURN_REQUESTS = 15
_turn: ContextVar[list[int] | None] = ContextVar("spotify_turn", default=None)


@contextlib.contextmanager
def spotify_turn():
    """Bound the manual requests made in this context; nested turns share one."""
    if _turn.get() is not None:
        yield
        return
    token = _turn.set([TURN_REQUESTS])
    try:
        yield
    finally:
        _turn.reset(token)


class Meter:
    """Charges each Web API request to the Workspace's budget and stores
    Spotify's Retry-After, both on its connection row, so every process and
    every release after a deploy sees them."""

    def __init__(self, sessions, workspace_id: int, automated: bool):
        self.sessions, self.workspace_id = sessions, workspace_id
        self.automated = automated

    def _row(self):
        return select(
            connections.c.id, connections.c.blocked_until, connections.c.spent
        ).where(
            connections.c.workspace_id == self.workspace_id,
            connections.c.service == "spotify",
        )

    async def charge(self) -> None:
        """Count one request, or refuse it while blocked or over budget."""
        now = datetime.now(UTC)
        async with self.sessions() as session, session.begin():
            row = (await session.execute(self._row().with_for_update())).first()
            if row is None:
                return
            if row.blocked_until and row.blocked_until > now:
                wait = (row.blocked_until - now).total_seconds()
                raise SpotifyError("rate_limited", 429, wait)
            wait = budget.frees_in(row.spent, self.automated, now)
            if wait:
                log.warning("spotify_budget_spent", automated=self.automated)
                raise SpotifyError("budget_spent", 429, wait)
            turn = None if self.automated else _turn.get()
            if turn is not None:
                if turn[0] <= 0:
                    log.info("spotify_turn_spent")
                    raise SpotifyError("turn_spent", 429)
                turn[0] -= 1
            await session.execute(
                update(connections)
                .where(connections.c.id == row.id)
                .values(spent=budget.charged(row.spent, self.automated, now))
            )

    async def block(self, seconds: float | None) -> None:
        until = datetime.now(UTC) + timedelta(
            seconds=DEFAULT_BLOCK if seconds is None else seconds
        )
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(connections)
                .where(
                    connections.c.workspace_id == self.workspace_id,
                    connections.c.service == "spotify",
                )
                .values(blocked_until=until)
            )

    async def left(self) -> int:
        """Requests this caller may still make in the current 24 hours."""
        async with self.sessions() as session:
            row = (await session.execute(self._row())).first()
        if row is None:
            return 0
        spent = budget.used(row.spent, self.automated, datetime.now(UTC))
        return max(0, budget.limit(self.automated) - spent)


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

    def api(self, access_token, pace: float = 0, meter=None) -> SpotifyApi:
        return SpotifyApi(
            access_token,
            base_url=self.endpoints.api_url,
            transport=self.endpoints.transport,
            pace=pace,
            meter=meter,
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
        """Forget the app credentials and token. The Library and its links stay."""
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
        # The owner in the browser spends the manual cap; an outside agent on
        # an API key, like a job, spends the automated one.
        automated = actor.credential_kind != "session"
        return workspace, await self.workspace_api(workspace["id"], automated=automated)

    async def workspace_api(
        self, workspace_id: int, pace: float = 0, *, automated: bool = False
    ) -> SpotifyApi:
        """A fresh access token for a connected Workspace; rotates the refresh token.

        Takes no actor: job steps call it for the Workspace that queued them,
        with automated=True so they leave the owner's reserve of the budget.
        While Spotify's stored Retry-After lasts it refuses before any call.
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
        if row["blocked_until"] and row["blocked_until"] > datetime.now(UTC):
            wait = (row["blocked_until"] - datetime.now(UTC)).total_seconds()
            raise rejection(SpotifyError("rate_limited", 429, wait))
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
        meter = Meter(self.sessions, workspace_id, automated)
        return self.api(tokens.access_token, pace, meter)

    async def budget_left(self, workspace_id: int) -> int:
        """Automated requests still left in the current 24 hours."""
        return await Meter(self.sessions, workspace_id, True).left()

    async def _call(self, workspace, call):
        try:
            return await call
        except SpotifyError as error:
            await record_failure(self.sessions, workspace["id"], error)
            raise rejection(error) from None

    async def search(self, actor, workspace_uuid, query: str) -> list[dict]:
        """Albums on Spotify, each with the Library album it already maps to."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        found = await self._call(workspace, api.search_albums(query))
        async with self.sessions() as session:
            known = await repo.linked_each(
                session, workspace["id"], "spotify", [a.ref for a in found]
            )
        return [
            {
                "ref": album.ref,
                "title": album.title,
                "artists": [name for _, name in album.artists],
                "released": album.released.isoformat(),
                "tracks": album.tracks,
                "image_url": album.image_url,
                "in_library": album.ref in known,
            }
            for album in found
        ]

    async def lookup(self, actor, workspace_uuid, ref: str) -> RemoteAlbum:
        """One Spotify album, read without importing it."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        return await self._call(workspace, api.album(ref))

    async def import_album(self, actor, workspace_uuid, ref: str) -> UUID:
        """Make a Library album from a Spotify album; Spotify becomes one link."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        album = await self._call(workspace, api.album(ref))
        async with self.sessions() as session, session.begin():
            await owned_workspace(session, actor, workspace_uuid, lock=True)
            uuid, _ = await import_remote(session, workspace["id"], album, "search")
            return uuid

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

    async def sync_imports(
        self, actor, workspace_uuid, before: int | None, limit: int
    ) -> list[dict]:
        """A page of what the latest sync imported, for the list in Settings."""
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            return await imported_by(session, workspace["id"], before, limit)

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
        give it its description and cover."""
        workspace, api = await self._session_api(actor, workspace_uuid)
        return await self._send(
            workspace, api, name, description, cover, album_refs, previous
        )

    async def link_lineup(self, actor, workspace_uuid) -> None:
        """Before a Send, link lineup albums found on MusicBrainz so the
        playlist has them. Optional: a refusal is left to the Send to report."""
        try:
            workspace, api = await self._session_api(actor, workspace_uuid)
            automated = actor.credential_kind != "session"
            await self.link_lineup_for(workspace["id"], api, automated=automated)
        except (RejectionError, SpotifyError):
            return

    async def link_lineup_for(
        self, workspace_id: int, api=None, *, automated: bool = True
    ) -> None:
        """link_lineup for a scheduled Send, on the automated cap. Links only
        as many as the cap can spare after the Send itself: one request per
        album for its tracks and SEND_REQUESTS more for the playlist."""
        async with self.sessions() as session:
            albums_in = await session.scalar(
                select(func.count()).select_from(albums).where(in_lineup(workspace_id))
            )
        left = await Meter(self.sessions, workspace_id, automated).left()
        room = min(MAX_LINEUP_LINKS, left - (albums_in or 0) - SEND_REQUESTS)
        if room <= 0:
            log.info("spotify_link_lineup", outcome="no_room")
            return
        got = [api]

        async def spotify():
            if got[0] is None:
                got[0] = await self.workspace_api(workspace_id, automated=True)
            return got[0]

        try:
            await link_albums(
                self, spotify, workspace_id, in_lineup(workspace_id), room
            )
        except (RejectionError, SpotifyError) as error:
            log.info("spotify_link_lineup", outcome=getattr(error, "code", "error"))

    async def send_for(self, workspace_id: int, *args):
        """`send` for a scheduled session: the Workspace's own connection, no actor."""
        # Automated: a scheduled send never spends the owner's manual cap.
        api = await self.workspace_api(workspace_id, automated=True)
        return await self._send({"id": workspace_id}, api, *args)

    async def _send(
        self, workspace, api, name, description, cover, album_refs, previous
    ):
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
        try:
            await self._call(workspace, api.replace_playlist(playlist, tracks))
        except RejectionError as error:
            if previous:
                raise
            raise UnfinishedSendError(playlist, error) from None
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


class UnfinishedSendError(Exception):
    """A Send that failed after creating its playlist. Carries the playlist so
    the caller can keep it once its transaction has rolled back, and the error
    to raise after that."""

    def __init__(self, playlist: str, error: RejectionError):
        self.playlist, self.error = playlist, error
        super().__init__(error.message)


async def album_uuid(session, album_id) -> UUID:
    return await session.scalar(select(albums.c.uuid).where(albums.c.id == album_id))


async def import_remote(
    session, workspace_id, album: RemoteAlbum, matched_by, artist_service="spotify"
) -> tuple[UUID, bool]:
    """The Library album for a Spotify album, and whether it is new. Caller owns
    the transaction. An album the Library holds under this Spotify ID, or as
    another copy (`repo.twin`: another edition, UPC or Spotify ID), is reused,
    kicked out or not, and gains this link when it has no Spotify link yet.
    Spotify has no album genres, so a new album starts unsorted."""
    found = await repo.linked(session, workspace_id, "spotify", album.ref)
    if found:
        return await album_uuid(session, found["album_id"]), False
    held = await repo.twin(
        session,
        workspace_id,
        album.title,
        [name for _, name in album.artists],
        upc=album.upc,
    )
    if held is not None:
        await session.execute(
            pg_insert(service_links)
            .values(
                workspace_id=workspace_id,
                album_id=held,
                service="spotify",
                ref=album.ref,
                matched_by=matched_by,
            )
            .on_conflict_do_nothing()
        )
        return await album_uuid(session, held), False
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
        artist = await repo.artist_for(session, workspace_id, ref, name, artist_service)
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
    return row["uuid"], True


def sync_step(
    connection: SpotifyConnection,
    pace: float = SYNC_PACE,
    musicbrainz: MusicBrainz | None = None,
):
    """The step handler for SYNC_KIND: read new saved albums, then the owner's
    own playlists that changed, then import every playlist album with enough
    tracks across them.

    Incremental: saved albums stop at the first one saved before the last
    sync, and a playlist whose snapshot_id has not changed is not read again.
    Requests are paced, and a 429 waits out Spotify's Retry-After without
    holding the lease. The cursor carries the phase and where to resume, so a
    restart continues instead of starting over. Every write is idempotent.
    """

    # Access tokens last an hour; reuse one across steps instead of refreshing
    # the token on every step. {workspace_id: (api, when fetched)}.
    apis: dict[int, tuple[SpotifyApi, float]] = {}

    async def step(run: JobRun) -> Step:
        cursor: dict = dict(run.cursor or {"phase": "saved", "offset": 0})
        waits: int = cursor.pop("waits", 0)

        async def spotify() -> SpotifyApi:
            # Only a phase that reads Spotify asks for a token.
            cached = apis.get(run.workspace_id)
            if cached and time.monotonic() - cached[1] < TOKEN_REUSE:
                return cached[0]
            api = await connection.workspace_api(run.workspace_id, pace, automated=True)
            apis[run.workspace_id] = (api, time.monotonic())
            return api

        try:
            if cursor["phase"] == "albums":
                return await albums_phase(connection, spotify, run, cursor, musicbrainz)
            phase = PHASES[cursor["phase"]]
            return await phase(connection, spotify, run, cursor)
        except RejectionError as error:
            code, wait = error.code, error.retry_after
        except SpotifyError as error:
            await record_failure(connection.sessions, run.workspace_id, error)
            code, wait = f"spotify_{error.code}", error.retry_after
        wait = RATE_LIMIT_PAUSE if wait is None else wait
        # Out of today's budget is not an error: park until requests free up.
        if code == "spotify_budget_spent":
            code, waits = "spotify_rate_limited", 0
        if (
            code != "spotify_rate_limited"
            or waits + 1 >= RATE_LIMIT_WAITS
            or wait > RATE_LIMIT_MAX_WAIT
        ):
            raise StepError(code)
        # Nothing from the failed step was saved, so it runs again from the
        # same cursor once Spotify's Retry-After has passed. The run is not
        # claimable until then, so it holds no lease while it waits.
        return Step(
            {"rate_limited": 1},
            False,
            {**cursor, "waits": waits + 1},
            delay=wait,
        )

    return step


async def import_all(connection, run: JobRun, found: list[RemoteAlbum], source):
    """Import albums under the Workspace lock and log each new one for the
    sync's list in Settings; returns how many were new."""
    new = 0
    async with connection.sessions() as session, session.begin():
        await session.execute(
            select(workspaces.c.id)
            .where(workspaces.c.id == run.workspace_id)
            .with_for_update()
        )
        # Read under the lock, so a sync and a hand import never both add one.
        known = set(
            await repo.linked_each(
                session, run.workspace_id, "spotify", [a.ref for a in found]
            )
        )
        for album in found:
            if album.ref in known:
                continue
            known.add(album.ref)
            created, new_album = await import_remote(
                session, run.workspace_id, album, "import"
            )
            if not new_album:
                continue
            album_id = await repo.album_id(session, run.workspace_id, created)
            await session.execute(
                insert(sync_imports).values(
                    workspace_id=run.workspace_id,
                    job_run_id=run.id,
                    album_id=album_id,
                    source=source,
                )
            )
            new += 1
    return new


async def saved_phase(connection, spotify, run: JobRun, cursor) -> Step:
    """New saved albums, newest first, down to the last sync's high-water mark.

    Albums already in the Library cost no further call; only new ones do.
    """
    async with connection.sessions() as session:
        row = await connection_of(session, run.workspace_id)
    through = row["saved_through"] if row else None
    api = await spotify()
    found, following, total = await api.saved_albums(cursor["offset"])
    newer = [(at, data) for at, data in found if through is None or at > through]
    async with connection.sessions() as session:
        known = await repo.linked_each(
            session, run.workspace_id, "spotify", [data["uri"] for _, data in newer]
        )
    fresh = [data for _, data in newer if data["uri"] not in known]
    albums_found = [await api.album_from(data) for data in fresh]
    imported = await import_all(connection, run, albums_found, "saved")
    newest = (
        max([cursor.get("newest") or "", *(at.isoformat() for at, _ in found)]) or None
    )
    counts = {
        "saved_albums": len(newer),
        "imported": imported,
        "already_in_library": len(newer) - imported,
    }
    if cursor["offset"] == 0:
        if through is not None:
            counts["since_last_sync"] = 1
        elif total is not None:
            counts["saved_total"] = total
    # Spotify lists saved albums newest first, so an older one ends the step.
    if following is not None and len(newer) == len(found):
        return Step(counts, False, {**cursor, "offset": following, "newest": newest})
    return Step(
        counts,
        False,
        {"phase": "playlists", "offset": 0, "queue": [], "own": [], "newest": newest},
    )


async def playlists_phase(connection, spotify, run: JobRun, cursor) -> Step:
    """List the owner's own playlists, leaving out the ones Palinsesto sent,
    and queue only those whose snapshot changed since the last sync."""
    # The owner's Spotify ID, read once per sync and carried in the cursor.
    api = await spotify()
    me = {"id": cursor.get("me")} if cursor.get("me") else await api.me()
    found, following = await api.playlists(cursor["offset"])
    async with connection.sessions() as session:
        sent = await sent_playlist_ids(session, run.workspace_id)
        templates = every_template(await repo.playlist_names(session, run.workspace_id))
        known = dict(
            (
                await session.execute(
                    select(playlists.c.playlist_id, playlists.c.snapshot_id).where(
                        playlists.c.workspace_id == run.workspace_id,
                        # Rows stored before album details were kept are read
                        # once more, so MusicBrainz search has titles to go on.
                        (playlists.c.details != {}) | (playlists.c.albums == {}),
                    )
                )
            ).all()
        )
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
    own = [p for p in found if p["id"] not in skip]
    changed = [
        [p["id"], p["snapshot_id"]]
        for p in own
        if not p["snapshot_id"] or known.get(p["id"]) != p["snapshot_id"]
    ]
    queue = cursor["queue"] + changed
    counts = {
        "playlists": len(own),
        "playlists_unchanged": len(own) - len(changed),
        "not_your_playlists": len(others),
        "palinsesto_playlists": len(ours),
    }
    mine = cursor["own"] + [p["id"] for p in own]
    if following is not None:
        return Step(
            counts,
            False,
            {
                **cursor,
                "offset": following,
                "queue": queue,
                "own": mine,
                "me": me["id"],
            },
        )
    async with connection.sessions() as session, session.begin():
        # Forget playlists the owner deleted or unfollowed.
        await session.execute(
            delete(playlists).where(
                playlists.c.workspace_id == run.workspace_id,
                playlists.c.playlist_id.not_in(mine),
            )
        )
    return Step(
        counts,
        False,
        {
            "phase": "tracks",
            "queue": queue,
            "offset": 0,
            "current": {},
            "newest": cursor.get("newest"),
        },
    )


async def tracks_phase(connection, spotify, run: JobRun, cursor) -> Step:
    """Read each changed playlist and store, per album, up to 2 distinct track
    IDs on it, with its snapshot, so an unchanged playlist is not read again."""
    queue, offset = [list(q) for q in cursor["queue"]], cursor["offset"]
    current: dict[str, list[str]] = cursor["current"]
    details: dict[str, list] = cursor.get("details", {})
    pages = skipped = done = 0
    api = await spotify() if queue else None
    while api and queue and pages < TRACK_PAGES_PER_STEP:
        playlist_id, snapshot = queue[0]
        pairs, unplayable, following, seen = await api.playlist_tracks(
            playlist_id, offset
        )
        details |= {spotify_id(ref): info for ref, info in seen.items()}
        pages += 1
        skipped += unplayable
        for album_ref, track_ref in pairs:
            album, track = spotify_id(album_ref), spotify_id(track_ref)
            tracks = current.setdefault(album, [])
            if track not in tracks and len(tracks) < PLAYLIST_TRACKS_TO_IMPORT:
                tracks.append(track)
        if following is not None:
            offset = following
            continue
        kept = {a: details[a] for a in current if a in details}
        await save_playlist(
            connection, run.workspace_id, playlist_id, snapshot, current, kept
        )
        queue.pop(0)
        offset, current, details, done = 0, {}, {}, done + 1
    counts = {"playlists_read": done}
    if skipped:
        counts["local_or_episode"] = skipped
    if queue:
        return Step(
            counts,
            False,
            {
                **cursor,
                "queue": queue,
                "offset": offset,
                "current": current,
                "details": details,
            },
        )
    pending, one_track = await waiting_albums(connection, run.workspace_id)
    counts |= {"one_track": one_track, "pending_albums": len(pending)}
    return Step(
        counts,
        False,
        {"phase": "albums", "pending": pending, "newest": cursor.get("newest")},
    )


async def waiting_albums(connection, workspace_id) -> tuple[list[str], int]:
    """Playlist albums with enough tracks that are not in the Library yet, and
    how many albums have only one track on the owner's playlists."""
    seen = await playlist_albums(connection, workspace_id)
    wanted = [
        f"spotify:album:{a}"
        for a, tracks in seen.items()
        if len(tracks) >= PLAYLIST_TRACKS_TO_IMPORT
    ]
    async with connection.sessions() as session:
        known = await repo.linked_each(session, workspace_id, "spotify", wanted)
    pending = [ref for ref in wanted if ref not in known]
    return pending, len(seen) - len(wanted)


async def save_playlist(
    connection, workspace_id, playlist_id, snapshot, albums_on, details
):
    async with connection.sessions() as session, session.begin():
        await session.execute(
            pg_insert(playlists)
            .values(
                workspace_id=workspace_id,
                playlist_id=playlist_id,
                snapshot_id=snapshot,
                albums=albums_on,
                details=details,
            )
            .on_conflict_do_update(
                index_elements=[playlists.c.workspace_id, playlists.c.playlist_id],
                set_={"snapshot_id": snapshot, "albums": albums_on, "details": details},
            )
        )


async def album_details(connection, workspace_id) -> dict[str, list]:
    """Each playlist album's [title, lead artist, track count], by album ID."""
    found: dict[str, list] = {}
    async with connection.sessions() as session:
        for details in await session.scalars(
            select(playlists.c.details).where(playlists.c.workspace_id == workspace_id)
        ):
            found |= details
    return found


async def playlist_albums(connection, workspace_id) -> dict[str, set[str]]:
    """Each album's distinct track IDs across the owner's stored playlists."""
    seen: dict[str, set[str]] = {}
    async with connection.sessions() as session:
        stored = await session.scalars(
            select(playlists.c.albums).where(playlists.c.workspace_id == workspace_id)
        )
        for albums_on in stored:
            for album, tracks in albums_on.items():
                seen.setdefault(album, set()).update(tracks)
    return seen


async def albums_phase(
    connection, spotify, run: JobRun, cursor: dict, musicbrainz
) -> Step:
    """Import the playlist albums that passed: from MusicBrainz by their Spotify
    link first, then a few by Spotify album lookups; the rest carry over.

    A run queued straight at this phase (no "pending") works out the waiting
    albums from the stored playlists, without reading Spotify."""
    counts: dict = {}
    if "pending" not in cursor:
        pending, one_track = await waiting_albums(connection, run.workspace_id)
        counts |= {"one_track": one_track, "pending_albums": len(pending)}
        cursor = {**cursor, "pending": pending}
    pending, unmatched = cursor["pending"], list(cursor.get("unmatched", []))
    if "spotify_left" in cursor:
        left = int(cursor["spotify_left"])
    else:
        room = await connection.budget_left(run.workspace_id)
        left = min(SPOTIFY_ALBUMS_PER_RUN, room // 2)
    if pending and musicbrainz is None:
        unmatched += pending
        pending = []
    if pending:
        batch, pending = pending[:MB_ALBUMS_PER_STEP], pending[MB_ALBUMS_PER_STEP:]
        known = await album_details(connection, run.workspace_id)
        found, searched = [], 0
        for ref in batch:
            try:
                release = await spotify_release(musicbrainz, spotify_id(ref))
                info = known.get(spotify_id(ref))
                if release is None and info and info[0] and info[1]:
                    title, artist, tracks = info
                    release = await searched_release(musicbrainz, title, artist, tracks)
                    if release and not same_title(release.title, title):
                        release = None
                    searched += release is not None
            except SourceError:
                release = None
            if release is None:
                unmatched.append(ref)
            else:
                found.append((ref, release))
        imported = await import_releases(connection, run, found)
        counts |= {
            "playlist_albums": len(found),
            "imported": imported,
            "already_in_library": len(found) - imported,
        }
        if found:
            counts["from_musicbrainz"] = len(found)
        if searched:
            counts["musicbrainz_search"] = searched
        next_cursor = {**cursor, "pending": pending, "unmatched": unmatched}
        return Step(counts, False, next_cursor)
    batch = unmatched[: min(ALBUMS_PER_STEP, left)]
    unmatched = unmatched[len(batch) :]
    left -= len(batch)
    if batch:
        api = await spotify()
        found = [await api.album(ref) for ref in batch]
        imported = await import_all(connection, run, found, "playlist")
        counts |= {
            "playlist_albums": len(found),
            "imported": imported,
            "already_in_library": len(found) - imported,
        }
    if unmatched and left > 0:
        next_cursor = {**cursor, "unmatched": unmatched, "spotify_left": left}
        return Step(counts, False, next_cursor)
    if unmatched:
        counts["carried_over"] = len(unmatched)
    if left > 0:
        # Interested albums from Discover that are not on Spotify yet, such as
        # one marked while Spotify was refusing calls, out of the same budget.
        linked = await link_interested(
            connection, spotify, run.workspace_id, min(left, INTERESTED_PER_RUN)
        )
        if linked:
            counts["interested_linked"] = linked
        # Lineup albums found on MusicBrainz, such as by Refine, out of the
        # same budget.
        left -= linked
        if left > 0:
            lineup = await link_albums(
                connection,
                spotify,
                run.workspace_id,
                in_lineup(run.workspace_id),
                min(left, INTERESTED_PER_RUN),
            )
            if lineup:
                counts["lineup_linked"] = lineup
    values: dict = {"synced_at": datetime.now(UTC)}
    if cursor.get("newest"):
        values["saved_through"] = datetime.fromisoformat(cursor["newest"])
    async with connection.sessions() as session, session.begin():
        await session.execute(
            update(connections)
            .where(
                connections.c.workspace_id == run.workspace_id,
                connections.c.service == "spotify",
            )
            .values(**values)
        )
    return Step(counts, True, {"phase": "done"})


def _unlinked():
    """Albums without a Spotify link yet."""
    return ~(
        select(service_links.c.id)
        .where(
            service_links.c.album_id == albums.c.id,
            service_links.c.service == "spotify",
        )
        .exists()
    )


async def link_interested(connection, spotify, workspace_id: int, budget: int):
    """Link up to `budget` Interested albums without a Spotify link, one
    search each, newest decision first. Returns how many were linked."""
    async with connection.sessions() as session:
        waiting = (
            await session.execute(
                select(albums.c.id, discoveries.c.title, discoveries.c.artists)
                .join(discoveries, discoveries.c.album_id == albums.c.id)
                .where(
                    discoveries.c.workspace_id == workspace_id,
                    discoveries.c.state == "interested",
                    _unlinked(),
                )
                .order_by(discoveries.c.decided_at.desc())
                .limit(budget)
            )
        ).all()
    return await _link_each(connection, spotify, workspace_id, waiting)


async def link_albums(connection, spotify, workspace_id: int, where, budget: int):
    """Link up to `budget` Library albums matching `where` that have no
    Spotify link, such as ones Generate or Refine found on MusicBrainz, one
    search each by title and credited artists. Returns how many were linked."""
    async with connection.sessions() as session:
        rows = (
            await session.execute(
                select(albums.c.id, albums.c.title)
                .where(albums.c.workspace_id == workspace_id, where, _unlinked())
                .limit(budget)
            )
        ).all()
        names: dict[int, list[tuple[None, str]]] = {}
        for album_id, name in (
            await session.execute(
                select(album_artists.c.album_id, artists.c.name)
                .join(artists, artists.c.id == album_artists.c.artist_id)
                .where(album_artists.c.album_id.in_([r[0] for r in rows]))
                .order_by(album_artists.c.album_id, album_artists.c.position)
            )
        ).all():
            names.setdefault(album_id, []).append((None, name))
    waiting = [(album_id, title, names.get(album_id, [])) for album_id, title in rows]
    return await _link_each(connection, spotify, workspace_id, waiting)


def in_lineup(workspace_id: int):
    """`where` for link_albums: the open session's lineup."""
    return albums.c.id.in_(
        select(spin_entries.c.album_id)
        .join(spin_sessions, spin_sessions.c.id == spin_entries.c.session_id)
        .where(
            spin_sessions.c.workspace_id == workspace_id,
            spin_sessions.c.closed_at.is_(None),
        )
    )


async def _link_each(connection, spotify, workspace_id: int, waiting) -> int:
    linked = 0
    for album_id, title, credited in waiting:
        api = await spotify()
        names = {n.casefold() for _, n in credited}
        query = f"{credited[0][1] if credited else ''} {plain_title(title)}"
        found = await api.search_albums(query.strip())
        hit = next(
            (
                a
                for a in found
                if same_title(a.title, title)
                and names & {n.casefold() for _, n in a.artists}
            ),
            None,
        )
        if hit is None:
            continue
        async with connection.sessions() as session, session.begin():
            done = await session.execute(
                pg_insert(service_links)
                .values(
                    workspace_id=workspace_id,
                    album_id=album_id,
                    service="spotify",
                    ref=hit.ref,
                    matched_by="search",
                )
                .on_conflict_do_nothing()
            )
            linked += done.rowcount
    return linked


async def import_releases(connection, run: JobRun, found: list) -> int:
    """Import playlist albums MusicBrainz matched, under the Workspace lock.

    An album already in the Library under the same MusicBrainz release group,
    such as one from Discover or one kicked out, or as another copy
    (`repo.twin`), gains the links instead of a twin, and a kicked one stays
    out. Returns how many were new.
    """
    new = 0
    async with connection.sessions() as session, session.begin():
        await session.execute(
            select(workspaces.c.id)
            .where(workspaces.c.id == run.workspace_id)
            .with_for_update()
        )
        # Read under the lock, so a sync and a hand import never both add one.
        known = set(
            await repo.linked_each(
                session, run.workspace_id, "spotify", [ref for ref, _ in found]
            )
        )
        twins = await repo.linked_each(
            session,
            run.workspace_id,
            "musicbrainz",
            [release.group_mbid for _, release in found],
        )
        for ref, release in found:
            if ref in known:
                continue
            known.add(ref)
            twin = twins.get(release.group_mbid)
            if twin:
                await session.execute(
                    pg_insert(service_links)
                    .values(
                        workspace_id=run.workspace_id,
                        album_id=twin,
                        service="spotify",
                        ref=ref,
                        matched_by="import",
                    )
                    .on_conflict_do_nothing()
                )
                continue
            created, new_album = await import_remote(
                session,
                run.workspace_id,
                remote_from(ref, release),
                "import",
                artist_service="musicbrainz",
            )
            album_id = await repo.album_id(session, run.workspace_id, created)
            await session.execute(
                pg_insert(service_links)
                .values(
                    workspace_id=run.workspace_id,
                    album_id=album_id,
                    service="musicbrainz",
                    ref=release.group_mbid,
                    matched_by="import",
                )
                .on_conflict_do_nothing()
            )
            if not new_album:
                continue
            await session.execute(
                insert(sync_imports).values(
                    workspace_id=run.workspace_id,
                    job_run_id=run.id,
                    album_id=album_id,
                    source="playlist",
                )
            )
            new += 1
    return new


def remote_from(ref: str, release: LinkedRelease) -> RemoteAlbum:
    precision = {4: "year", 7: "month"}.get(len(release.date), "day")
    return RemoteAlbum(
        ref=ref,
        title=release.title,
        artists=release.artists,
        released=released_on(release.date[:10], precision),
        tracks=release.tracks,
        seconds=release.seconds,
        upc=release.upc,
        image_url=release.image_url,
    )


PHASES = {
    "saved": saved_phase,
    "playlists": playlists_phase,
    "tracks": tracks_phase,
}


async def imported_by(session, workspace_id: int, before: int | None, limit: int):
    """Albums the latest library sync imported, newest first, a page at a time."""
    run_id = await session.scalar(
        select(jobs.r.c.id)
        .where(jobs.r.c.workspace_id == workspace_id, jobs.r.c.kind == SYNC_KIND)
        .order_by(jobs.r.c.id.desc())
        .limit(1)
    )
    if run_id is None:
        return []
    query = (
        select(
            sync_imports.c.id,
            sync_imports.c.source,
            sync_imports.c.created_at,
            albums.c.uuid,
        )
        .join(albums, albums.c.id == sync_imports.c.album_id)
        .where(sync_imports.c.job_run_id == run_id)
        .order_by(sync_imports.c.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(sync_imports.c.id < before)
    return [
        {
            "cursor": r.id,
            "album_id": str(r.uuid),
            "source": r.source,
            "imported_at": r.created_at.isoformat(),
        }
        for r in (await session.execute(query)).all()
    ]


async def sent_playlist_ids(session, workspace_id) -> set[str]:
    """IDs of every playlist Palinsesto created for this Workspace's sessions,
    including one a Send left unfinished."""
    rows = await session.execute(
        select(
            spin_sessions.c.playlist_ref, spin_sessions.c.sent["playlist_ref"].astext
        ).where(spin_sessions.c.workspace_id == workspace_id)
    )
    return {spotify_id(ref) for row in rows for ref in row if ref}
