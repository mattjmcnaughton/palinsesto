"""ListenBrainz adapter: artists similar to an artist, from listening sessions,
and Fresh Releases, the albums MusicBrainz lists as released in recent days.

No key. The Labs similar-artists dataset is keyed by MusicBrainz artist MBIDs,
and every fresh release carries its MusicBrainz release group and artists.
ListenBrainz asks for at most one call a second and a User-Agent with a
contact, so calls go through the shared pacer (integrations/pacing.py).
"""

from dataclasses import dataclass

import httpx

from palinsesto.integrations.pacing import Pacer, SourceError, json_of, polite_get

SERVICE = "listenbrainz"
DEFAULT_URL = "https://labs.api.listenbrainz.org"
API_URL = "https://api.listenbrainz.org"
# The most Fresh Releases allows; 90 days is about 16 MB, so allow it time.
FRESH_DAYS = 90
FRESH_TIMEOUT = 45.0
# Sessions over the last 7500 days, as Navidrome and Jellyfin use.
ALGORITHM = (
    "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100"
    "_filter_True_skip_30"
)
INTERVAL = 1.0
_pacer = Pacer()


@dataclass(frozen=True)
class SimilarArtist:
    mbid: str
    name: str
    score: int


@dataclass(frozen=True)
class FreshRelease:
    group_mbid: str
    title: str
    artist: str
    artist_mbids: tuple[str, ...]
    released: str


class ListenBrainz:
    def __init__(
        self,
        user_agent: str,
        *,
        base_url: str = DEFAULT_URL,
        api_url: str = API_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        interval: float = INTERVAL,
    ):
        self.user_agent, self.base = user_agent, base_url.rstrip("/")
        self.api = api_url.rstrip("/")
        self.transport, self.interval = transport, interval

    async def fresh_albums(self, days: int = FRESH_DAYS) -> list[FreshRelease]:
        """Albums first released in the last `days` days, one per release group."""
        response = await polite_get(
            _pacer,
            SERVICE,
            "fresh_releases",
            self.api + "/1/explore/fresh-releases/",
            params={"days": days, "past": "true", "future": "false"},
            user_agent=self.user_agent,
            interval=self.interval,
            transport=self.transport,
            timeout=FRESH_TIMEOUT,
        )
        data = json_of(SERVICE, response)
        rows = ((data or {}).get("payload") or {}).get("releases")
        if not isinstance(rows, list):
            raise SourceError(SERVICE, "unavailable")
        found: dict[str, FreshRelease] = {}
        for row in rows:
            if (
                not isinstance(row, dict)
                or row.get("release_group_primary_type") != "Album"
                or not row.get("release_group_mbid")
                or not row.get("artist_mbids")
                or row["release_group_mbid"] in found
            ):
                continue
            found[row["release_group_mbid"]] = FreshRelease(
                row["release_group_mbid"],
                row.get("release_name") or "",
                row.get("artist_credit_name") or "",
                tuple(row["artist_mbids"]),
                row.get("release_date") or "",
            )
        return list(found.values())

    async def similar_artists(self, mbid: str, limit: int = 15) -> list[SimilarArtist]:
        response = await polite_get(
            _pacer,
            SERVICE,
            "similar_artists",
            self.base + "/similar-artists/json",
            params={"artist_mbids": mbid, "algorithm": ALGORITHM},
            user_agent=self.user_agent,
            interval=self.interval,
            transport=self.transport,
        )
        data = json_of(SERVICE, response)
        if not isinstance(data, list):
            raise SourceError(SERVICE, "unavailable")
        found = [
            SimilarArtist(row["artist_mbid"], row.get("name") or "", int(row["score"]))
            for row in data
            if isinstance(row, dict)
            and row.get("artist_mbid")
            and row["artist_mbid"] != mbid
            and row.get("score") is not None
        ]
        found.sort(key=lambda a: -a.score)
        return found[:limit]
