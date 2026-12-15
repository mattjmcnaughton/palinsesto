"""Stats: what the last twelve weeks of stars say. Pure.

It reads the closed sessions played in the window before the open session
(albums marked Missed aside) and answers four questions: how many First plays
earned four or five stars, which artists and genres are wearing out, how the
lanes compare to the rules, and which five-star albums are due back in the
Five stars lane.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from palinsesto.domains import candidates as r

WINDOW_WEEKS = 12
# Five stars due back: already due, or due within this many weeks.
DUE_HORIZON_WEEKS = 4
# An artist needs this many plays in the window before it can wear out.
ARTIST_PLAYS = 3
# A genre needs this many rated plays in each half of the window.
GENRE_RATED = 3
# How far a genre's share of four and five stars must fall, in percentage points.
GENRE_DROP = 20
# Four stars or more is a high rating: Stats' "First plays rated high" and genre shares.
HIGH = 4


@dataclass
class Tally:
    plays: int = 0
    # How many got 1, 2, 3, 4 and 5 stars.
    stars: list[int] = field(default_factory=lambda: [0] * 5)
    unrated: int = 0

    def add(self, stars: int | None) -> None:
        self.plays += 1
        if stars:
            self.stars[stars - 1] += 1
        else:
            self.unrated += 1

    @property
    def high(self) -> int:
        return sum(self.stars[HIGH - 1 :])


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
    # Stars in the order played, oldest first.
    stars: tuple[int, ...]


@dataclass(frozen=True)
class WornGenre:
    genre: str
    name: str
    # Four or five stars as a share of rated plays, 0 to 100, in each half.
    before: int
    after: int


@dataclass(frozen=True)
class FiveStarsDue:
    album_id: str
    rated_on: str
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
    five_stars_due: list[FiveStarsDue] = field(default_factory=list)


def stats(desk: r.Desk, weeks: int = WINDOW_WEEKS) -> Stats:
    current = desk.current
    start = current.starts_on - timedelta(weeks=weeks)
    middle = current.starts_on - timedelta(weeks=weeks // 2)
    closed = [s for s in r.played(desk) if start <= s.starts_on]

    # (when, album, stars, lane) for every played album, oldest first.
    plays = [
        (s.starts_on, e.album_id, e.stars, e.lane)
        for s in closed
        for e in s.entries
        if not e.missed
    ]

    lanes: dict[str, LaneRow] = {lane: LaneRow(lane=lane) for lane in r.LANES}
    for _, _, stars, lane in plays:
        lanes[lane].add(stars)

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
        five_stars_due=five_stars_due(desk),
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
    """Artists played often whose stars have cooled: the latest below an
    earlier one, such as 5 then 4, or 4 then 2."""
    by_artist: dict[str, list[int | None]] = defaultdict(list)
    for _, album_id, stars, _ in plays:
        album = desk.albums.get(album_id)
        for artist in album.artist_ids if album else ():
            by_artist[artist].append(stars)
    found = []
    for artist, all_stars in by_artist.items():
        rated = [v for v in all_stars if v]
        if len(all_stars) < ARTIST_PLAYS or len(rated) < 2:
            continue
        if rated[-1] < max(rated[:-1]):
            found.append(
                WornArtist(
                    artist, desk.artists.get(artist, ""), len(all_stars), tuple(rated)
                )
            )
    return sorted(found, key=lambda a: (-a.plays, a.name.casefold()))


def worn_genres(desk: r.Desk, plays, middle) -> list[WornGenre]:
    """Genres whose share of four and five stars fell between the window's
    two halves."""
    halves: dict[str, list[Tally]] = defaultdict(lambda: [Tally(), Tally()])
    for when, album_id, stars, _ in plays:
        album = desk.albums.get(album_id)
        if not album or album.genre == "unsorted" or not stars:
            continue
        halves[album.genre][when >= middle].add(stars)

    def share(t: Tally) -> int:
        return round(t.high * 100 / t.plays)

    found = [
        WornGenre(genre, r.genre_name(genre), share(before), share(after))
        for genre, (before, after) in halves.items()
        if before.plays >= GENRE_RATED
        and after.plays >= GENRE_RATED
        and share(before) - share(after) >= GENRE_DROP
    ]
    return sorted(found, key=lambda g: g.after - g.before)


def five_stars_due(desk: r.Desk) -> list[FiveStarsDue]:
    """Five-star albums whose cooldown has ended or ends soon."""
    h, current = r.history(desk), desk.current
    cooldown = desk.rules.favourite_cooldown_weeks
    blocked = desk.marked("blocked")
    found = []
    for album_id, play in h.album_last.items():
        album = desk.albums.get(album_id)
        if play.stars != r.FIVE_STARS or not album:
            continue
        if blocked & set(album.artist_ids):
            continue
        if any(e.album_id == album_id for e in current.entries):
            continue
        off = r.weeks_between(play.session, current)
        if cooldown - off <= DUE_HORIZON_WEEKS:
            found.append(
                FiveStarsDue(
                    album_id, play.session.starts_on.isoformat(), off, cooldown - off
                )
            )
    return sorted(found, key=lambda g: (g.due_in, -g.off))
