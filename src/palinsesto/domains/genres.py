"""Genres from MusicBrainz: map voted genre names to one Palinsesto genre slug.

Pure: names and vote counts in, a slug out. The genre list grows (CONTEXT.md):
a MusicBrainz genre that belongs to one of the broad genres folds into it, so
"roots reggae" and "dub" both become reggae and "spiritual jazz" becomes jazz.
Any other genre becomes its own slug, such as "afrobeat" or "city-pop".

A compound genre name is usually headed by its last word ("jazz rap" is rap,
"dub techno" is techno, "garage rock" is rock), so the head word decides the
family; the names where that rule is wrong are listed in EXACT.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable

SLUG = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
MAX_SLUG = 40

EXACT = {
    "hip hop": "hiphop",
    "trip hop": "electronic",
    "drum and bass": "electronic",
    "rhythm and blues": "rnb",
    "r&b": "rnb",
    "contemporary r&b": "rnb",
    "new age": "ambient",
    "singer-songwriter": "folk",
    "lovers rock": "reggae",
    "soundtrack": "soundtrack",
}
HEAD = {
    **dict.fromkeys(("jazz", "bop", "bebop", "swing"), "jazz"),
    **dict.fromkeys(("soul", "funk", "r&b", "motown"), "rnb"),
    **dict.fromkeys(("rap", "hip-hop", "trap", "boom bap"), "hiphop"),
    **dict.fromkeys(
        ("rock", "punk", "metal", "shoegaze", "grunge", "emo", "post-punk"), "rock"
    ),
    **dict.fromkeys(("folk", "americana"), "folk"),
    **dict.fromkeys(("ambient", "drone"), "ambient"),
    **dict.fromkeys(
        (
            "electronic",
            "electronica",
            "techno",
            "house",
            "idm",
            "electro",
            "trance",
            "dubstep",
            "breakbeat",
            "jungle",
            "downtempo",
            "edm",
            "synthwave",
            "leftfield",
        ),
        "electronic",
    ),
    **dict.fromkeys(("reggae", "dub", "ska", "rocksteady", "dancehall"), "reggae"),
}


def slug(name: str) -> str | None:
    """A genre slug for a name, or None when it makes no valid slug."""
    plain = unicodedata.normalize("NFKD", name.casefold()).encode("ascii", "ignore")
    text = re.sub(r"[^a-z0-9]+", "-", plain.decode().replace("&", " and ")).strip("-")
    return text if SLUG.match(text) and len(text) <= MAX_SLUG else None


def family(name: str) -> str | None:
    """The Palinsesto genre for one MusicBrainz genre name."""
    key = " ".join(name.casefold().split())
    if key in EXACT:
        return EXACT[key]
    head = key.rsplit(" ", 1)[-1] if key else ""
    if head in HEAD:
        return HEAD[head]
    if head.rsplit("-", 1)[-1] in HEAD:
        return HEAD[head.rsplit("-", 1)[-1]]
    return slug(key)


def genre_from(voted: Iterable[tuple[str, int]]) -> str | None:
    """The genre with the most votes once names fold into families.

    Ties go to the family of the most-voted name. None without positive votes.
    """
    totals: Counter[str] = Counter()
    for name, votes in sorted(voted, key=lambda v: -v[1]):
        found = family(name)
        if found and votes > 0:
            totals[found] += votes
    return totals.most_common(1)[0][0] if totals else None
