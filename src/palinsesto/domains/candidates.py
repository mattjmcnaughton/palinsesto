"""The candidate engine and the rules. Pure: no HTTP, database or clock.

The engine sorts the Library into four lanes from the Library itself and the
sessions the owner has played. Every candidate carries a
reason built only from those facts, never "recommended for you".
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

# Genres are lowercase slugs and the list grows as albums are tagged. These
# have display names; any other slug is shown title-cased.
GENRE_NAMES = {
    "jazz": "Jazz",
    "electronic": "Electronic",
    "rnb": "R&B and soul",
    "rock": "Rock",
    "folk": "Folk",
    "ambient": "Ambient",
    "hiphop": "Hip-hop",
    "unsorted": "Unsorted",
}
# Candidate lanes, then `pick` (an album the owner approved from the Maestro,
# see domains/picks.py) and `manual` for an album added by search or by hand.
# `favourite` is the Five stars lane and `kept_artist` Favourite artists; the
# stored names stay (CONTEXT.md, "Stored names that differ").
CANDIDATE_LANES = ("new_release", "first_play", "favourite", "kept_artist")
LANES = (*CANDIDATE_LANES, "pick", "manual")
# Five stars brings an album back after the cooldown; fewer feed no lane.
FIVE_STARS = 5
# What an album the owner asked back says when no lane offers it.
AGAIN = {"soon": "Play again soon.", "must": "Must include.", "week": "Keep all week."}
# The owner's marks on an artist: favourite feeds Favourite artists; blocked
# keeps every album by the artist out of every lane.
MARKS = ("favourite", "blocked")
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


@dataclass(frozen=True)
class Album:
    id: str
    title: str
    artist_ids: tuple[str, ...]
    released: date
    seconds: int
    genre: str
    # Kicked out: no lane, Pick or trail offers it until it's back.
    kicked: bool = False
    # The owner's ask from History: "soon" (Play again soon), "must" (Must
    # include) or "week" (Keep all week). Each brings a five-star album back
    # before the cooldown.
    again: str | None = None


@dataclass(frozen=True)
class Entry:
    album_id: str
    lane: str
    reason: str
    stars: int | None = None
    # The owner didn't get to it: in a closed session it doesn't count as played.
    missed: bool = False


@dataclass(frozen=True)
class SpinSession:
    """A spin session: the albums one day plays, open until it closes."""

    id: str
    starts_on: date
    entries: tuple[Entry, ...]
    closed: bool
    # Empty, or "Week 50" for a session copied from a week.
    name: str = ""


@dataclass(frozen=True)
class Rules:
    min_hours: int = 4
    max_hours: int = 8
    min_new_releases: int = 2
    min_first_plays: int = 1
    min_favourites: int = 1
    max_genre_share: float = 0.4
    no_repeat_artist: bool = True
    favourite_cooldown_weeks: int = 6
    new_release_window_days: int = 21


@dataclass(frozen=True)
class ArtistMark:
    mark: str  # one of MARKS
    on: date


@dataclass(frozen=True)
class Desk:
    artists: dict[str, str]
    albums: dict[str, Album]
    # Oldest first; the last session is the open one.
    sessions: tuple[SpinSession, ...]
    rules: Rules
    # Artist ID to the owner's mark; unmarked artists are left out.
    marks: dict[str, ArtistMark] = field(default_factory=dict)

    def marked(self, mark: str) -> set[str]:
        return {a for a, m in self.marks.items() if m.mark == mark}

    @property
    def current(self) -> SpinSession:
        return self.sessions[-1]


@dataclass(frozen=True)
class Candidate:
    album_id: str
    lane: str
    reason: str
    rank: float


@dataclass(frozen=True)
class Check:
    id: str
    label: str
    ok: bool
    value: str


def genre_name(genre: str) -> str:
    return GENRE_NAMES.get(genre) or genre.replace("-", " ").capitalize()


def week_number(starts_on: date) -> int:
    return starts_on.isocalendar().week


def short_date(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def day_label(day: date) -> str:
    """A session's date as reasons say it, such as "Mon 19 Oct"."""
    return f"{WEEKDAYS[day.weekday()]} {short_date(day)}"


def fmt_hm(seconds: int) -> str:
    minutes = round(seconds / 60)
    hours = minutes // 60
    return f"{hours} h {minutes % 60:02d} min" if hours else f"{minutes} min"


@dataclass(frozen=True)
class Play:
    session: SpinSession
    stars: int | None


@dataclass
class History:
    album_last: dict[str, Play] = field(default_factory=dict)
    # Latest session any album by the artist was played in.
    artist_session: dict[str, SpinSession] = field(default_factory=dict)


def played(desk: Desk) -> list[SpinSession]:
    """Closed sessions in the order they played, oldest first."""
    return sorted((s for s in desk.sessions if s.closed), key=lambda s: s.starts_on)


def history(desk: Desk) -> History:
    h = History()
    for session in played(desk):
        for entry in session.entries:
            if entry.missed:
                continue
            h.album_last[entry.album_id] = Play(session, entry.stars)
            album = desk.albums.get(entry.album_id)
            for artist in album.artist_ids if album else ():
                h.artist_session[artist] = session
    return h


def weeks_between(earlier: SpinSession, later: SpinSession) -> int:
    return (later.starts_on - earlier.starts_on).days // 7


def library_albums(desk: Desk) -> dict[str, int]:
    """How many Library albums credit each artist."""
    count: Counter[str] = Counter()
    for album in desk.albums.values():
        count.update(set(album.artist_ids))
    return count


