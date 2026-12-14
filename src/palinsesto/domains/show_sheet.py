"""The show sheet: what a sent playlist says about its week or day.

Pure: the albums in air order in; the playlist description and cover out.
Spotify allows 300 characters on one line, so the least important sentences
drop first. The cover is the program clock as a JPEG.
"""

import colorsys
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from importlib.resources import files
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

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
    heading = f"Week {week_number(starts_on)}, {_dates(starts_on)}."
    return _fit(heading, sentence(brief), slots, lanes=True)


def day_story(day: date, slots: list[Slot]) -> str:
    return _fit(f"{day:%A} {short_date(day)}.", "", slots, lanes=False)


def week_cover(starts_on: date, slots: list[Slot], min_hours, max_hours) -> bytes:
    """One turn is the policy's maximum and the minimum is hatched, as on the desk."""
    length = fmt_hm(sum(s.seconds for s in slots))
    return cover(
        slots,
        round(max_hours * 3600),
        round(min_hours * 3600),
        f"Week {week_number(starts_on)}",
        f"{_dates(starts_on)} · {length}",
    )


def day_cover(day: date, slots: list[Slot], hours) -> bytes:
    """One turn is the mix's target length, or the whole mix when it runs longer."""
    seconds = sum(s.seconds for s in slots)
    turn = max(round(hours * 3600), seconds)
    subtitle = f"{short_date(day)} · {fmt_hm(seconds)}"
    return cover(slots, turn, None, f"{day:%A}", subtitle)


def _dates(starts_on: date) -> str:
    ends_on = starts_on + timedelta(days=6)
    first = short_date(starts_on)
    if starts_on.month == ends_on.month:
        first = str(starts_on.day)
    return f"{first}–{short_date(ends_on)}"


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


# The cover: the program clock as Clock.tsx draws it, in the dark theme's
# colours (src/index.css), so the arcs read on Spotify's dark pages.
COVER_SIZE = 640
GROUND, WELL, LINE, TEXT, DIM, RED = (
    "#111218",
    "#22232c",
    "#2e2f3a",
    "#ecebe4",
    "#9c9da8",
    "#ff7b5f",
)
GENRE_COLOURS = {
    "jazz": "#f2c14e",
    "rnb": "#f08a6b",
    "electronic": "#7fc4e8",
    "ambient": "#9ad6b4",
    "rock": "#e89ab5",
    "folk": "#d9c79a",
    "hiphop": "#b9a3f0",
    "reggae": "#c9de6a",
    "unsorted": "#6f7580",
}
FONT = files("palinsesto") / "assets" / "DMSans-Bold.ttf"
# Clock.tsx draws in a 320-unit box; draw 4 times larger than the cover, then
# scale down for smooth edges.
SCALE = 4
UNIT = COVER_SIZE * SCALE / 320


def genre_colour(genre: str) -> str:
    """The palette colour, or the same stable hue genreColor gives a new genre."""
    if genre in GENRE_COLOURS:
        return GENRE_COLOURS[genre]
    hue = 0
    for ch in genre:
        hue = (hue * 31 + ord(ch)) % 360
    r, g, b = colorsys.hls_to_rgb(hue / 360, 0.70, 0.45)
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def cover(
    slots: list[Slot], turn: int, minimum: int | None, title: str, subtitle: str
) -> bytes:
    """A square JPEG of the clock: one full turn is `turn` seconds, each album an
    arc in its genre's colour, `minimum` a hatched inner track, and what runs
    past the turn a red outer arc."""
    side = COVER_SIZE * SCALE
    image = Image.new("RGB", (side, side), GROUND)
    draw = ImageDraw.Draw(image)

    def ring(radius, start, end, colour, width):
        # Pillow measures clockwise from 3 o'clock; the clock starts at 12.
        r, c = radius * UNIT, side / 2
        box = (c - r, c - r, c + r, c + r)
        draw.arc(box, start - 90, end - 90, fill=colour, width=round(width * UNIT))

    def deg(seconds):
        return seconds / turn * 360

    ring(132, 0, 360, WELL, 24)
    if minimum:
        # The hatch as short dashes along the inner track.
        for d in range(0, int(deg(minimum)), 4):
            ring(110, d + 0.5, min(d + 2.5, deg(minimum) - 0.5), LINE, 10)
    hours = max(1, round(turn / 3600))
    for h in range(hours):
        ring(149, h / hours * 360 - 0.6, h / hours * 360 + 0.6, DIM, 5)
    start = 0
    for slot in slots:
        a0, a1 = deg(start), deg(start + slot.seconds)
        pad = min(0.7, (a1 - a0) / 4)
        if a0 < 360:
            ring(132, a0 + pad, min(a1, 360) - pad, genre_colour(slot.genre), 22)
        if a1 > 360:
            ring(157, max(a0, 360) - 360 + 0.5, min(a1 - 360, 359.5) - 0.5, RED, 6)
        start += slot.seconds

    def label(text, size, y, colour, width=190):
        # Shrink a long title, such as Wednesday, to fit inside the ring.
        font = ImageFont.truetype(str(FONT), round(size * UNIT))
        while font.getlength(text) > width * UNIT and font.size > 8 * UNIT:
            font = font.font_variant(size=font.size - UNIT)
        draw.text(
            (side / 2, side / 2 + y * UNIT), text, font=font, fill=colour, anchor="mm"
        )

    label("PALINSESTO", 10, -46, DIM)
    label(title, 40, -6, TEXT, 180)
    label(subtitle, 14, 34, DIM)
    out = BytesIO()
    image.resize((COVER_SIZE, COVER_SIZE), Image.Resampling.LANCZOS).save(
        out, "JPEG", quality=88
    )
    return out.getvalue()
