"""A small fake of MusicBrainz, ListenBrainz Labs and Wikidata, for tests.

One Starlette app serves all three: `/ws/2/...` stands in for MusicBrainz,
`/similar-artists/json` for ListenBrainz Labs, `/1/explore/fresh-releases/`
for ListenBrainz Fresh Releases (the titles in `fresh`), and `/sparql` and `/w/api.php`
for Wikidata. Response shapes follow the real services. Every album, artist
and award here is invented, and the albums match tests/fakes/spotify_server.py.

Every release has one 40-minute track. Searches by artist ID (`arid:`)
return every album by those artists, paged, for Prep's new release
scan. `released` sets an album's first-release date (default 2020-01-01);
`extra` adds release groups in the GROUPS shape.

Switches: `busy` answers that many MusicBrainz requests with 503 and
Retry-After 0, as MusicBrainz does when its limit is hit. `user_agents` keeps
the User-Agent of every request, and `paths` its path. Each release links
Spotify's album for its title unless the title is in `unlinked`.
"""

import re
import uuid

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.fakes.spotify_server import sid

MUSICBRAINZ = "https://musicbrainz.test/ws/2"
LISTENBRAINZ = "https://labs.listenbrainz.test"
WIKIDATA_SPARQL = "https://query.wikidata.test/sparql"
WIKIDATA_API = "https://wikidata.test/w/api.php"


def mbid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "palinsesto-test:" + seed))


# (title, artists, MusicBrainz search score, genre votes)
GROUPS = [
    (
        "Tidal Lamps",
        ["Marisol Vane"],
        100,
        [("roots reggae", 3), ("dub", 2), ("jazz", 4)],
    ),
    ("Paper Harbour", ["The Quiet Ferns"], 100, [("spiritual jazz", 4), ("folk", 1)]),
    ("Night Ferry", ["Calder Moss"], 98, [("afrobeat", 2)]),
    # Matched only below the confidence bar: never linked.
    ("Brass Weather", ["Ode Kettle"], 70, [("brass band", 5)]),
    ("Saltmarsh", ["The Quiet Ferns", "Ode Kettle"], 100, [("ambient", 6)]),
    # "Low Orbit" is not on this MusicBrainz at all.
]
SIMILAR = {"Marisol Vane": [("Calder Moss", 4200), ("Juniper Static", 3100)]}
# Each album's label, and who plays on it beyond its credited artists:
# (name, relationship type, attributes, recordings).
LABELS = {"Tidal Lamps": "Harbour Sound", "Night Ferry": "Harbour Sound"}
PLAYERS = {
    "Tidal Lamps": [
        ("Ode Kettle", "instrument", ["bass guitar"], 4),
        ("Wren Tally", "producer", [], 4),
    ]
}
AWARD = ("Q900001", "Golden Reed Award for Best Dub Album")
HONOREES = [("Tidal Lamps", "Marisol Vane", "won", 2026)]


def _quoted(query: str, field: str) -> str | None:
    found = re.search(field + r':"([^"]*)"', query)
    return found.group(1).strip() if found else None


