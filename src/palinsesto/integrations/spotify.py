"""Spotify adapter: the OAuth token calls and the few Web API endpoints Palinsesto uses.

Bring your own app: every call takes the Workspace owner's own client ID and
secret. Development-mode limits since February 2026 shape this module: search
returns at most 10 albums, there are no batch album or artist reads, playlists
are created with POST /me/playlists and filled through /playlists/{id}/items,
and album objects no longer carry a label.

Errors carry only safe codes (see ERRORS). Never log tokens, secrets or
provider error text.
"""

import asyncio
import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlencode, urlsplit

import httpx
import structlog

log = structlog.get_logger(__name__)

# Sync reads saved albums and the owner's playlists; send writes a private
# playlist and uploads the program clock as its cover.
SCOPES = (
    "user-library-read",
    "playlist-read-private",
    "playlist-modify-private",
    "ugc-image-upload",
)
SEARCH_LIMIT = 10
PLAYLIST_BATCH = 100
PAGE = 50

# Every way a Spotify call can fail, with what the owner should do about it.
# The setup guide in Settings shows the same codes.
ERRORS = {
    "invalid_client": "Spotify rejected the client ID or secret. Copy both again "
    "from your app's Settings page in the Spotify dashboard.",
    "redirect_mismatch": "Spotify did not accept the redirect URI. Paste the exact "
    "redirect URI shown here into your app's Redirect URIs and save.",
    "access_denied": "Spotify sign-in was cancelled. Click Connect Spotify to try "
    "again.",
    "not_allowlisted": "Spotify refused this account (403). Add the Spotify account "
    "you sign in with under User Management in your app, then connect again.",
    "premium_required": "Spotify refused the app because its owner has no active "
    "Premium subscription. Renew Premium on the account that owns the app.",
    "token_revoked": "Spotify access was revoked or expired (refresh tokens last "
    "six months). Click Connect Spotify to sign in again.",
    "rate_limited": "Spotify's request limit was reached. Try again in a few minutes.",
    "budget_spent": "Palinsesto has used today's Spotify allowance. Try again later.",
    "turn_spent": "This reply has asked Spotify enough. Ask again for more.",
    "unavailable": "Spotify could not be reached. Nothing changed.",
}


class SpotifyError(Exception):
    """A failed Spotify call. Carries only a safe code, the HTTP status and, for
    a 429, how many seconds Spotify asked Palinsesto to wait (Retry-After)."""

    def __init__(
        self, code: str, status: int | None = None, retry_after: float | None = None
    ):
        self.code, self.status, self.retry_after = code, status, retry_after
        super().__init__(ERRORS[code])


class Gate:
    """Every Spotify Web API call in the process, from any job, tool or request,
    passes one gate: one call at a time, at least `gap` seconds apart, and none
    while Spotify's last Retry-After lasts, so one throttled job does not let
    another keep spending the app's budget. Palinsesto runs one owner's app
    per deployment, so one gate per process is one per Spotify app."""

    def __init__(self, gap: float = 0.5) -> None:
        self.lock = asyncio.Lock()
        self.gap, self.ready_at, self.blocked_until = gap, 0.0, 0.0

    def reset(self, gap: float = 0.5) -> None:
        """Open the gate; tests pass gap=0 for the fake Spotify."""
        self.gap, self.ready_at, self.blocked_until = gap, 0.0, 0.0


GATE = Gate()


def blocked() -> float:
    """Seconds left on Spotify's last Retry-After; 0 when calls may go out."""
    return max(0.0, GATE.blocked_until - time.monotonic())


# Without a usable Retry-After, hold every caller this long after a 429.
DEFAULT_BLOCK = 30.0


def retry_after(response: httpx.Response) -> float | None:
    """Spotify's Retry-After header in seconds, when it sent a usable one."""
    try:
        return max(0.0, float(response.headers["retry-after"]))
    except (KeyError, ValueError):
        return None


def redirect_problem(uri: str) -> str | None:
    """Why Spotify would refuse this redirect URI, or None if it is acceptable."""
    url = urlsplit(uri)
    if url.scheme == "https" and url.hostname:
        return None
    if url.scheme == "http" and url.hostname in {"127.0.0.1", "::1"}:
        return None if url.port else "loopback_without_port"
    if url.scheme == "http" and url.hostname == "localhost":
        return "localhost"
    return "not_https"


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    scope: str


