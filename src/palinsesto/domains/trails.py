"""Trails from Heavy rotation: where to look next from the albums the owner loves. Pure.

A trail starts at an album whose latest verdict is Heavy rotation and follows
one fact about it to another album: the same label in the same years, a player
on it leading their own record, an artist ListenBrainz listeners play in the
same sessions, or another Library album from the same year and genre. Each
found album becomes a drafted Pick whose reason names the trail and the day
the owner marked the album Heavy, so it is built from the owner's own facts.

services/trails.py reads the sources; this module only decides and words.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from palinsesto.domains import rotation as r

KIND = "trails"  # the job kind
TRAILS = ("label", "player", "similar", "year")
# A drafted Pick's reason is at most this long (PickInput.reason).
REASON_MAX = 300


@dataclass(frozen=True)
class Heavy:
    album_id: str
    on: str  # the session it was marked Heavy in, such as "Mon 19 Oct"
    starts_on: date


def heavy(desk: r.Desk) -> list[Heavy]:
    """Albums whose latest verdict is Heavy rotation, most recently marked first.

    Closed sessions count (rotation.aired). An album aired again since
    without a verdict stays Heavy; a later Keep, Neutral or
    Pulled replaces it.
    """
    latest: dict[str, tuple[r.SpinSession, str]] = {}
    for session in r.aired(desk):
        for entry in session.entries:
            if entry.verdict:
                latest[entry.album_id] = (session, entry.verdict)
    found = [
        Heavy(album_id, r.day_label(session.starts_on), session.starts_on)
        for album_id, (session, verdict) in latest.items()
        if verdict == "favourite"
        and album_id in desk.albums
        and not desk.albums[album_id].kicked
    ]
    found.sort(key=lambda h: h.starts_on, reverse=True)
    return found


def logged(desk: r.Desk) -> set[str]:
    """Every album in any session, open or closed."""
    return {e.album_id for s in desk.sessions for e in s.entries}


def pulled_artists(desk: r.Desk) -> set[str]:
    """Artist IDs whose latest verdict is Pulled."""
    history = r.history(desk)
    return {
        a for a, mark in history.artist_verdict.items() if mark.verdict == "not_for_me"
    }


class Dated(Protocol):
    @property
    def year(self) -> int | None: ...

    @property
    def title(self) -> str: ...


def nearest[T: Dated](found: Iterable[T], year: int) -> list[T]:
    """Albums nearest in year first, then by title; undated ones last."""
    return sorted(
        found,
        key=lambda g: (
            g.year is None,
            abs((g.year or year) - year),
            g.title.casefold(),
        ),
    )


def same_year(desk: r.Desk, start: Heavy, taken: set[str]) -> str | None:
    """A Library album from the Heavy album's year and genre, never logged,
    by another artist the owner hasn't pulled."""
    album = desk.albums[start.album_id]
    if album.genre == "unsorted":
        return None
    on_log, pulled = logged(desk), pulled_artists(desk)
    own = set(album.artist_ids)
    fits = [
        a
        for a in desk.albums.values()
        if a.id != album.id
        and a.released.year == album.released.year
        and a.genre == album.genre
        and a.id not in on_log
        and a.id not in taken
        and not a.kicked
        and not (set(a.artist_ids) & (pulled | own))
    ]
    fits.sort(key=lambda a: (a.title.casefold(), a.id))
    return fits[0].id if fits else None


def fit(text: str) -> str:
    """Shorten a reason to REASON_MAX characters at a word."""
    text = " ".join(text.split())
    if len(text) <= REASON_MAX:
        return text
    return text[: REASON_MAX - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _marked(title: str, start: Heavy) -> str:
    return f"{title}, which you marked Favourite on {start.on}"


def label_reason(
    label: str, year: int | None, title: str, heavy_year: int, start: Heavy
) -> str:
    if year == heavy_year:
        return fit(
            f"{label}, {year}: the same label and year as {_marked(title, start)}."
        )
    when = f", {year}" if year else ""
    return fit(
        f"{label}{when}: the same label as {title} ({heavy_year}), "
        f"which you marked Favourite on {start.on}."
    )


def feature_title(label: str, year: int) -> str:
    """A label Feature's name, such as "Blue Note, 1965"."""
    return f"{label[:50]}, {year}"


def feature_reason(
    label: str, title: str, start: Heavy, found: list[tuple[str, int | None]]
) -> str:
    """Why a label Feature: the Heavy album and the albums from its label."""
    others = " and ".join(f"{t} ({y})" if y else t for t, y in found)
    return fit(
        f"A {label} block: {_marked(title, start)}, with {others} from the same "
        "label in the same years."
    )


def _role(role: str) -> str:
    # "drums (drum set)" reads as "drums".
    return re.sub(r"\s*\(.*\)$", "", role).strip()


def player_reason(name: str, role: str, title: str, start: Heavy) -> str:
    did = {
        "producer": f"produced {title}",
        "arranger": f"arranged {title}",
        "conductor": f"conducted {title}",
        "vocals": f"sang on {title}",
        "plays": f"played on {title}",
    }.get(role, f"played {_role(role)} on {title}")
    return fit(f"Led by {name}, who {did}, which you marked Favourite on {start.on}.")


def similar_reason(name: str, heavy_artist: str, title: str, start: Heavy) -> str:
    return fit(
        f"{name} is played in the same listening sessions as {heavy_artist} "
        f"(ListenBrainz). You marked {heavy_artist}'s {title} Favourite on "
        f"{start.on}."
    )


def year_reason(year: int, genre: str, title: str, start: Heavy) -> str:
    return fit(
        f"{r.genre_name(genre)} from {year}, like {_marked(title, start)}. "
        "In your Library, never logged."
    )
