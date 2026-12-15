"""Stats: what the last twelve weeks of verdicts say. Pure.

It reads the closed sessions played in the window before the open session
and answers four questions: how many First plays earned Favourite or Keep,
which artists and genres are wearing out, how the lanes compare to the
rules, and which Favourite albums are due back in the Favourites lane.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from palinsesto.domains import candidates as r

WINDOW_WEEKS = 12
# Favourites due back: already due, or due within this many weeks.
FAVOURITE_HORIZON_WEEKS = 4
# An artist needs this many plays in the window before it can wear out.
ARTIST_PLAYS = 3
# A genre needs this many rated plays in each half of the window.
GENRE_RATED = 3
# How far a genre's Favourite or Keep share must fall, in percentage points.
GENRE_DROP = 20
RANK = {"favourite": 3, "keep": 2, "neutral": 1, "not_for_me": 0}


@dataclass
class Tally:
    plays: int = 0
    favourite: int = 0
    keep: int = 0
    neutral: int = 0
    not_for_me: int = 0
    unrated: int = 0

    def add(self, verdict: str | None) -> None:
        self.plays += 1
        if verdict in r.VERDICTS:
            setattr(self, verdict, getattr(self, verdict) + 1)
        else:
            self.unrated += 1


@dataclass
class LaneRow(Tally):
    lane: str = ""


@dataclass(frozen=True)
class RuleRow:
    id: str
    label: str
    met: int
    sessions: int
    # Albums a session from this lane, for the lane rules; None for the others.
    average: float | None = None


@dataclass(frozen=True)
class WornArtist:
    id: str
    name: str
    plays: int
    # Verdicts in the order played, oldest first.
    verdicts: tuple[str, ...]


@dataclass(frozen=True)
class WornGenre:
    genre: str
    name: str
    # Favourite or Keep as a share of rated plays, 0 to 100, in each half.
    before: int
    after: int


@dataclass(frozen=True)
class FavouriteDue:
    album_id: str
    favourite_on: str
    off: int
    # Weeks until the cooldown ends; 0 or less means it is due now.
    due_in: int


@dataclass
class Stats:
    window_weeks: int
    starts_on: str
    closed_sessions: int
    played: int
    rated: int
    lanes: list[LaneRow] = field(default_factory=list)
    rules: list[RuleRow] = field(default_factory=list)
    worn_artists: list[WornArtist] = field(default_factory=list)
    worn_genres: list[WornGenre] = field(default_factory=list)
    favourites_due: list[FavouriteDue] = field(default_factory=list)


def stats(desk: r.Desk, weeks: int = WINDOW_WEEKS) -> Stats:
    current = desk.current
    start = current.starts_on - timedelta(weeks=weeks)
    middle = current.starts_on - timedelta(weeks=weeks // 2)
    closed = [s for s in r.played(desk) if start <= s.starts_on]

    # (when, album, verdict, lane) for every played album, oldest first.
    plays = [
        (s.starts_on, e.album_id, e.verdict, e.lane) for s in closed for e in s.entries
    ]

    lanes: dict[str, LaneRow] = {lane: LaneRow(lane=lane) for lane in r.LANES}
    for _, _, verdict, lane in plays:
        lanes[lane].add(verdict)

    return Stats(
        window_weeks=weeks,
        starts_on=start.isoformat(),
        closed_sessions=len(closed),
        played=len(plays),
        rated=sum(1 for p in plays if p[2]),
        lanes=[row for row in lanes.values() if row.plays],
        rules=rule_rows(desk, closed),
        worn_artists=worn_artists(desk, plays),
        worn_genres=worn_genres(desk, plays, middle),
        favourites_due=favourites_due(desk),
    )


def rule_rows(desk: r.Desk, closed: list[r.SpinSession]) -> list[RuleRow]:
    """How often each rule held, with the lane averages beside them."""
    if not closed:
        return []
    met: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for session in closed:
        for check in r.checks(desk, session):
            labels[check.id] = check.label
            met[check.id] += check.ok
    lane_counts = Counter(e.lane for w in closed for e in w.entries)
    return [
        RuleRow(
            rule,
            label,
            met[rule],
            len(closed),
            round(lane_counts[rule] / len(closed), 1)
            if rule in ("new_release", "first_play", "favourite")
            else None,
        )
        for rule, label in labels.items()
    ]


def worn_artists(desk: r.Desk, plays) -> list[WornArtist]:
    """Artists played often whose verdicts have cooled: a later verdict below an
    earlier one, such as Favourite then Keep, or Keep then Neutral."""
    by_artist: dict[str, list[str | None]] = defaultdict(list)
    for _, album_id, verdict, _ in plays:
        album = desk.albums.get(album_id)
        for artist in album.artist_ids if album else ():
            by_artist[artist].append(verdict)
    found = []
    for artist, verdicts in by_artist.items():
        rated = [v for v in verdicts if v]
        if len(verdicts) < ARTIST_PLAYS or len(rated) < 2:
            continue
        if RANK[rated[-1]] < max(RANK[v] for v in rated[:-1]):
            found.append(
                WornArtist(
                    artist, desk.artists.get(artist, ""), len(verdicts), tuple(rated)
                )
            )
    return sorted(found, key=lambda a: (-a.plays, a.name.casefold()))


def worn_genres(desk: r.Desk, plays, middle) -> list[WornGenre]:
    """Genres whose Favourite or Keep share fell between the window's two halves."""
    halves: dict[str, list[Tally]] = defaultdict(lambda: [Tally(), Tally()])
    for when, album_id, verdict, _ in plays:
        album = desk.albums.get(album_id)
        if not album or album.genre == "unsorted" or not verdict:
            continue
        halves[album.genre][when >= middle].add(verdict)

    def share(t: Tally) -> int:
        return round((t.favourite + t.keep) * 100 / t.plays)

    found = [
        WornGenre(genre, r.genre_name(genre), share(before), share(after))
        for genre, (before, after) in halves.items()
        if before.plays >= GENRE_RATED
        and after.plays >= GENRE_RATED
        and share(before) - share(after) >= GENRE_DROP
    ]
    return sorted(found, key=lambda g: g.after - g.before)


def favourites_due(desk: r.Desk) -> list[FavouriteDue]:
    """Favourite albums whose cooldown has ended or ends soon."""
    h, current = r.history(desk), desk.current
    cooldown = desk.rules.favourite_cooldown_weeks
    found = []
    for album_id, mark in h.album_last.items():
        if mark.verdict != "favourite" or album_id not in desk.albums:
            continue
        if any(e.album_id == album_id for e in current.entries):
            continue
        off = r.weeks_between(mark.session, current)
        if cooldown - off <= FAVOURITE_HORIZON_WEEKS:
            found.append(
                FavouriteDue(
                    album_id, mark.session.starts_on.isoformat(), off, cooldown - off
                )
            )
    return sorted(found, key=lambda g: (g.due_in, -g.off))