class FakeSources:
    def __init__(self):
        self.busy = 0
        self.user_agents: list[str] = []
        self.paths: list[str] = []
        self.released: dict[str, str] = {}
        self.extra: list[tuple] = []
        # Spotify album ID -> the GROUPS title whose release MusicBrainz links.
        self.spotify_links: dict[str, str] = {}
        # Titles whose releases link no Spotify album (the rest link the fake
        # Spotify's own ID for the title).
        self.unlinked: set[str] = set()
        # Titles of groups Fresh Releases lists, released on their `released` day.
        self.fresh: list[str] = []
        self.app = Starlette(
            routes=[
                Route("/ws/2/release-group/", self.find_groups),
                Route("/ws/2/release-group/{id}", self.group),
                Route("/ws/2/release-group", self.artist_groups),
                Route("/ws/2/release", self.releases),
                Route("/ws/2/release/", self.find_releases),
                Route("/ws/2/release/{id}", self.release),
                Route("/ws/2/url", self.url),
                Route("/ws/2/artist/", self.find_artists),
                Route("/similar-artists/json", self.similar),
                Route("/1/explore/fresh-releases/", self.fresh_releases),
                Route("/sparql", self.sparql),
                Route("/w/api.php", self.search_entities),
            ]
        )

    def _seen(self, request: Request) -> JSONResponse | None:
        self.user_agents.append(request.headers.get("user-agent", ""))
        self.paths.append(request.url.path)
        if request.url.path.startswith("/ws/2") and self.busy:
            self.busy -= 1
            return JSONResponse(
                {"error": "busy"}, status_code=503, headers={"Retry-After": "0"}
            )
        return None

    @property
    def groups(self) -> list[tuple]:
        return GROUPS + self.extra

    def _group(self, row, *, genres: bool, score: int | None = None) -> dict:
        title, names, found_score, votes = row
        data = {
            "id": mbid(title),
            "title": title,
            "primary-type": "Album",
            "first-release-date": self.released.get(title, "2020-01-01"),
            "artist-credit": [
                {"name": n, "artist": {"id": mbid(n), "name": n}} for n in names
            ],
        }
        if score is not None:
            data["score"] = score
        if genres:
            data["genres"] = [{"name": g, "count": c} for g, c in votes]
        return data

    async def find_groups(self, request: Request):
        if refused := self._seen(request):
            return refused
        query = request.query_params.get("query", "")
        wanted = set(re.findall(r"arid:([0-9a-f-]{36})", query))
        if wanted:
            found = [
                self._group(row, genres=False, score=100)
                for row in self.groups
                if wanted & {mbid(n) for n in row[1]}
            ]
            offset = int(request.query_params.get("offset", 0))
            limit = int(request.query_params.get("limit", 25))
            return JSONResponse(
                {"count": len(found), "release-groups": found[offset : offset + limit]}
            )
        title, artist, tag = (
            _quoted(query, "releasegroup"),
            _quoted(query, "artist"),
            _quoted(query, "tag"),
        )
        found = []
        for row in self.groups:
            if title and row[0].casefold() != title.casefold():
                continue
            if artist and artist.casefold() not in {a.casefold() for a in row[1]}:
                continue
            if tag and tag.casefold() not in {g for g, _ in row[3]}:
                continue
            found.append(self._group(row, genres=False, score=row[2]))
        return JSONResponse({"count": len(found), "release-groups": found})

    async def group(self, request: Request):
        if refused := self._seen(request):
            return refused
        for row in self.groups:
            if mbid(row[0]) == request.path_params["id"]:
                return JSONResponse(self._group(row, genres=True))
        return JSONResponse({"error": "Not Found"}, status_code=404)

    def _release(self, row) -> dict:
        label = LABELS.get(row[0])
        return {
            "id": mbid("release:" + row[0]),
            "title": row[0],
            "date": "2020-01-01",
            "label-info": [{"label": {"id": mbid(label), "name": label}}]
            if label
            else [],
            "relations": [
                {"url": {"resource": f"https://open.spotify.com/album/{ref}"}}
                for ref in [r for r, t in self.spotify_links.items() if t == row[0]]
                or ([] if row[0] in self.unlinked else [sid(row[0])])
            ],
        }

    async def releases(self, request: Request):
        """Browse a release group's releases (inc=labels url-rels)."""
        if refused := self._seen(request):
            return refused
        wanted = request.query_params.get("release-group")
        found = [self._release(r) for r in self.groups if mbid(r[0]) == wanted]
        return JSONResponse({"release-count": len(found), "releases": found})

    async def release(self, request: Request):
        """One release with its artist and recording relationships."""
        if refused := self._seen(request):
            return refused
        for row in self.groups:
            if mbid("release:" + row[0]) != request.path_params["id"]:
                continue
            relations = [
                {
                    "type": kind,
                    "attributes": attrs,
                    "artist": {"id": mbid(n), "name": n},
                }
                for n, kind, attrs, count in PLAYERS.get(row[0], [])
                for _ in range(count)
            ]
            return JSONResponse(
                {
                    **self._release(row),
                    "artist-credit": self._group(row, genres=False)["artist-credit"],
                    "release-group": {
                        "id": mbid(row[0]),
                        "first-release-date": self.released.get(row[0], "2020-01-01"),
                    },
                    "media": [
                        {
                            "tracks": [
                                {
                                    "length": 2_400_000,
                                    "recording": {"relations": relations},
                                }
                            ]
                        }
                    ],
                }
            )
        return JSONResponse({"error": "Not Found"}, status_code=404)

    async def url(self, request: Request):
        """A URL lookup with its release relationships (inc=release-rels)."""
        if refused := self._seen(request):
            return refused
        album_id = request.query_params.get("resource", "").rsplit("/", 1)[-1]
        title = self.spotify_links.get(album_id)
        if title is None:
            return JSONResponse({"error": "Not Found"}, status_code=404)
        release = {"id": mbid("release:" + title), "title": title}
        return JSONResponse({"relations": [{"type": "streaming", "release": release}]})

    async def find_releases(self, request: Request):
        """Search releases by label ID (laid:...), as the label trail does, or by
        title and artist (release:"..." AND artist:"..."), as library sync does."""
        if refused := self._seen(request):
            return refused
        query = request.query_params.get("query", "")
        found = re.search(r"laid:([0-9a-f-]+)", query)
        title, artist = _quoted(query, "release"), _quoted(query, "artist")
        rows = [
            r
            for r in self.groups
            if (found and mbid(LABELS.get(r[0], "")) == found[1])
            or (title and r[0].casefold() == title.casefold() and artist in r[1])
        ]
        releases = [
            {
                **self._release(r),
                "score": r[2] if title else 100,
                "artist-credit": self._group(r, genres=False)["artist-credit"],
                "release-group": {
                    "id": mbid(r[0]),
                    "title": r[0],
                    "primary-type": "Album",
                    "secondary-types": [],
                },
            }
            for r in rows
        ]
        return JSONResponse({"count": len(releases), "releases": releases})

    async def artist_groups(self, request: Request):
        """Browse an artist's release groups."""
        if refused := self._seen(request):
            return refused
        wanted = request.query_params.get("artist")
        found = [
            {**self._group(r, genres=False), "secondary-types": []}
            for r in self.groups
            if wanted in {mbid(n) for n in r[1]}
        ]
        return JSONResponse({"release-groups": found})

    async def find_artists(self, request: Request):
        if refused := self._seen(request):
            return refused
        name = _quoted(request.query_params.get("query", ""), "artist") or ""
        names = {n for row in self.groups for n in row[1]}
        found = [
            {"id": mbid(n), "name": n, "score": 100}
            for n in names
            if n.casefold() == name.casefold()
        ]
        return JSONResponse({"artists": found})

    async def similar(self, request: Request):
        self._seen(request)
        wanted = request.query_params.get("artist_mbids")
        for name, rows in SIMILAR.items():
            if mbid(name) == wanted:
                return JSONResponse(
                    [{"artist_mbid": wanted, "name": name, "score": 9999}]
                    + [{"artist_mbid": mbid(n), "name": n, "score": s} for n, s in rows]
                )
        return JSONResponse([])

    async def fresh_releases(self, request: Request):
        self._seen(request)
        rows = [r for r in self.groups if r[0] in self.fresh]
        return JSONResponse(
            {
                "payload": {
                    "releases": [
                        {
                            "artist_credit_name": " & ".join(names),
                            "artist_mbids": [mbid(n) for n in names],
                            "release_date": self.released.get(title, "2020-01-01"),
                            "release_group_mbid": mbid(title),
                            "release_group_primary_type": "Album",
                            "release_mbid": mbid("release:" + title),
                            "release_name": title,
                            "release_tags": [],
                        }
                        for title, names, _, _ in rows
                    ]
                }
            }
        )

    async def search_entities(self, request: Request):
        self._seen(request)
        text = request.query_params.get("search", "").casefold()
        hits = [AWARD] if text and text in AWARD[1].casefold() else []
        return JSONResponse(
            {
                "search": [
                    {"id": q, "label": label, "description": "award"}
                    for q, label in hits
                ]
            }
        )

    async def sparql(self, request: Request):
        self._seen(request)
        query = request.query_params.get("query", "")

        def literal(value):
            return {"type": "literal", "value": str(value)}

        rows = []
        for album, _artist, outcome, year in HONOREES:
            album_statement = f'"{mbid(album)}"' in query
            if f"wd:{AWARD[0]}" in query or album_statement:
                rows.append(
                    {
                        "subjectLabel": literal(album),
                        "awardLabel": literal(AWARD[1]),
                        "outcome": literal(outcome),
                        "year": literal(year),
                        "isAlbum": literal("true"),
                    }
                )
        return JSONResponse({"head": {"vars": []}, "results": {"bindings": rows}})