@dataclass(frozen=True)
class RemoteAlbum:
    """A Spotify album mapped to the fields the Library keeps."""

    ref: str
    title: str
    artists: tuple[tuple[str, str], ...]  # (artist ref, name)
    released: date
    tracks: int
    seconds: int | None  # None from search results; album reads total the tracks
    upc: str | None
    image_url: str | None


def released_on(value: str, precision: str) -> date:
    """Spotify release dates can be a year or a month; take the first day."""
    if precision == "year":
        return date(int(value[:4]), 1, 1)
    if precision == "month":
        return date(int(value[:4]), int(value[5:7]), 1)
    return date.fromisoformat(value)


def remote_album(data: dict, seconds: int | None = None) -> RemoteAlbum:
    images = data.get("images") or []
    return RemoteAlbum(
        ref=data["uri"],
        title=data["name"],
        artists=tuple((a["uri"], a["name"]) for a in data["artists"]),
        released=released_on(
            data["release_date"], data.get("release_date_precision", "day")
        ),
        tracks=data["total_tracks"],
        seconds=seconds,
        upc=(data.get("external_ids") or {}).get("upc"),
        image_url=images[0]["url"] if images else None,
    )


def next_offset(page: dict, offset: int) -> int | None:
    """Where the following page starts, counting the items this one returned."""
    if not page.get("next") or not page["items"]:
        return None
    return offset + len(page["items"])


def spotify_id(ref: str) -> str:
    """The bare ID from a URI such as spotify:album:4aawyAB9vmqN3uQ7FjRGTy."""
    return ref.rsplit(":", 1)[-1]


