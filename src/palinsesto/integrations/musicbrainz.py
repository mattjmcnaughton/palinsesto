"""MusicBrainz adapter: find release groups and artists, and read their genres.

No key. One request a second through the shared pacer (integrations/pacing.py),
with Palinsesto's User-Agent. Albums are MusicBrainz release groups; their
genres are community votes, read with `inc=genres`. Data is CC0.
"""

import re
from dataclasses import dataclass

import httpx

from palinsesto.integrations.pacing import Pacer, SourceError, json_of, polite_get

SERVICE = "musicbrainz"
DEFAULT_URL = "https://musicbrainz.org/ws/2"
INTERVAL = 1.0
# Artist IDs ORed into one release-group search; keeps the URL short.
ARTISTS_PER_SEARCH = 25
PAGE = 100
SPOTIFY_ALBUM = re.compile(r"https://open\.spotify\.com/album/([0-9A-Za-z]{22})")
_pacer = Pacer()


@dataclass(frozen=True)
class ReleaseGroup:
    mbid: str
    title: str
    artists: tuple[tuple[str, str], ...]  # (artist MBID, name)
    first_release: str | None
    primary_type: str | None
    score: int
    genres: tuple[tuple[str, int], ...] = ()  # (genre name, votes)
    # Compilation, Live, Remix and so on; empty for a studio album.
    secondary_types: tuple[str, ...] = ()

    @property
    def year(self) -> int | None:
        found = (self.first_release or "")[:4]
        return int(found) if found.isdigit() else None


@dataclass(frozen=True)
class Release:
    """One release (edition) of a release group, with its labels and the
    Spotify album MusicBrainz links it to, if any."""

    mbid: str
    date: str | None
    labels: tuple[tuple[str, str], ...]  # (label MBID, name)
    spotify: str | None = None  # spotify:album:…


@dataclass(frozen=True)
class Player:
    """Someone credited on a release: a player, singer or producer."""

    mbid: str
    name: str
    role: str  # "piano", "vocals", "producer"
    recordings: int


# Relationship types that name the people who made the music.
PLAYING = ("instrument", "vocal", "performer", "performing orchestra", "conductor")
MAKING = ("producer", "arranger")
NO_LABEL = "157afde4-4bf5-4039-8ad2-5a15acc85176"  # MusicBrainz's "[no label]"


@dataclass(frozen=True)
class Artist:
    mbid: str
    name: str
    disambiguation: str
    score: int
    genres: tuple[tuple[str, int], ...] = ()


def lucene(text: str) -> str:
    """A quoted Lucene phrase; MusicBrainz search is Lucene syntax."""
    return '"' + text.replace("\\", " ").replace('"', " ").strip() + '"'


def _genres(data: dict) -> tuple[tuple[str, int], ...]:
    return tuple(
        (g["name"], int(g.get("count") or 0))
        for g in data.get("genres") or []
        if g.get("name")
    )


def _group(data: dict) -> ReleaseGroup:
    return ReleaseGroup(
        mbid=data["id"],
        title=data.get("title") or "",
        artists=_credits(data),
        first_release=data.get("first-release-date") or None,
        primary_type=data.get("primary-type"),
        score=int(data.get("score") or 100),
        genres=_genres(data),
        secondary_types=tuple(data.get("secondary-types") or ()),
    )


def _credits(data: dict) -> tuple[tuple[str, str], ...]:
    return tuple(
        (c["artist"]["id"], c.get("name") or c["artist"].get("name") or "")
        for c in data.get("artist-credit") or []
        if isinstance(c, dict) and c.get("artist")
    )


def _role(relation: dict) -> str:
    kind = relation.get("type") or ""
    if kind in MAKING or kind == "conductor":
        return kind
    named = [a for a in relation.get("attributes") or [] if a not in ("guest", "solo")]
    if named:
        return named[0]
    return "vocals" if kind == "vocal" else "plays"


def players(release: dict) -> list[Player]:
    """Who plays, sings or produces on a release, most recordings first.

    Reads release-level and recording-level relationships; leaves out the
    album's own credited artists, engineers and designers.
    """
    leaders = {mbid for mbid, _ in _credits(release)}
    found: dict[str, list] = {}
    relations = list(release.get("relations") or [])
    for medium in release.get("media") or []:
        for track in medium.get("tracks") or []:
            relations += (track.get("recording") or {}).get("relations") or []
    for relation in relations:
        artist = relation.get("artist") or {}
        kind = relation.get("type")
        if not artist.get("id") or artist["id"] in leaders:
            continue
        if kind not in PLAYING and kind not in MAKING:
            continue
        seen = found.setdefault(artist["id"], [artist.get("name") or "", None, 0])
        # A player's role wins over producing; the first instrument named wins.
        if seen[1] is None or (seen[1] in MAKING and kind in PLAYING):
            seen[1] = _role(relation)
        seen[2] += 1
    result = [Player(mbid, n, role, count) for mbid, (n, role, count) in found.items()]
    result.sort(key=lambda p: (p.role in MAKING, -p.recordings, p.name))
    return result


