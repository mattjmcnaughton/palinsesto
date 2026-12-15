"""Pure: Palinsesto's own allowance of Spotify Web API requests.

Spotify blocks an app for about a day once it has made too many requests
(about 700 to 800 in a day tripped it). Palinsesto keeps well under that with
two caps that never share: AUTOMATED requests for background jobs and
scheduled sends, and MANUAL requests for what the owner does by hand, such as
Send. Each counts requests in any 24 hours, kept as counts per hour under its
pool ({"automated": {"2026-12-15T03": 12}, "manual": {...}}), so automated
work can never spend what the owner's own presses need.
"""

from datetime import UTC, datetime, timedelta

AUTOMATED = 300
MANUAL = 100
WINDOW = timedelta(hours=24)
POOLS = ("automated", "manual")


def limit(automated: bool) -> int:
    return AUTOMATED if automated else MANUAL


def _pool(automated: bool) -> str:
    return POOLS[0] if automated else POOLS[1]


def _start(key: str) -> datetime:
    return datetime.strptime(key, "%Y-%m-%dT%H").replace(tzinfo=UTC)


def recent(spent: dict, automated: bool, now: datetime) -> dict[str, int]:
    """One pool's hours still inside the last 24 hours."""
    hours = (spent or {}).get(_pool(automated)) or {}
    return {k: n for k, n in hours.items() if _start(k) + WINDOW > now}


def used(spent: dict, automated: bool, now: datetime) -> int:
    return sum(recent(spent, automated, now).values())


def charged(spent: dict, automated: bool, now: datetime) -> dict:
    """Both pools after one more request now in this one; hours that have
    aged out are dropped, and so is anything stored in another shape."""
    after = {p: recent(spent, p == POOLS[0], now) for p in POOLS}
    hours = after[_pool(automated)]
    key = now.astimezone(UTC).strftime("%Y-%m-%dT%H")
    hours[key] = hours.get(key, 0) + 1
    return after


def frees_in(spent: dict, automated: bool, now: datetime) -> float:
    """Seconds until one more request fits under this pool's cap; 0 if now."""
    cap = limit(automated)
    kept = recent(spent, automated, now)
    total = sum(kept.values())
    if total < cap:
        return 0.0
    for key in sorted(kept):
        total -= kept[key]
        if total < cap:
            return (_start(key) + WINDOW - now).total_seconds()
    return WINDOW.total_seconds()