class SpotifyAccounts:
    """accounts.spotify.com: authorize URLs and the token endpoint."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        base_url: str = "https://accounts.spotify.com",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client_id, self._secret = client_id, client_secret
        self._base = base_url.rstrip("/")
        self._transport = transport

    def authorize_url(self, redirect_uri: str, state: str, challenge: str) -> str:
        query = urlencode(
            {
                "client_id": self.client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": " ".join(SCOPES),
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
        )
        return f"{self._base}/authorize?{query}"

    async def _token(self, operation: str, form: dict) -> Tokens:
        basic = base64.b64encode(f"{self.client_id}:{self._secret}".encode()).decode()
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=20, follow_redirects=False
            ) as client:
                response = await client.post(
                    self._base + "/api/token",
                    data=form,
                    headers={"Authorization": f"Basic {basic}"},
                )
        except httpx.HTTPError:
            log.warning("spotify_token_failed", operation=operation, error="transport")
            raise SpotifyError("unavailable") from None
        log.info("spotify_token", operation=operation, status=response.status_code)
        if response.status_code == 200:
            data = response.json()
            return Tokens(
                data["access_token"], data.get("refresh_token"), data.get("scope", "")
            )
        try:
            body = response.json()
        except ValueError:
            body = {}
        error = body.get("error")
        description = str(body.get("error_description", "")).lower()
        if error == "invalid_client":
            raise SpotifyError("invalid_client", response.status_code)
        if error == "invalid_grant" and "redirect" in description:
            raise SpotifyError("redirect_mismatch", response.status_code)
        if error == "invalid_grant":
            raise SpotifyError("token_revoked", response.status_code)
        if response.status_code == 429:
            raise SpotifyError("rate_limited", 429, retry_after(response))
        raise SpotifyError("unavailable", response.status_code)

    async def verify(self) -> None:
        """Check the client ID and secret pair without involving a user."""
        await self._token("verify", {"grant_type": "client_credentials"})

    async def exchange(self, code: str, redirect_uri: str, verifier: str) -> Tokens:
        return await self._token(
            "exchange",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": self.client_id,
                "code_verifier": verifier,
            },
        )

    async def refresh(self, refresh_token: str) -> Tokens:
        return await self._token(
            "refresh",
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self.client_id,
            },
        )


class SpotifyApi:
    """api.spotify.com/v1 with one user's access token."""

    def __init__(
        self,
        access_token: str,
        *,
        base_url: str = "https://api.spotify.com/v1",
        transport: httpx.AsyncBaseTransport | None = None,
        pace: float = 0,
        meter=None,
    ):
        self._token = access_token
        # Counts each request against the Workspace's daily budget and stores
        # Spotify's Retry-After (services/spotify.Meter); None only at Connect.
        self._meter = meter
        self._base = base_url.rstrip("/")
        self._transport = transport
        # At least this many seconds between requests; library sync sets it.
        self._pace, self._last = pace, 0.0

    async def _call(self, method: str, operation: str, path: str, **kwargs):
        if self._pace:
            await asyncio.sleep(max(0.0, self._last + self._pace - time.monotonic()))
            self._last = time.monotonic()
        async with GATE.lock:
            blocked = GATE.blocked_until - time.monotonic()
            if blocked > 0:
                # Spotify already said to wait; don't spend another request.
                raise SpotifyError("rate_limited", 429, blocked)
            if self._meter:
                await self._meter.charge()
            await asyncio.sleep(max(0.0, GATE.ready_at - time.monotonic()))
            try:
                return await self._send(method, operation, path, **kwargs)
            except SpotifyError as error:
                if error.code == "rate_limited" and self._meter:
                    await self._meter.block(error.retry_after)
                raise
            finally:
                GATE.ready_at = time.monotonic() + GATE.gap

    async def _send(self, method: str, operation: str, path: str, **kwargs):
        started = time.monotonic()
        url = path if path.startswith("http") else self._base + path
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=20, follow_redirects=False
            ) as client:
                headers = {"Authorization": f"Bearer {self._token}"}
                response = await client.request(
                    method,
                    url,
                    headers=headers | kwargs.pop("headers", {}),
                    **kwargs,
                )
        except httpx.HTTPError:
            log.warning(
                "spotify_request_failed", operation=operation, error="transport"
            )
            raise SpotifyError("unavailable") from None
        log.info(
            "spotify_request",
            operation=operation,
            status=response.status_code,
            ms=round((time.monotonic() - started) * 1000),
        )
        if response.status_code in (200, 201, 202, 204):
            # Changing details or the cover answers with an empty body.
            if not response.content:
                return None
            try:
                return response.json()
            except ValueError:
                raise SpotifyError("unavailable", response.status_code) from None
        if response.status_code == 401:
            raise SpotifyError("token_revoked", 401)
        if response.status_code == 403:
            try:
                message = str(response.json()["error"]["message"]).lower()
            except (ValueError, KeyError, TypeError):
                message = ""
            raise SpotifyError(
                "premium_required" if "premium" in message else "not_allowlisted", 403
            )
        if response.status_code == 429:
            wait = retry_after(response)
            log.warning("spotify_rate_limited", operation=operation, retry_after=wait)
            GATE.blocked_until = time.monotonic() + (
                DEFAULT_BLOCK if wait is None else wait
            )
            raise SpotifyError("rate_limited", 429, wait)
        raise SpotifyError("unavailable", response.status_code)

    async def _get(self, operation: str, path: str, params: dict | None = None):
        return await self._call("GET", operation, path, params=params)

    async def me(self) -> dict:
        data = await self._get("me", "/me")
        return {"id": data["id"], "name": data.get("display_name") or data["id"]}

    async def saved_albums(
        self, offset: int
    ) -> tuple[list[tuple[datetime, dict]], int | None, int | None]:
        """One page of the owner's saved albums, newest saved first, as (when
        saved, album object) pairs, with the next page's offset (None on the
        last) and how many are saved. `album_from` maps an album object."""
        params = {"limit": PAGE, "offset": offset}
        page = await self._get("saved_albums", "/me/albums", params)
        found = [
            (datetime.fromisoformat(i["added_at"].replace("Z", "+00:00")), i["album"])
            for i in page["items"]
        ]
        return found, next_offset(page, offset), page.get("total")

    async def album_from(self, data: dict) -> RemoteAlbum:
        """An album object from a saved-albums page, with its total length."""
        return await self._with_length(data)

    async def playlists(self, offset: int) -> tuple[list[dict], int | None]:
        """One page of playlists in the owner's library:
        {id, name, owner_id, snapshot_id}."""
        params = {"limit": PAGE, "offset": offset}
        page = await self._get("playlists", "/me/playlists", params)
        found = [
            {
                "id": p["id"],
                "name": p.get("name") or "",
                "owner_id": p["owner"]["id"],
                "snapshot_id": p.get("snapshot_id") or "",
            }
            for p in page["items"]
            if p
        ]
        return found, next_offset(page, offset)

    async def playlist_tracks(
        self, playlist_id: str, offset: int
    ) -> tuple[list[tuple[str, str]], int, int | None, dict[str, list]]:
        """One page of a playlist's tracks as (album ref, track ref) pairs, with
        how many items were skipped, the offset of the next page, and each
        album's [title, lead artist, track count] by album ref.

        Local files, episodes and removed tracks have no Spotify album; skip them.
        """
        path = f"/playlists/{playlist_id}/items"
        params = {"limit": PLAYLIST_BATCH, "offset": offset}
        page = await self._get("playlist_items", path, params)
        pairs, skipped, details = [], 0, {}
        for entry in page["items"]:
            # Development-mode responses name the object `item`; older ones `track`.
            track = entry.get("item") or entry.get("track")
            album = (track or {}).get("album") or {}
            if (
                not track
                or entry.get("is_local")
                or track.get("type") != "track"
                or not album.get("uri")
                or not track.get("uri")
            ):
                skipped += 1
                continue
            pairs.append((album["uri"], track["uri"]))
            lead = (album.get("artists") or [{}])[0].get("name") or ""
            details[album["uri"]] = [
                album.get("name") or "",
                lead,
                album.get("total_tracks") or 0,
            ]
        return pairs, skipped, next_offset(page, offset), details

    async def _with_length(self, data: dict) -> RemoteAlbum:
        """An album object mapped to the Library, totalling every track page."""
        tracks = data["tracks"]
        ms = sum(t["duration_ms"] for t in tracks["items"])
        following = tracks.get("next")
        while following:
            page = await self._get("album_tracks", following)
            ms += sum(t["duration_ms"] for t in page["items"])
            following = page.get("next")
        return remote_album(data, round(ms / 1000))

    async def album(self, ref: str) -> RemoteAlbum:
        """One album with its total length; there is no batch read any more."""
        return await self._with_length(
            await self._get("album", f"/albums/{spotify_id(ref)}")
        )

    async def album_track_refs(self, ref: str) -> list[str]:
        path = f"/albums/{spotify_id(ref)}/tracks"
        page = await self._get("album_tracks", path, {"limit": 50})
        refs = [t["uri"] for t in page["items"]]
        while page.get("next"):
            page = await self._get("album_tracks", page["next"])
            refs += [t["uri"] for t in page["items"]]
        return refs

    async def search_albums(self, query: str) -> list[RemoteAlbum]:
        params = {"q": query, "type": "album", "limit": SEARCH_LIMIT}
        data = await self._get("search", "/search", params)
        return [remote_album(a) for a in data["albums"]["items"]]

    async def create_playlist(self, name: str, description: str) -> str:
        body = {"name": name, "description": description, "public": False}
        data = await self._call("POST", "create_playlist", "/me/playlists", json=body)
        return data["uri"]

    async def describe_playlist(
        self, playlist_ref: str, name: str, description: str
    ) -> None:
        path = f"/playlists/{spotify_id(playlist_ref)}"
        body = {"name": name, "description": description}
        await self._call("PUT", "describe_playlist", path, json=body)

    async def upload_cover(self, playlist_ref: str, jpeg: bytes) -> None:
        """Spotify takes the cover as a base64 JPEG of at most 256 KB."""
        path = f"/playlists/{spotify_id(playlist_ref)}/images"
        headers = {"Content-Type": "image/jpeg"}
        body = base64.b64encode(jpeg)
        await self._call("PUT", "upload_cover", path, content=body, headers=headers)

    async def replace_playlist(self, playlist_ref: str, track_refs: list[str]) -> None:
        """Replace a playlist's items, 100 at a time, keeping their order."""
        path = f"/playlists/{spotify_id(playlist_ref)}/items"
        first, rest = track_refs[:PLAYLIST_BATCH], track_refs[PLAYLIST_BATCH:]
        await self._call("PUT", "replace_items", path, json={"uris": first})
        for start in range(0, len(rest), PLAYLIST_BATCH):
            chunk = rest[start : start + PLAYLIST_BATCH]
            await self._call("POST", "add_items", path, json={"uris": chunk})
