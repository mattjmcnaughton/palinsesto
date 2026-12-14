"""The Picks lane: albums the owner approved from the Producer. Pure.

A Pick is a candidate until the album is logged in a week that closed after
it was picked; logging from before the Pick doesn't count. It has no weekly
minimum, and it wins over any other lane the engine would give the album,
because the owner put it there on purpose. Its reason is the sourced sentence
the owner approved, such as "#12 on Pitchfork's 2020 list."
"""

from dataclasses import dataclass
from datetime import date, timedelta

from palinsesto.domains import rotation
from palinsesto.domains.rotation import Candidate, Desk, Entry

LANE = "pick"


@dataclass(frozen=True)
class Pick:
    album_id: str
    reason: str
    picked_on: date


def live(desk: Desk, picks: list[Pick]) -> list[Pick]:
    """Picks whose album is in the catalog, not kicked out, and not logged in a
    closed week since it was picked (a week ending after the pick day)."""

    def spent(pick: Pick) -> bool:
        return any(
            week.closed
            and week.starts_on + timedelta(days=7) > pick.picked_on
            and any(e.album_id == pick.album_id for e in week.entries)
            for week in desk.weeks
        )

    return [
        p
        for p in picks
        if p.album_id in desk.albums
        and not desk.albums[p.album_id].kicked
        and not spent(p)
    ]


def candidates(desk: Desk, picks: list[Pick]) -> list[Candidate]:
    """The engine's candidates with Picks merged in. `picks` is newest first."""
    current = live(desk, picks)
    picked = {p.album_id for p in current}
    lane = [
        Candidate(p.album_id, LANE, p.reason, len(current) - i)
        for i, p in enumerate(current)
    ]
    return lane + [c for c in rotation.candidates(desk) if c.album_id not in picked]


def entry_for(desk: Desk, picks: list[Pick], album_id: str) -> Entry:
    """The log entry for adding an album; a Pick keeps its lane and reason."""
    pick = next((p for p in live(desk, picks) if p.album_id == album_id), None)
    if pick:
        return Entry(album_id, LANE, pick.reason)
    return rotation.entry_for(desk, album_id)
