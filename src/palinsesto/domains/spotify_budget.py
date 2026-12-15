"""Pure: Palinsesto's own allowance of Spotify Web API requests.

Spotify blocks an app for about a day once it has made too many requests
(about 700 to 800 in a day tripped it). Palinsesto keeps well under that:
every request counts against DAILY requests in any 24 hours, kept as counts
per hour ({"2026-12-15T03": 12}). Background jobs may spend all but
OWNER_RESERVE of it, so sending a playlist by hand always has room.
"""

from datetime import UTC, datetime, timedelta

DAILY = 400
OWNER_RESERVE = 100
WINDOW = timedelta(hours=24)


def limit(background: bool) -> int:
    return DAILY - OWNER_RESERVE if background else DAILY


def _start(key: str) -> datetime:
    return datetime.strptime(key, "%Y-%m-%dT%H").replace(tzinfo=UTC)


def recent(spent: dict[str, int], now: datetime) -> dict[str, int]:
    """The hours still inside the last 24 hours."""
    return {k: n for k, n in spent.items() if _start(k) + WINDOW > now}


def used(spent: dict[str, int], now: datetime) -> int:
    return sum(recent(spent, now).values())


def charged(spent: dict[str, int], now: datetime) -> dict[str, int]:
    """The counts after one more request now, without hours that have aged out."""
    kept = recent(spent, now)
    key = now.astimezone(UTC).strftime("%Y-%m-%dT%H")
    return {**kept, key: kept.get(key, 0) + 1}


def frees_in(spent: dict[str, int], now: datetime, cap: int) -> float:
    """Seconds until one more request fits under `cap`; 0 if it fits now."""
    kept = recent(spent, now)
    total = sum(kept.values())
    if total < cap:
        return 0.0
    for key in sorted(kept):
        total -= kept[key]
        if total < cap:
            return (_start(key) + WINDOW - now).total_seconds()
    return WINDOW.total_seconds()
