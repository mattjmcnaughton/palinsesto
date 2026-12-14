"""ListenBrainz adapter: artists similar to an artist, from listening sessions.

No key. The Labs similar-artists dataset is keyed by MusicBrainz artist MBIDs.
ListenBrainz asks for at most one call a second and a User-Agent with a
contact, so calls go through the shared pacer (integrations/pacing.py).
"""

from dataclasses import dataclass

import httpx

from palinsesto.integrations.pacing import Pacer, SourceError, json_of, polite_get

SERVICE = "listenbrainz"
DEFAULT_URL = "https://labs.api.listenbrainz.org"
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


class ListenBrainz:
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