class MusicBrainz:
    def __init__(
        self,
        user_agent: str,
        *,
        base_url: str = DEFAULT_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        interval: float = INTERVAL,
    ):
        self.user_agent, self.base = user_agent, base_url.rstrip("/")
        self.transport, self.interval = transport, interval

    async def _get(self, operation: str, path: str, params: dict) -> dict:
        response = await polite_get(
            _pacer,
            SERVICE,
            operation,
            self.base + path,
            params={**params, "fmt": "json"},
            user_agent=self.user_agent,
            interval=self.interval,
            transport=self.transport,
        )
        if response.status_code == 404:
            raise SourceError(SERVICE, "not_found")
        data = json_of(SERVICE, response)
        if not isinstance(data, dict):
            raise SourceError(SERVICE, "unavailable")
        return data

    async def find_albums(
        self, title: str, artist: str | None = None, limit: int = 5
    ) -> list[ReleaseGroup]:
        """Release groups matching a title and, if given, an artist name."""
        query = f"releasegroup:{lucene(title)}"
        if artist:
            query += f" AND artist:{lucene(artist)}"
        data = await self._get(
            "find_albums", "/release-group/", {"query": query, "limit": limit}
        )
        return [_group(g) for g in data.get("release-groups") or []]

    async def album(self, mbid: str) -> ReleaseGroup:
        """One release group with its genres and artist credits."""
        data = await self._get(
            "album", f"/release-group/{mbid}", {"inc": "genres artist-credits"}
        )
        return _group(data)

    async def albums_by_artists(
        self, artist_mbids: list[str], offset: int = 0
    ) -> tuple[list[ReleaseGroup], int]:
        """One page of albums by any of up to ARTISTS_PER_SEARCH artists, with
        first-release dates, and how many there are in all."""
        artists = " OR ".join(f"arid:{a}" for a in artist_mbids)
        data = await self._get(
            "albums_by_artists",
            "/release-group/",
            {
                "query": f"primarytype:album AND ({artists})",
                "limit": PAGE,
                "offset": offset,
            },
        )
        groups = [_group(g) for g in data.get("release-groups") or []]
        return groups, int(data.get("count") or len(groups))

    async def find_artists(self, name: str, limit: int = 5) -> list[Artist]:
        data = await self._get(
            "find_artists",
            "/artist/",
            {"query": f"artist:{lucene(name)}", "limit": limit},
        )
        return [
            Artist(
                a["id"],
                a.get("name") or "",
                a.get("disambiguation") or "",
                int(a.get("score") or 0),
                _genres(a),
            )
            for a in data.get("artists") or []
        ]

    async def releases(self, group_mbid: str) -> list[Release]:
        """The official releases of a release group, with their labels and
        Spotify links."""
        data = await self._get(
            "releases",
            "/release",
            {
                "release-group": group_mbid,
                "status": "official",
                "inc": "labels url-rels",
                "limit": 100,
            },
        )
        return [
            Release(
                r["id"],
                r.get("date") or None,
                tuple(
                    (i["label"]["id"], i["label"].get("name") or "")
                    for i in r.get("label-info") or []
                    if (i.get("label") or {}).get("id") and i["label"]["id"] != NO_LABEL
                ),
                next(
                    (
                        f"spotify:album:{m[1]}"
                        for x in r.get("relations") or []
                        if (
                            m := SPOTIFY_ALBUM.match(
                                (x.get("url") or {}).get("resource") or ""
                            )
                        )
                    ),
                    None,
                ),
            )
            for r in data.get("releases") or []
        ]

    async def players(self, release_mbid: str) -> list[Player]:
        """Who plays, sings or produces on one release (see `players`)."""
        data = await self._get(
            "players",
            f"/release/{release_mbid}",
            {"inc": "artist-credits recordings artist-rels recording-level-rels"},
        )
        return players(data)

    async def tracklist(self, release_mbid: str) -> tuple[int, int]:
        """One release's track count and length in seconds (0 when unknown)."""
        data = await self._get(
            "tracklist", f"/release/{release_mbid}", {"inc": "recordings"}
        )
        tracks = [t for m in data.get("media") or [] for t in m.get("tracks") or []]
        millis = sum(
            int(t.get("length") or (t.get("recording") or {}).get("length") or 0)
            for t in tracks
        )
        return len(tracks), millis // 1000

    async def label_albums(
        self, label_mbid: str, first_year: int, last_year: int, limit: int = 40
    ) -> list[ReleaseGroup]:
        """Albums a label released between two years, one per release group."""
        query = (
            f"laid:{label_mbid} AND date:[{first_year} TO {last_year}]"
            " AND primarytype:album AND status:official"
        )
        data = await self._get(
            "label_albums", "/release/", {"query": query, "limit": limit}
        )
        groups: dict[str, ReleaseGroup] = {}
        for release in data.get("releases") or []:
            group = release.get("release-group") or {}
            if not group.get("id") or group["id"] in groups:
                continue
            groups[group["id"]] = ReleaseGroup(
                mbid=group["id"],
                title=group.get("title") or release.get("title") or "",
                artists=_credits(release),
                first_release=release.get("date") or None,
                primary_type=group.get("primary-type"),
                score=int(release.get("score") or 0),
                secondary_types=tuple(group.get("secondary-types") or ()),
            )
        return list(groups.values())

    async def artist_albums(self, artist_mbid: str) -> list[ReleaseGroup]:
        """An artist's albums as leader, studio albums only."""
        data = await self._get(
            "artist_albums",
            "/release-group",
            {"artist": artist_mbid, "type": "album", "limit": 100},
        )
        found = [_group(g) for g in data.get("release-groups") or []]
        return [g for g in found if not g.secondary_types]

    async def albums_by_tag(self, tag: str, limit: int = 25) -> list[ReleaseGroup]:
        """Albums tagged with a genre, such as "roots reggae"."""
        query = f"tag:{lucene(tag)} AND primarytype:album"
        data = await self._get(
            "albums_by_tag", "/release-group/", {"query": query, "limit": limit}
        )
        return [_group(g) for g in data.get("release-groups") or []]


