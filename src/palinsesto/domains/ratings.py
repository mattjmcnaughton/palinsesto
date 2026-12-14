"""The ratings book: what the last twelve weeks of verdicts say. Pure.

It reads the closed weeks and daily mixes that aired in the window before the
open week and answers four questions: how many First plays earned Heavy or
Keep, which artists and genres are wearing out, how the lane mix compares to
the rotation policy, and which Heavy rotation albums are due back as Gold.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from palinsesto.domains import rotation as r

WINDOW_WEEKS = 12
# Gold due back: already due, or due within this many weeks.
GOLD_HORIZON_WEEKS = 4
# An artist needs this many plays in the window before it can wear out.
ARTIST_PLAYS = 3
# A genre needs this many rated plays in each half of the window.
GENRE_RATED = 3
# How far a genre's Heavy or Keep share must fall, in percentage points.
GENRE_DROP = 20
RANK = {"heavy": 3, "keep": 2, "neutral": 1, "pulled": 0}


@dataclass
class Tally:
    plays: int = 0
    heavy: int = 0
    keep: int = 0
    neutral: int = 0
    pulled: int = 0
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
class PolicyRow:
    id: str
    label: str
    met: int
    weeks: int
    # Albums a week from this lane, for the lane rules; None for the others.
    average: float | None = None


@dataclass(frozen=True)
class WornArtist:
    id: str
    name: str
    plays: int
    # Verdicts in air order, oldest first.
    verdicts: tuple[str, ...]


@dataclass(frozen=True)
class WornGenre:
    genre: str
    name: str
    # Heavy or Keep as a share of rated plays, 0 to 100, in each half.
    before: int
    after: int


@dataclass(frozen=True)
class GoldDue:
    album_id: str
    heavy_week: int
    off: int
    # Weeks until the cooldown ends; 0 or less means it is due now.
    due_in: int


@dataclass
class Book:
    window_weeks: int
    starts_on: str
    closed_weeks: int
    aired: int
    rated: int
    lanes: list[LaneRow] = field(default_factory=list)
    daily: Tally = field(default_factory=Tally)
    policy: list[PolicyRow] = field(default_factory=list)
    worn_artists: list[WornArtist] = field(default_factory=list)
    worn_genres: list[WornGenre] = field(default_factory=list)
    gold_due: list[GoldDue] = field(default_factory=list)


def book(desk: r.Desk, weeks: int = WINDOW_WEEKS) -> Book:
    current = desk.current
    start = current.starts_on - timedelta(weeks=weeks)
    middle = current.starts_on - timedelta(weeks=weeks // 2)
    closed = [w for w in desk.weeks if w.closed and start <= w.starts_on]
    days = [d for d in desk.days if start <= d.day < current.starts_on]

    # (when, album, verdict, lane) for every aired album, oldest first. A day
    # has no lane; a week airs through its Sunday.
    plays = sorted(
        [
            (w.starts_on + timedelta(days=6), e.album_id, e.verdict, e.lane)
            for w in closed
            for e in w.entries
        ]
        + [(d.day, e.album_id, e.verdict, None) for d in days for e in d.entries],
        key=lambda p: p[0],
    )

    lanes: dict[str, LaneRow] = {lane: LaneRow(lane=lane) for lane in r.LANES}
    daily = Tally()
    for _, _, verdict, lane in plays:
        if lane:
            lanes[lane].add(verdict)
        else:
            daily.add(verdict)

    return Book(
        window_weeks=weeks,
        starts_on=start.isoformat(),
        closed_weeks=len(closed),
        aired=len(plays),
        rated=sum(1 for p in plays if p[2]),
        lanes=[row for row in lanes.values() if row.plays],
        daily=daily,
        policy=policy_rows(desk, closed),
        worn_artists=worn_artists(desk, plays),
        worn_genres=worn_genres(desk, plays, middle),
        gold_due=gold_due(desk),
    )


def policy_rows(desk: r.Desk, closed: list[r.Week]) -> list[PolicyRow]:
    """How often each weekly rule held, with the lane averages beside them."""
    if not closed:
        return []
    met: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for week in closed:
        for check in r.checks(desk, week):
            labels[check.id] = check.label
            met[check.id] += check.ok
    lane_counts = Counter(e.lane for w in closed for e in w.entries)
    return [
        PolicyRow(
            rule,
            label,
            met[rule],
            len(closed),
            round(lane_counts[rule] / len(closed), 1)
            if rule in ("current", "first", "gold")
            else None,
        )
        for rule, label in labels.items()
    ]


def worn_artists(desk: r.Desk, plays) -> list[WornArtist]:
    """Artists aired often whose verdicts have cooled: a later verdict below an
    earlier one, such as Heavy then Keep, or Keep then Neutral."""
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
    """Genres whose Heavy or Keep share fell between the two halves of the window."""
    halves: dict[str, list[Tally]] = defaultdict(lambda: [Tally(), Tally()])
    for when, album_id, verdict, _ in plays:
        album = desk.albums.get(album_id)
        if not album or album.genre == "unsorted" or not verdict:
            continue
        halves[album.genre][when >= middle].add(verdict)

    def share(t: Tally) -> int:
        return round((t.heavy + t.keep) * 100 / t.plays)

    found = [
        WornGenre(genre, r.genre_name(genre), share(before), share(after))
        for genre, (before, after) in halves.items()
        if before.plays >= GENRE_RATED
        and after.plays >= GENRE_RATED
        and share(before) - share(after) >= GENRE_DROP
    ]
    return sorted(found, key=lambda g: g.after - g.before)


def gold_due(desk: r.Desk) -> list[GoldDue]:
    """Heavy rotation albums whose cooldown has ended or ends soon."""
    h, current = r.history(desk), desk.current
    cooldown = desk.policy.gold_cooldown_weeks
    found = []
    for album_id, mark in h.album_last.items():
        if mark.verdict != "heavy" or album_id not in desk.albums:
            continue
        if any(e.album_id == album_id for e in current.entries):
            continue
        off = r.weeks_between(mark.week, current)
        if cooldown - off <= GOLD_HORIZON_WEEKS:
            found.append(GoldDue(album_id, mark.week.number, off, cooldown - off))
    return sorted(found, key=lambda g: (g.due_in, -g.off))
