"""Playlist names: the owner's templates for what Send calls a playlist.

Pure. A template is free text with date tokens, such as "YYYY-MM-DD-weekly".
A token counts only where its whole word is made of tokens, so "YYYYMMDD" and
"D MMM" are dates while "Mix", "DJ" and "Weekly" stay as written. A session's
playlist is named for its day.
"""

import re
from datetime import date

from palinsesto.domains.candidates import MONTHS

DEFAULT = "Palinsesto, dddd DD MMM YYYY"
# Templates from before spin sessions, when weeks and days had their own. Library
# sync still skips playlists named by them.
LEGACY = {
    "weekly": "Palinsesto, week W (from D MMM)",
    "daily": DEFAULT,
}
TEMPLATE_LIMIT = 100
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
FULL_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
# Token: (value for a day, pattern its values match). Longest first, so a
# word is cut into the longest tokens that fit.
TOKENS = {
    "YYYY": (lambda d: f"{d.year:04d}", r"\d{4}"),
    "MMMM": (lambda d: FULL_MONTHS[d.month - 1], r"[A-Za-z]+"),
    "dddd": (lambda d: WEEKDAYS[d.weekday()], r"[A-Za-z]+"),
    "MMM": (lambda d: MONTHS[d.month - 1], r"[A-Za-z]{3}"),
    "ddd": (lambda d: WEEKDAYS[d.weekday()][:3], r"[A-Za-z]{3}"),
    "YY": (lambda d: f"{d.year % 100:02d}", r"\d{2}"),
    "MM": (lambda d: f"{d.month:02d}", r"\d{2}"),
    "DD": (lambda d: f"{d.day:02d}", r"\d{2}"),
    "WW": (lambda d: f"{d.isocalendar().week:02d}", r"\d{2}"),
    "M": (lambda d: str(d.month), r"\d{1,2}"),
    "D": (lambda d: str(d.day), r"\d{1,2}"),
    "W": (lambda d: str(d.isocalendar().week), r"\d{1,2}"),
}
WORDS = re.compile(r"[A-Za-z]+")


def tokens_of(word: str) -> list[str] | None:
    """The tokens a word is made of, or None when it is text."""
    found = []
    while word:
        token = next((t for t in TOKENS if word.startswith(t)), None)
        if token is None:
            return None
        found.append(token)
        word = word[len(token) :]
    return found


def parts(template: str) -> list[tuple[str, bool]]:
    """The template as (text, is_token) pieces, in order."""
    pieces: list[tuple[str, bool]] = []
    at = 0
    for match in WORDS.finditer(template):
        tokens = tokens_of(match.group())
        if tokens is None:
            continue
        pieces.append((template[at : match.start()], False))
        pieces += [(t, True) for t in tokens]
        at = match.end()
    pieces.append((template[at:], False))
    return [p for p in pieces if p[0]]


def session_template(stored: dict) -> str:
    """The owner's template for session playlists; one saved for daily mixes
    carries over."""
    return stored.get("session") or stored.get("daily") or DEFAULT


def every_template(stored: dict) -> list[str]:
    """Every template a Palinsesto playlist may have been named with."""
    return list(dict.fromkeys([*stored.values(), *LEGACY.values(), DEFAULT]))


def has_token(template: str) -> bool:
    return any(is_token for _, is_token in parts(template))


def playlist_name(template: str, day: date) -> str:
    return "".join(TOKENS[t][0](day) if tok else t for t, tok in parts(template))


def session_name(session: dict, stored: dict) -> str:
    """What Palinsesto calls a session: the playlist name it was sent under,
    else the one Send would give it now. Sends from before names were recorded
    take the current template."""
    sent = (session["sent"] or {}).get("name")
    return sent or playlist_name(
        session_template(stored), date.fromisoformat(session["starts_on"])
    )


def name_pattern(template: str) -> re.Pattern:
    """Matches every name the template gives, for any date."""
    return re.compile(
        "".join(TOKENS[t][1] if tok else re.escape(t) for t, tok in parts(template))
    )
