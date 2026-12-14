"""The show sheet: what a sent playlist says about its week or day.

Pure: the albums in air order in, the playlist description out. Spotify allows
300 characters on one line, so the least important sentences drop first.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from palinsesto.domains.rotation import fmt_hm, genre_name, short_date, week_number

DESCRIPTION_LIMIT = 300
SIGNATURE = "Programmed in Palinsesto."
# Lanes a listener would recognise; Search (`manual`) says nothing about the album.
LANE_NAMES = {
    "current": ("Current", "Currents"),
    "first": ("First play", "First plays"),
    "gold": ("Gold", "Gold"),
    "recurrent": ("Recurrent", "Recurrents"),
    "pick": ("Pick", "Picks"),
}


@dataclass(frozen=True)
class Slot:
    """One album on the playlist, in air order."""

    title: str
    artist: str
    genre: str
    seconds: int
    lane: str | None = None


def week_story(starts_on: date, slots: list[Slot], brief: str = "") -> str:
    ends_on = starts_on + timedelta(days=6)
    first = short_date(starts_on)
    if starts_on.month == ends_on.month:
        first = str(starts_on.day)
    heading = f"Week {week_number(starts_on)}, {first}–{short_date(ends_on)}."
    return _fit(heading, sentence(brief), slots, lanes=True)


def day_story(day: date, slots: list[Slot]) -> str:
    return _fit(f"{day:%A} {short_date(day)}.", "", slots, lanes=False)


def sentence(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?…" else text + "."


def _fit(heading: str, brief: str, slots: list[Slot], *, lanes: bool) -> str:
    """Heading, brief and size always; lanes, genres and running order while
    they fit, dropped in that order."""
    count = len(slots)
    plural = "album" if count == 1 else "albums"
    size = f"{count} whole {plural}, {fmt_hm(sum(s.seconds for s in slots))}"
    summary = f"{size}." if count else "No albums yet."
    running = summary
    if count == 1:
        running = f"{size}: {_credit(slots[0])}."
    elif count > 1:
        running = f"{size}, from {_credit(slots[0])} to {_credit(slots[-1])}."
    airtime = Counter[str]()
    for s in slots:
        if s.genre != "unsorted":
            airtime[s.genre] += s.seconds
    top = [genre_name(g) for g, _ in airtime.most_common(3)]
    genres = f"Genres: {', '.join(top)}." if top else ""
    in_lanes = Counter(s.lane for s in slots) if lanes else Counter()
    mix = ", ".join(
        f"{n} {names[n > 1]}" for k, names in LANE_NAMES.items() if (n := in_lanes[k])
    )
    tiers = [
        [running, genres, sentence(mix)],
        [running, genres],
        [running],
        [summary],
    ]
    for tier in tiers:
        text = " ".join(p for p in [heading, brief, *tier, SIGNATURE] if p)
        if len(text) <= DESCRIPTION_LIMIT:
            return text
    return text[: DESCRIPTION_LIMIT - 1].rstrip() + "…"


def _credit(slot: Slot) -> str:
    return f"{slot.title} by {slot.artist}" if slot.artist else slot.title
