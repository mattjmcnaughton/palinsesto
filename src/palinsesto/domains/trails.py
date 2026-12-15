"""Trails from Favourites: where to look next from the albums the owner loves. Pure.

A trail starts at an album whose latest verdict is Favourite and follows one
fact about it to another album: the same label in the same years, a player
on it leading their own album, an artist ListenBrainz listeners play in the
same sessions, or another Library album from the same year and genre. Each
found album becomes a drafted Pick whose reason names the trail and the day
the owner marked the album Favourite, so it is built from the owner's own facts.

services/trails.py reads the sources; this module only decides and words.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from palinsesto.domains import candidates as r

KIND = "trails"  # the job kind
TRAILS = ("label", "player", "similar", "year")
# A drafted Pick's reason is at most this long (PickInput.reason).
REASON_MAX = 300


@dataclass(frozen=True)
class Favourite:
    album_id: str
    on: str  # the session it was marked Favourite in, such as "Mon 19 Oct"
    starts_on: date


def favourites(desk: r.Desk) -> list[Favourite]:
    """Albums whose latest verdict is Favourite, most recently marked first.

    Closed sessions count (candidates.played). An album played again since
    without a verdict stays Favourite; a later Keep, Neutral or
    Not for me replaces it.
    """
    latest: dict[str, tuple[r.SpinSession, str]] = {}
    for session in r.played(desk):
        for entry in session.entries:
            if entry.verdict:
                latest[entry.album_id] = (session, entry.verdict)
    found = [
        Favourite(album_id, r.day_label(session.starts_on), session.starts_on)
        for album_id, (session, verdict) in latest.items()
        if verdict == "favourite"
        and album_id in desk.albums
        and not desk.albums[album_id].kicked
    ]
    found.sort(key=lambda f: f.starts_on, reverse=True)
    return found


def placed(desk: r.Desk) -> set[str]:
    """Every album in any session, open or closed."""
    return {e.album_id for s in desk.sessions for e in s.entries}


def not_for_me_artists(desk: r.Desk) -> set[str]:
    """Artist IDs whose latest verdict is Not for me."""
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


def same_year(desk: r.Desk, start: Favourite, taken: set[str]) -> str | None:
    """A Library album from the Favourite album's year and genre, on no lineup
    yet, by another artist the owner hasn't marked Not for me."""
    album = desk.albums[start.album_id]
    if album.genre == "unsorted":
        return None
    taken_ids, not_for_me = placed(desk), not_for_me_artists(desk)
    own = set(album.artist_ids)
    fits = [
        a
        for a in desk.albums.values()
        if a.id != album.id
        and a.released.year == album.released.year
        and a.genre == album.genre
        and a.id not in taken_ids
        and a.id not in taken
        and not a.kicked
        and not (set(a.artist_ids) & (not_for_me | own))
    ]
    fits.sort(key=lambda a: (a.title.casefold(), a.id))
    return fits[0].id if fits else None


def fit(text: str) -> str:
    """Shorten a reason to REASON_MAX characters at a word."""
    text = " ".join(text.split())
    if len(text) <= REASON_MAX:
        return text
    return text[: REASON_MAX - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _marked(title: str, start: Favourite) -> str:
    return f"{title}, which you marked Favourite on {start.on}"


def label_reason(
    label: str, year: int | None, title: str, favourite_year: int, start: Favourite
) -> str:
    if year == favourite_year:
        return fit(
            f"{label}, {year}: the same label and year as {_marked(title, start)}."
        )
    when = f", {year}" if year else ""
    return fit(
        f"{label}{when}: the same label as {title} ({favourite_year}), "
        f"which you marked Favourite on {start.on}."
    )


def feature_title(label: str, year: int) -> str:
    """A label Feature's name, such as "Blue Note, 1965"."""
    return f"{label[:50]}, {year}"


def feature_reason(
    label: str, title: str, start: Favourite, found: list[tuple[str, int | None]]
) -> str:
    """Why a label Feature: the Favourite album and the albums from its label."""
    others = " and ".join(f"{t} ({y})" if y else t for t, y in found)
    return fit(
        f"A {label} block: {_marked(title, start)}, with {others} from the same "
        "label in the same years."
    )


def _role(role: str) -> str:
    # "drums (drum set)" reads as "drums".
    return re.sub(r"\s*\(.*\)$", "", role).strip()


def player_reason(name: str, role: str, title: str, start: Favourite) -> str:
    did = {
        "producer": f"produced {title}",
        "arranger": f"arranged {title}",
        "conductor": f"conducted {title}",
        "vocals": f"sang on {title}",
        "plays": f"played on {title}",
    }.get(role, f"played {_role(role)} on {title}")
    return fit(f"Led by {name}, who {did}, which you marked Favourite on {start.on}.")


def similar_reason(
    name: str, favourite_artist: str, title: str, start: Favourite
) -> str:
    return fit(
        f"{name} is played in the same listening sessions as {favourite_artist} "
        f"(ListenBrainz). You marked {favourite_artist}'s {title} Favourite on "
        f"{start.on}."
    )


def year_reason(year: int, genre: str, title: str, start: Favourite) -> str:
    return fit(
        f"{r.genre_name(genre)} from {year}, like {_marked(title, start)}. "
        "In your Library, never played."
    )