def classify(
    desk: Desk, h: History, album: Album, in_library: dict[str, int]
) -> Candidate | None:
    rules, session = desk.rules, desk.current
    if album.kicked:
        return None

    def name(artist_id: str) -> str:
        return desk.artists.get(artist_id, "this artist")

    def candidate(lane: str, reason: str, rank: float) -> Candidate:
        return Candidate(album.id, lane, reason, rank)

    last = h.album_last.get(album.id)
    days = (session.starts_on - album.released).days

    # Blocked comes first: no lane offers the artist, new releases included.
    def marked(mark: str) -> str | None:
        return next(
            (
                a
                for a in album.artist_ids
                if (m := desk.marks.get(a)) and m.mark == mark
            ),
            None,
        )

    if marked("blocked"):
        return None

    # New releases: out within the window, by an artist with other Library albums.
    known = max(album.artist_ids, key=lambda a: in_library.get(a, 0), default=None)
    others = in_library.get(known, 0) - 1 if known else 0
    if not last and -6 <= days <= rules.new_release_window_days and others > 0:
        albums = "album" if others == 1 else "albums"
        return candidate(
            "new_release",
            f"{others} more {albums} by {name(known or '')} in your Library. "
            f"Out {short_date(album.released)}.",
            -days,
        )

    favourite = marked("favourite")
    if not last and favourite:
        on = desk.marks[favourite].on
        return candidate(
            "kept_artist",
            f"{name(favourite)}, a favourite artist since {day_label(on)}.",
            on.toordinal(),
        )

    # First plays: saved or playlisted, by an artist never played.
    if not last and not any(a in h.artist_session for a in album.artist_ids):
        return candidate(
            "first_play",
            f"Never played. {genre_name(album.genre)}, {album.released.year}.",
            0,
        )

    # Five stars: only albums the owner gave five stars, past the cooldown
    # unless the owner asked for the album again.
    if last and last.stars == FIVE_STARS:
        off = weeks_between(last.session, session)
        if off < rules.favourite_cooldown_weeks:
            if not album.again:
                return None
            return candidate(
                "favourite",
                f"Five stars on {day_label(last.session.starts_on)}. "
                f"{AGAIN[album.again]}",
                off,
            )
        weeks = "1 week" if off == 1 else f"{off} weeks"
        return candidate(
            "favourite",
            f"Five stars on {day_label(last.session.starts_on)}. "
            f"Last played {weeks} ago.",
            off,
        )
    return None


def candidates(desk: Desk) -> list[Candidate]:
    """Every album that belongs in a lane this session, best first within the list."""
    h, in_library = history(desk), library_albums(desk)
    found = [c for a in desk.albums.values() if (c := classify(desk, h, a, in_library))]
    titles = {a.id: a.title for a in desk.albums.values()}
    return sorted(found, key=lambda c: (-c.rank, titles[c.album_id].casefold()))


def entry_for(desk: Desk, album_id: str) -> Entry:
    """The lineup entry for adding an album, with its lane and reason."""
    h = history(desk)
    album = desk.albums[album_id]
    found = classify(desk, h, album, library_albums(desk))
    if found:
        return Entry(album_id, found.lane, found.reason)
    return Entry(
        album_id, "manual", AGAIN.get(album.again or "", "Added from your library.")
    )


def session_seconds(desk: Desk, session: SpinSession) -> int:
    return sum(
        desk.albums[e.album_id].seconds
        for e in session.entries
        if e.album_id in desk.albums
    )


def checks(desk: Desk, session: SpinSession) -> list[Check]:
    """The rules, checked against a session's lineup."""
    p = desk.rules
    total = session_seconds(desk, session)
    lanes = Counter(e.lane for e in session.entries)
    genres: Counter[str] = Counter()
    artists: Counter[str] = Counter()
    for entry in session.entries:
        album = desk.albums.get(entry.album_id)
        if not album:
            continue
        # Unsorted is not a genre, so it never trips the genre rule.
        if album.genre != "unsorted":
            genres[album.genre] += album.seconds
        artists.update(album.artist_ids)
    top = genres.most_common(1)
    share = top[0][1] / total if top and total else 0
    repeat = next((a for a, n in artists.items() if n > 1), None)

    def plural(n: int, one: str, many: str) -> str:
        return one if n == 1 else many

    result = [
        Check(
            "len",
            f"{p.min_hours} to {p.max_hours} hours",
            p.min_hours * 3600 <= total <= p.max_hours * 3600,
            fmt_hm(total),
        ),
        Check(
            "new_release",
            f"At least {p.min_new_releases} "
            + plural(p.min_new_releases, "new release", "new releases"),
            lanes["new_release"] >= p.min_new_releases,
            str(lanes["new_release"]),
        ),
        Check(
            "first_play",
            f"At least {p.min_first_plays} first "
            + plural(p.min_first_plays, "play", "plays"),
            lanes["first_play"] >= p.min_first_plays,
            str(lanes["first_play"]),
        ),
        Check(
            "favourite",
            f"At least {p.min_favourites} five-star "
            + plural(p.min_favourites, "album", "albums"),
            lanes["favourite"] >= p.min_favourites,
            str(lanes["favourite"]),
        ),
        Check(
            "genre",
            f"No genre over {round(p.max_genre_share * 100)}%",
            share <= p.max_genre_share,
            f"{genre_name(top[0][0])} {round(share * 100)}%" if top else "None",
        ),
    ]
    if p.no_repeat_artist:
        result.append(
            Check(
                "artist",
                "No artist twice",
                repeat is None,
                desk.artists.get(repeat, "Repeat") if repeat else "",
            )
        )
    return result
