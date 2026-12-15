"""A small fake of Spotify's accounts service and the Web API endpoints Palinsesto uses.

One Starlette app serves both hosts: `/authorize` and `/api/token` stand in for
accounts.spotify.com, and `/v1/...` for api.spotify.com. Response shapes follow
Spotify's documented objects after the February 2026 development-mode changes
(no album label, search capped at 10, playlists through /items).

Switches reproduce the failures the setup guide explains:

- a wrong client secret: the token endpoint answers 400 `invalid_client`
- an unregistered redirect URI: /authorize renders Spotify's INVALID_CLIENT page
  and never redirects back; a code exchanged with another URI is `invalid_grant`
- `allowlisted = False`: every Web API call answers 403, as for a user missing
  from User Management
- `premium = False`: every Web API call answers 403 about the owner's Premium
- `revoke()`: refresh answers 400 `invalid_grant` "Refresh token revoked"

In tests, route both base URLs to `httpx.ASGITransport(app=fake.app)`. Every
artist, album and account here is invented.
"""

import base64
import hashlib
import os
import secrets
from collections import Counter
from urllib.parse import parse_qs, urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

CLIENT_ID = "0123456789abcdef0123456789abcdef"
CLIENT_SECRET = "fedcba9876543210fedcba9876543210"
ACCOUNTS = "https://accounts.spotify.test"
API = "https://api.spotify.test/v1"


def sid(seed: str) -> str:
    """A stable 22-character base62 ID."""
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    n = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    out = ""
    for _ in range(22):
        n, rem = divmod(n, 62)
        out += alphabet[rem]
    return out


def artist(name):
    return {"id": sid(name), "uri": f"spotify:artist:{sid(name)}", "name": name}


# (title, artist names, release date, track lengths in seconds, upc)
CATALOG = [
    (
        "Tidal Lamps",
        ["Marisol Vane"],
        "2026-11-13",
        [312, 288, 401, 255],
        "000000000101",
    ),
    ("Low Orbit", ["Marisol Vane"], "2021-03-05", [240, 260, 300], "000000000102"),
    (
        "Paper Harbour",
        ["The Quiet Ferns"],
        "2019-06-14",
        [200, 210, 230, 190],
        "000000000201",
    ),
    (
        "Saltmarsh",
        ["The Quiet Ferns", "Ode Kettle"],
        "2024-02-02",
        [500, 450],
        "000000000202",
    ),
    ("Brass Weather", ["Ode Kettle"], "2026-11-06", [380, 420, 360], "000000000301"),
    (
        "Night Ferry",
        ["Calder Moss"],
        "2012-10-01",
        [330, 340, 350, 360],
        "000000000401",
    ),
]


def album_object(title, artists, released, lengths, upc):
    key = sid(title)
    return {
        "album_type": "album",
        "total_tracks": len(lengths),
        "id": key,
        "uri": f"spotify:album:{key}",
        "name": title,
        "release_date": released,
        "release_date_precision": "day",
        "images": [
            {"url": f"https://i.scdn.test/{key}.jpg", "width": 640, "height": 640}
        ],
        "artists": [artist(a) for a in artists],
        "external_ids": {"upc": upc},
        "_lengths": lengths,
    }


def public(album):
    return {k: v for k, v in album.items() if not k.startswith("_")}


def tracks_of(album):
    return [
        {
            "id": sid(f"{album['id']}:{i}"),
            "uri": f"spotify:track:{sid(album['id'] + ':' + str(i))}",
            "name": f"{album['name']} {i + 1}",
            "duration_ms": seconds * 1000,
            "track_number": i + 1,
            "artists": album["artists"],
        }
        for i, seconds in enumerate(album["_lengths"])
    ]


def challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class FakeSpotify:
    def __init__(self, redirect_uris=("https://palinsesto.test/api/spotify/callback",)):
        self.redirect_uris = set(redirect_uris)
        self.allowlisted = True
        self.premium = True
        self.albums = {a["id"]: a for a in (album_object(*row) for row in CATALOG)}
        self.me_id = "synthetic-listener"
        # Saved albums, as album IDs; sync always imports these.
        self.saved = [self.by_title("Tidal Lamps")["id"]]
        # The largest page this fake returns, below Spotify's own limits, so
        # tests can make sync page through short lists.
        self.max_page = 50
        # Answer this many Web API calls with 429 before serving again.
        self.rate_limited = 0
        # The Retry-After header sent with each 429, in seconds.
        self.retry_after = "0"
        # When set, write a playlist's items this many more times, then answer
        # 503, as when Spotify fails between the batches of one Send.
        self.item_writes_left: int | None = None
        # Web API requests served (or refused) per path, for request budgets.
        self.calls: Counter[str] = Counter()
        # When each saved album was saved; set the first time it is listed.
        self.saved_at: dict[str, str] = {}
        self.codes: dict[str, dict] = {}
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.playlists: dict[str, dict] = {}
        self.page_size = 50
        self.app = Starlette(
            routes=[
                Route("/authorize", self.authorize),
                Route("/api/token", self.token, methods=["POST"]),
                Route("/v1/me", self.me),
                Route("/v1/me/albums", self.saved_albums),
                Route("/v1/me/playlists", self.playlist_list),
                Route("/v1/albums/{id}", self.album),
                Route("/v1/albums/{id}/tracks", self.album_tracks),
                Route("/v1/search", self.search),
                Route("/v1/me/playlists", self.create_playlist, methods=["POST"]),
                Route("/v1/playlists/{id}", self.describe, methods=["PUT"]),
                Route("/v1/playlists/{id}/images", self.upload_cover, methods=["PUT"]),
                Route(
                    "/v1/playlists/{id}/items",
                    self.playlist_items,
                    methods=["GET", "PUT", "POST"],
                ),
            ]
        )

    def revoke(self):
        self.refresh_tokens.clear()
        self.access_tokens.clear()

    # accounts.spotify.com

    async def authorize(self, request: Request):
        q = dict(request.query_params)
        if q.get("client_id") != CLIENT_ID:
            return HTMLResponse("INVALID_CLIENT: Invalid client", status_code=400)
        if q.get("redirect_uri") not in self.redirect_uris:
            # Spotify shows this on its own page; the app never hears about it.
            return HTMLResponse("INVALID_CLIENT: Invalid redirect URI", status_code=400)
        assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(16)
        self.codes[code] = q
        target = (
            q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]})
        )
        return RedirectResponse(target, status_code=302)

    def deny(self, request: Request) -> str:
        """A redirect as if the person pressed Cancel on Spotify's consent page."""
        q = dict(request.query_params)
        return (
            q["redirect_uri"]
            + "?"
            + urlencode({"error": "access_denied", "state": q["state"]})
        )

    async def token(self, request: Request):
        auth = request.headers.get("authorization", "")
        expected = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if auth != f"Basic {expected}":
            return JSONResponse(
                {
                    "error": "invalid_client",
                    "error_description": "Invalid client secret",
                },
                status_code=400,
            )
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        grant = form.get("grant_type")
        if grant == "client_credentials":
            return self.issue(refresh=False)
        if grant == "authorization_code":
            params = self.codes.pop(form.get("code", ""), None)
            if params is None:
                return self.invalid_grant("Invalid authorization code")
            if form.get("redirect_uri") != params["redirect_uri"]:
                return self.invalid_grant("Invalid redirect URI")
            if challenge(form.get("code_verifier", "")) != params["code_challenge"]:
                return self.invalid_grant("code_verifier was incorrect")
            return self.issue(refresh=True, scope=params.get("scope", ""))
        if grant == "refresh_token":
            if form.get("refresh_token") not in self.refresh_tokens:
                return self.invalid_grant("Refresh token revoked")
            return self.issue(refresh=False)
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    def invalid_grant(self, description):
        return JSONResponse(
            {"error": "invalid_grant", "error_description": description},
            status_code=400,
        )

    def issue(self, *, refresh, scope=""):
        access = secrets.token_urlsafe(16)
        self.access_tokens.add(access)
        body = {"access_token": access, "token_type": "Bearer", "expires_in": 3600}
        if refresh:
            token = secrets.token_urlsafe(16)
            self.refresh_tokens.add(token)
            body["refresh_token"] = token
            body["scope"] = scope
        return JSONResponse(body)

    # api.spotify.com/v1

    def refuse(self, request: Request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.access_tokens:
            return error(401, "The access token expired")
        self.calls[request.url.path.removeprefix("/v1")] += 1
        if self.rate_limited:
            self.rate_limited -= 1
            refused = error(429, "API rate limit exceeded")
            refused.headers["Retry-After"] = self.retry_after
            return refused
        if not self.premium:
            return error(
                403, "Active premium subscription required for the owner of the app."
            )
        if not self.allowlisted:
            return error(
                403,
                "Check settings on developer.spotify.com/dashboard, "
                "the user may not be registered.",
            )
        return None

    async def me(self, request):
        return self.refuse(request) or JSONResponse(
            {"id": "synthetic-listener", "display_name": "Synthetic Listener"}
        )

    def page(self, request, items, path):
        """Spotify's paging object, with `next` while more items remain."""
        offset = int(request.query_params.get("offset", 0))
        limit = min(int(request.query_params.get("limit", 20)), self.max_page)
        end = offset + limit
        following = (
            f"{API}{path}?offset={end}&limit={limit}" if end < len(items) else None
        )
        return JSONResponse(
            {"items": items[offset:end], "next": following, "total": len(items)}
        )

    async def saved_albums(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        for key in self.saved:
            if key not in self.saved_at:
                # Each newly listed save is a minute after the last one.
                minute = len(self.saved_at)
                self.saved_at[key] = (
                    f"2024-03-01T{minute // 60:02d}:{minute % 60:02d}:00Z"
                )
        # Spotify lists saved albums newest saved first.
        newest = sorted(self.saved, key=self.saved_at.__getitem__, reverse=True)
        items = [
            {"added_at": self.saved_at[key], "album": self.full(self.albums[key])}
            for key in newest
        ]
        return self.page(request, items, "/me/albums")

    async def playlist_list(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        items = [
            {
                "id": key,
                "uri": f"spotify:playlist:{key}",
                "name": p["name"],
                "owner": {"id": p.get("owner", self.me_id)},
                # Changes whenever the playlist's items change, as Spotify's does.
                "snapshot_id": hashlib.sha256(
                    "\n".join(p["items"]).encode()
                ).hexdigest()[:16],
            }
            for key, p in self.playlists.items()
        ]
        return self.page(request, items, "/me/playlists")

    def add_playlist(self, name, tracks, owner=None):
        """A playlist in the listener's library; tracks are (album title, index)
        pairs, or "local" for a local file."""
        key = sid(f"playlist:{name}:{len(self.playlists)}")
        uris = [
            t if t == "local" else tracks_of(self.by_title(t[0]))[t[1]]["uri"]
            for t in tracks
        ]
        self.playlists[key] = {
            "name": name,
            "public": False,
            "items": uris,
            "owner": owner or self.me_id,
        }
        return key

    def full(self, album):
        tracks = tracks_of(album)
        following = (
            f"{API}/albums/{album['id']}/tracks?offset={self.page_size}"
            if len(tracks) > self.page_size
            else None
        )
        return {
            **public(album),
            "tracks": {"items": tracks[: self.page_size], "next": following},
        }

    async def album(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        found = self.albums.get(request.path_params["id"])
        if not found:
            return error(404, "Non existing id")
        return JSONResponse(self.full(found))

    async def album_tracks(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        found = self.albums[request.path_params["id"]]
        offset = int(request.query_params.get("offset", 0))
        tracks = tracks_of(found)
        page = tracks[offset : offset + self.page_size]
        end = offset + self.page_size
        following = (
            f"{API}/albums/{found['id']}/tracks?offset={end}"
            if end < len(tracks)
            else None
        )
        return JSONResponse({"items": page, "next": following})

    async def search(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        limit = int(request.query_params.get("limit", 5))
        if limit > 10:
            return error(400, "Invalid limit")
        words = request.query_params["q"].lower().split()
        found = [
            public(a)
            for a in self.albums.values()
            if all(
                w in f"{a['name']} {' '.join(x['name'] for x in a['artists'])}".lower()
                for w in words
            )
        ]
        return JSONResponse({"albums": {"items": found[:limit]}})

    async def create_playlist(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        body = await request.json()
        if not valid_description(body.get("description", "")):
            return error(400, "Invalid description")
        key = sid(body["name"] + str(len(self.playlists)))
        self.playlists[key] = {
            "name": body["name"],
            "public": body["public"],
            "description": body.get("description", ""),
            "items": [],
        }
        return JSONResponse(
            {"id": key, "uri": f"spotify:playlist:{key}"}, status_code=201
        )

    async def describe(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        body = await request.json()
        if not valid_description(body.get("description", "")):
            return error(400, "Invalid description")
        self.playlists[request.path_params["id"]].update(body)
        return Response(status_code=200)

    async def upload_cover(self, request):
        """Spotify takes a base64 JPEG body of at most 256 KB."""
        refused = self.refuse(request)
        if refused:
            return refused
        body = await request.body()
        if request.headers.get("content-type") != "image/jpeg" or len(body) > 256_000:
            return error(400, "Invalid image")
        try:
            jpeg = base64.b64decode(body, validate=True)
        except ValueError:
            return error(400, "Invalid base64")
        if not jpeg.startswith(b"\xff\xd8"):
            return error(400, "Not a JPEG")
        self.playlists[request.path_params["id"]]["cover"] = jpeg
        return Response(status_code=202)

    async def playlist_items(self, request):
        refused = self.refuse(request)
        if refused:
            return refused
        key = request.path_params["id"]
        playlist = self.playlists[key]
        if request.method == "GET":
            return self.page(
                request, self.playlist_entries(playlist), f"/playlists/{key}/items"
            )
        uris = (await request.json())["uris"]
        if len(uris) > 100:
            return error(400, "Too many items")
        if self.item_writes_left is not None:
            if not self.item_writes_left:
                return error(503, "Service unavailable")
            self.item_writes_left -= 1
        playlist["items"] = (
            uris if request.method == "PUT" else playlist["items"] + uris
        )
        return JSONResponse({"snapshot_id": secrets.token_hex(8)}, status_code=201)

    def playlist_entries(self, playlist):
        by_uri = {
            t["uri"]: {**t, "type": "track", "album": public(a)}
            for a in self.albums.values()
            for t in tracks_of(a)
        }
        local = {"uri": "spotify:local:::Home+Tape:180", "type": "track", "album": {}}
        return [
            {"is_local": True, "item": local}
            if uri == "local"
            else {"is_local": False, "item": by_uri[uri]}
            for uri in playlist["items"]
        ]

    def by_title(self, title):
        return next(a for a in self.albums.values() if a["name"] == title)


def valid_description(text: str) -> bool:
    """Spotify keeps a description to 300 characters on one line."""
    return len(text) <= 300 and "\n" not in text


def error(status, message):
    return JSONResponse(
        {"error": {"status": status, "message": message}}, status_code=status
    )


# For local development: uv run uvicorn tests.fakes.spotify_server:app --port 55440
# with SPOTIFY_ACCOUNTS_URL=http://127.0.0.1:55440 and SPOTIFY_API_URL=http://127.0.0.1:55440/v1.
fake = FakeSpotify(
    redirect_uris=(
        os.environ.get(
            "PALINSESTO_TEST_SPOTIFY_REDIRECT",
            "http://127.0.0.1:55438/api/spotify/callback",
        ),
    )
)
app = fake.app
