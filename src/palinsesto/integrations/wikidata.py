"""Wikidata adapter: awards and nominations, such as Grammys, by SPARQL.

No key. Wikimedia's User-Agent policy applies, and the query service throttles
with 429 and Retry-After, so calls go through the shared pacer. Only validated
values reach a query: Q-IDs matching QID, MusicBrainz IDs as UUIDs, and years
as integers. Free text is looked up with wbsearchentities, never put in SPARQL.
"""

import re
from dataclasses import dataclass
from uuid import UUID

import httpx

from palinsesto.integrations.pacing import Pacer, SourceError, json_of, polite_get

SERVICE = "wikidata"
SPARQL_URL = "https://query.wikidata.org/sparql"
API_URL = "https://www.wikidata.org/w/api.php"
QID = re.compile(r"^Q[0-9]{1,12}$")
INTERVAL = 1.0
_pacer = Pacer()


# Award statements: P166 award received, P1411 nominated for. Qualifiers: P585
# point in time, P805 the ceremony (with its own date), P1686 the work.
def _statements(award: str) -> str:
    return f"""
  {{ ?subject p:P1411 ?st . ?st ps:P1411 {award} . BIND("nominated" AS ?outcome) }}
  UNION {{ ?subject p:P166 ?st . ?st ps:P166 {award} . BIND("won" AS ?outcome) }}
  OPTIONAL {{ ?st pq:P1686 ?work }}
  OPTIONAL {{ ?st pq:P585 ?t }}
  OPTIONAL {{ ?st pq:P805 ?ceremony . ?ceremony wdt:P585 ?ct }}
  BIND(YEAR(COALESCE(?t, ?ct)) AS ?year)
"""


_LABELS = 'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }'


@dataclass(frozen=True)
class Award:
    award: str
    outcome: str  # "won" or "nominated"
    year: int | None
    subject: str  # the album or artist the statement is on
    work: str | None  # the album named on an artist's statement
    subject_is_album: bool


@dataclass(frozen=True)
class Entity:
    qid: str
    label: str
    description: str


def _value(row: dict, key: str) -> str | None:
    return row[key]["value"] if key in row else None


def _awards(data: dict) -> list[Award]:
    found: list[Award] = []
    for row in data.get("results", {}).get("bindings", []):
        year = _value(row, "year")
        found.append(
            Award(
                award=_value(row, "awardLabel") or "",
                outcome=_value(row, "outcome") or "",
                year=int(year) if year and year.lstrip("-").isdigit() else None,
                subject=_value(row, "subjectLabel") or "",
                work=_value(row, "workLabel"),
                subject_is_album=_value(row, "isAlbum") == "true",
            )
        )
    return found


class Wikidata:
    def __init__(
        self,
        user_agent: str,
        *,
        sparql_url: str = SPARQL_URL,
        api_url: str = API_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        interval: float = INTERVAL,
    ):
        self.user_agent, self.sparql_url, self.api_url = user_agent, sparql_url, api_url
        self.transport, self.interval = transport, interval

    async def _get(self, operation, url, params, accept="application/json"):
        response = await polite_get(
            _pacer,
            SERVICE,
            operation,
            url,
            params=params,
            user_agent=self.user_agent,
            interval=self.interval,
            transport=self.transport,
            accept=accept,
            timeout=65,
        )
        data = json_of(SERVICE, response)
        if not isinstance(data, dict):
            raise SourceError(SERVICE, "unavailable")
        return data

    async def _sparql(self, operation: str, query: str) -> list[Award]:
        data = await self._get(
            operation,
            self.sparql_url,
            {"query": query},
            accept="application/sparql-results+json",
        )
        return _awards(data)

    async def find(self, text: str, limit: int = 5) -> list[Entity]:
        """Items whose label matches, such as an award's name."""
        data = await self._get(
            "find",
            self.api_url,
            {
                "action": "wbsearchentities",
                "search": text,
                "language": "en",
                "type": "item",
                "limit": limit,
                "format": "json",
            },
        )
        return [
            Entity(e["id"], e.get("label") or "", e.get("description") or "")
            for e in data.get("search") or []
            if QID.match(e.get("id") or "")
        ]

    async def awards_of(
        self, *, album_mbid: UUID | None = None, artist_mbid: UUID | None = None
    ) -> list[Award]:
        """Awards won and nominations of an album or artist, by MusicBrainz ID."""
        if (album_mbid is None) == (artist_mbid is None):
            raise ValueError("Give exactly one MusicBrainz ID.")
        prop, mbid = ("P436", album_mbid) if album_mbid else ("P434", artist_mbid)
        query = f"""
SELECT ?subjectLabel ?awardLabel ?outcome ?year ?workLabel ?isAlbum WHERE {{
  ?subject wdt:{prop} "{UUID(str(mbid))}" .
  {_statements("?award")}
  BIND({"true" if album_mbid else "false"} AS ?isAlbum)
  {_LABELS}
}} ORDER BY DESC(?year) LIMIT 60"""
        return await self._sparql("awards_of", query)

    async def honorees(self, award_qid: str, year: int | None = None) -> list[Award]:
        """Who won or was nominated for an award, newest first."""
        if not QID.match(award_qid):
            raise ValueError("Not a Wikidata item ID.")
        when = f"FILTER(?year = {int(year)})" if year is not None else ""
        query = f"""
SELECT ?subjectLabel ?awardLabel ?outcome ?year ?workLabel ?isAlbum WHERE {{
  {_statements("wd:" + award_qid)}
  BIND(wd:{award_qid} AS ?award)
  {when}
  BIND(EXISTS {{ ?subject wdt:P31/wdt:P279* wd:Q482994 }} AS ?isAlbum)
  {_LABELS}
}} ORDER BY DESC(?year) LIMIT 80"""
        return await self._sparql("honorees", query)
