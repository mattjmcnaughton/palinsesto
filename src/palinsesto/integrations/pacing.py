"""Polite HTTP for the open music databases: MusicBrainz, ListenBrainz, Wikidata.

Their terms ask every client to identify itself and go slowly:

- MusicBrainz allows one request a second per IP, needs a User-Agent with a
  contact, and answers 503 (with Retry-After) when that or its global limit is
  hit (https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting).
- ListenBrainz asks for at most one call a second and the same User-Agent.
- Wikidata's query service follows Wikimedia's User-Agent policy and answers
  429 with Retry-After over its limits.

Each service has one Pacer per process, shared by background jobs and tool
calls. It sends one request at a time and keeps `interval` seconds between
responses and the next request, longer when the service asks. Errors carry
only a fixed code; never log a query, which can name the owner's albums.
"""

import asyncio
import time

import httpx
import structlog

log = structlog.get_logger(__name__)

ATTEMPTS = 4
# The longest Retry-After honoured inside one call; longer means "busy".
MAX_WAIT = 10.0


class SourceError(Exception):
    """A failed call to an open music database: `busy` or `unavailable`."""

    def __init__(self, service: str, code: str):
        self.service, self.code = service, code
        super().__init__(f"{service}_{code}")


class Pacer:
    """One request at a time to one service, spaced at least `interval` apart."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.ready_at = 0.0


def retry_after(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("retry-after", "1")))
    except ValueError:
        return 1.0


async def polite_get(
    pacer: Pacer,
    service: str,
    operation: str,
    url: str,
    *,
    params: dict,
    user_agent: str,
    interval: float,
    transport: httpx.AsyncBaseTransport | None = None,
    accept: str = "application/json",
    timeout: float = 20,
) -> httpx.Response:
    """GET under the service's pacer; retries 429 and 5xx after Retry-After,
    and a dropped connection or timeout after the interval.

    Returns any other response for the caller to read. Raises SourceError
    `busy` when the service keeps refusing, `unavailable` when unreachable.
    """
    headers = {"User-Agent": user_agent, "Accept": accept}
    code = "busy"
    for _ in range(ATTEMPTS):
        async with pacer.lock:
            wait = pacer.ready_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            started = time.monotonic()
            try:
                async with httpx.AsyncClient(
                    transport=transport, timeout=timeout, follow_redirects=True
                ) as client:
                    response = await client.get(url, params=params, headers=headers)
            except httpx.TransportError:
                # A reset, refused connection or timeout is often a passing
                # blip: the same paced retry as a 5xx.
                pacer.ready_at = time.monotonic() + interval
                log.warning("source_request_dropped", service=service, op=operation)
                code = "unavailable"
                continue
            except httpx.HTTPError:
                pacer.ready_at = time.monotonic() + interval
                log.warning("source_request_failed", service=service, op=operation)
                raise SourceError(service, "unavailable") from None
            # 429 and 503 are the rate limit; a passing 500, 502 or 504 gets the
            # same paced retry instead of failing a long job outright.
            refused = response.status_code in (429, 500, 502, 503, 504)
            code = "busy"
            pause = max(interval, retry_after(response)) if refused else interval
            pacer.ready_at = time.monotonic() + min(pause, MAX_WAIT)
            log.info(
                "source_request",
                service=service,
                op=operation,
                status=response.status_code,
                ms=round((time.monotonic() - started) * 1000),
            )
        if not refused:
            return response
        if retry_after(response) > MAX_WAIT:
            break
    raise SourceError(service, code)


def json_of(service: str, response: httpx.Response):
    """The JSON body of a 200 response, or SourceError `unavailable`."""
    if response.status_code != 200:
        raise SourceError(service, "unavailable")
    try:
        return response.json()
    except ValueError:
        raise SourceError(service, "unavailable") from None
