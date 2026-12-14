"""MusicBrainz adapter: find release groups and artists, and read their genres.

No key. One request a second through the shared pacer (integrations/pacing.py),
with Palinsesto's User-Agent. Albums are MusicBrainz release groups; their
genres are community votes, read with `inc=genres`. Data is CC0.
"""

from dataclasses import dataclass

import httpx

from palinsesto.integrations.pacing import Pacer, SourceError, json_of, polite_get

SERVICE = "musicbrainz"
DEFAULT_URL = "https://musicbrainz.org/ws/2"
INTERVAL = 1.0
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
        artists=tuple(
            (c["artist"]["id"], c.get("name") or c["artist"].get("name") or "")
            for c in data.get("artist-credit") or []
            if isinstance(c, dict) and c.get("artist")
        ),
        first_release=data.get("first-release-date") or None,
        primary_type=data.get("primary-type"),
        score=int(data.get("score") or 100),
        genres=_genres(data),
    )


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

    async def albums_by_tag(self, tag: str, limit: int = 25) -> list[ReleaseGroup]:
        """Albums tagged with a genre, such as "roots reggae"."""
        query = f"tag:{lucene(tag)} AND primarytype:album"
        data = await self._get(
            "albums_by_tag", "/release-group/", {"query": query, "limit": limit}
        )
        return [_group(g) for g in data.get("release-groups") or []]