@dataclass(frozen=True)
class LinkedRelease:
    """A release MusicBrainz links to a Spotify album, with every track length."""

    mbid: str
    group_mbid: str
    title: str
    artists: tuple[tuple[str, str], ...]  # (artist MBID, name)
    date: str
    tracks: int
    seconds: int
    upc: str | None
    image_url: str | None


async def spotify_release(mb: "MusicBrainz", spotify_album_id: str):
    """The release linked to a Spotify album, or None when MusicBrainz has no
    link, no date, or a track without a length. Two requests."""
    try:
        found = await mb._get(
            "url",
            "/url",
            {
                "resource": f"https://open.spotify.com/album/{spotify_album_id}",
                "inc": "release-rels",
            },
        )
    except SourceError as error:
        if error.code == "not_found":
            return None
        raise
    mbid = next(
        (
            r["release"]["id"]
            for r in found.get("relations") or []
            if (r.get("release") or {}).get("id")
        ),
        None,
    )
    return None if mbid is None else await linked_release(mb, mbid)


async def searched_release(mb: "MusicBrainz", title: str, artist: str, tracks: int):
    """The best release found by title, artist and track count (score 90 or
    more), or None. Two requests; the caller checks the title still matches."""
    query = f"release:{lucene(title)} AND artist:{lucene(artist)}"
    if tracks:
        query += f" AND tracks:{tracks}"
    found = await mb._get("find_release", "/release/", {"query": query, "limit": 5})
    best = next(
        (
            r["id"]
            for r in found.get("releases") or []
            if int(r.get("score") or 0) >= 90 and r.get("id")
        ),
        None,
    )
    return None if best is None else await linked_release(mb, best)


async def linked_release(mb: "MusicBrainz", mbid: str):
    """One release with every track length, or None without them or a date."""
    data = await mb._get(
        "release_tracks",
        f"/release/{mbid}",
        {"inc": "recordings artist-credits release-groups"},
    )
    tracks = [t for m in data.get("media") or [] for t in m.get("tracks") or []]
    lengths = [
        t.get("length") or (t.get("recording") or {}).get("length") for t in tracks
    ]
    group = (data.get("release-group") or {}).get("id")
    # The first release of the album, not this edition's (often a reissue).
    date = (data.get("release-group") or {}).get("first-release-date") or data.get(
        "date"
    )
    if not tracks or not all(lengths) or not group or not date:
        return None
    art = data.get("cover-art-archive") or {}
    return LinkedRelease(
        mbid=mbid,
        group_mbid=group,
        title=data.get("title") or "",
        artists=_credits(data),
        date=date,
        tracks=len(tracks),
        seconds=round(sum(int(x) for x in lengths if x) / 1000),
        upc=data.get("barcode") or None,
        image_url=f"https://coverartarchive.org/release/{mbid}/front-500"
        if art.get("front")
        else None,
    )
