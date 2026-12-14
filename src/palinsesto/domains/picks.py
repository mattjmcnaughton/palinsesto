"""The Picks lane: albums the owner approved from the Producer. Pure.

A Pick is a candidate until the album airs in a session on or after the day
it was picked; airing from before the Pick doesn't count. It has no
minimum, and it wins over any other lane the engine would give the album,
because the owner put it there on purpose. Its reason is the sourced sentence
the owner approved, such as "#12 on Pitchfork's 2020 list."
"""

from dataclasses import dataclass
from datetime import date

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
    closed session on or after the day it was picked."""

    def spent(pick: Pick) -> bool:
        return any(
            s.closed
            and s.starts_on >= pick.picked_on
            and any(e.album_id == pick.album_id for e in s.entries)
            for s in desk.sessions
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
