"""Generate: fill the open session from the Library with the Tune settings.

The Generate button and the New session schedule both run it. Pure: it reads the desk
data (`repositories/desk.load`'s shape) and takes its randomness from the
caller. Every album in a session in the FRESH_DAYS before the open one stays
out, Missed or not.
An album the owner marked Must include, or Keep all week for any session in
its WEEK_DAYS, goes in ahead of Up next, past the FRESH_DAYS and the target
length, and needs no Spotify link yet: Send links it first. Play again soon
only ranks an album higher.
"""

import random as _random
from datetime import date, timedelta

from palinsesto.domains.order import place, spots

MAX_ALBUMS = 100


# Albums played in sessions this many days before don't come back yet.
FRESH_DAYS = 6
# Added to a Play again soon album's score: likely to be chosen, never forced.
SOON = 0.5
# Keep all week holds for the sessions on this many days from the day it is set.
WEEK_DAYS = 7


def must(album: dict, day: str) -> bool:
    """Marked Must include, or Keep all week through `day`, a session's day."""
    if album.get("again") == "week":
        return day <= (album.get("again_until") or "")
    return album.get("again") == "must"


def _day(data: dict) -> str:
    return data["spin_sessions"][-1]["starts_on"]


def _playable(album: dict, day: str) -> bool:
    """Linked to Spotify, or marked to come in, which Send links first."""
    return must(album, day) or any(
        link["service"] == "spotify" for link in album["links"]
    )


def _preference(pool: list[dict], setting: int, measure):
    """Percentile within the pool, so one box set can't skew every score."""
    if setting == 50:
        return lambda album: 0.0
    values = sorted({measure(a) for a in pool})
    span = max(1, len(values) - 1)
    scores = {v: ((setting - 50) / 50) * i / span for i, v in enumerate(values)}
    return lambda album: scores.get(measure(album), 0.0)


def heard(session: dict) -> bool:
    """Open, or closed after it was sent (`played`). A session closed unsent
    holds nothing back: the owner never heard it."""
    return not session["closed"] or session["played"]


def _excluded_artists(data: dict) -> tuple[set[str], set[str]]:
    """(familiar, blocked): artists in any session heard or open (Missed
    albums aside), and those the owner blocked."""
    albums = data["albums"]
    familiar = {
        artist
        for s in data["spin_sessions"]
        if heard(s)
        for e in s["entries"]
        if not e["missed"]
        for artist in albums.get(e["album_id"], {}).get("artist_ids", ())
    }
    blocked = {k for k, a in data["artists"].items() if a["mark"] == "blocked"}
    return familiar, blocked


def _used(data: dict) -> set[str]:
    """Albums in a session in the FRESH_DAYS before the open one. Missed ones
    too: suggested that recently, they wait out the window like played ones.
    A session closed unsent was never heard, so its albums don't wait."""
    current = data["spin_sessions"][-1]
    since = date.fromisoformat(current["starts_on"]) - timedelta(days=FRESH_DAYS)
    return {
        e["album_id"]
        for s in data["spin_sessions"]
        if since.isoformat() <= s["starts_on"] and heard(s)
        for e in s["entries"]
    }


def addable(data: dict, also=frozenset()) -> set[str]:
    """Albums Generate may add to the open session: linked to Spotify, not in
    a session in the FRESH_DAYS before it unless marked Must include or Keep
    all week, not kicked, and not by a blocked artist. Albums in `also`, just
    found on MusicBrainz, and marked ones need no Spotify link yet."""
    used = _used(data)
    _, blocked = _excluded_artists(data)
    day = _day(data)
    return {
        a["id"]
        for a in data["albums"].values()
        if (a["id"] in also or _playable(a, day))
        and (a["id"] not in used or must(a, day))
        and not a["kicked"]
        and not any(x in blocked for x in a["artist_ids"])
    }


def follow(
    data: dict,
    settings: dict,
    wanted: list[str],
    base: list[str],
    keep_last: bool,
    also=frozenset(),
) -> list[str]:
    """The lineup in the order the guidance asked for.

    `wanted` is the albums placed for the guidance, in order; `base` is
    `fill`'s lineup; `also` holds albums just found on MusicBrainz. Every
    album already in the session stays: one the plan didn't place comes
    after the wanted ones. An album Generate may not add, a repeat or a
    second album by one artist is dropped. Then `base` tops it up to
    `settings["hours"]`, before the last album when `keep_last` pins it as
    the closer, and adds any Must include album in it the plan left out."""
    albums = data["albums"]
    day = _day(data)
    current = [
        e["album_id"]
        for e in data["spin_sessions"][-1]["entries"]
        if e["album_id"] in albums
    ]
    allowed = addable(data, also)
    artists = {x for i in current for x in albums[i]["artist_ids"]}
    chosen: list[str] = []
    for album_id in wanted:
        a = albums.get(album_id)
        if not a or album_id in chosen or len(chosen) >= MAX_ALBUMS:
            continue
        if album_id not in current:
            if album_id not in allowed or artists & set(a["artist_ids"]):
                continue
            artists.update(a["artist_ids"])
        chosen.append(album_id)
    last = chosen.pop() if keep_last and chosen else None
    chosen += [i for i in current if i not in chosen and i != last]
    room = MAX_ALBUMS - (1 if last else 0)
    length = sum(albums[i]["seconds"] for i in [*chosen, *([last] if last else [])])
    for album_id in base:
        if len(chosen) >= room:
            break
        a = albums.get(album_id)
        if not a or album_id in chosen or album_id == last or album_id not in allowed:
            continue
        if not must(a, day) and (
            length >= settings["hours"] * 3600 or artists & set(a["artist_ids"])
        ):
            continue
        chosen.append(album_id)
        artists.update(a["artist_ids"])
        length += a["seconds"]
    return chosen + ([last] if last else [])


def keep_places(data: dict, ids: list[str]) -> list[str]:
    """`ids` with each album pinned in the open session back in its place."""
    current = data["spin_sessions"][-1]
    before = [e["album_id"] for e in current["entries"]]
    return place(ids, spots(before, set(current["pinned"])))


def again(data: dict) -> dict:
    """Generate pressed on a lineup already at its target length. Topping it
    up would change nothing, so the session keeps only its pinned albums, and
    the others are set aside in `data["avoid"]` for `fill` to pass over while
    the Library has others. A shorter lineup is filled around as it is."""
    current = data["spin_sessions"][-1]
    albums = data["albums"]
    length = sum(
        albums[e["album_id"]]["seconds"]
        for e in current["entries"]
        if e["album_id"] in albums
    )
    if not current["entries"] or length < data["tune"]["hours"] * 3600:
        return data
    pins = set(current["pinned"])
    kept = [e for e in current["entries"] if e["album_id"] in pins]
    return {
        **data,
        "spin_sessions": [*data["spin_sessions"][:-1], {**current, "entries": kept}],
        "avoid": [
            e["album_id"] for e in current["entries"] if e["album_id"] not in pins
        ],
    }


def fill(data: dict, settings: dict, rng: _random.Random | None = None) -> list[str]:
    """Album IDs for the open session: its current albums, then Up next
    (`data["up_next"]`, in order), then fresh ones until it reaches
    `settings["hours"]`. Never repeats an album from a session in the
    FRESH_DAYS before it, an artist within the session, a blocked artist,
    or a kicked album. A Must include or Keep all week album comes even past
    the FRESH_DAYS, the length or another album by its artist, and without a
    Spotify link; Play again soon ranks an album higher. Albums in
    `data["avoid"]` come only when no other album can fill the length."""
    rng = rng or _random.Random()
    albums = data["albums"]
    current = data["spin_sessions"][-1]
    day = current["starts_on"]
    queue = [
        albums[e["album_id"]] for e in current["entries"] if e["album_id"] in albums
    ]
    used = _used(data)
    familiar, blocked = _excluded_artists(data)
    excluded = set(blocked)
    for a in queue:
        excluded.update(a["artist_ids"])
    pool = [
        a
        for a in albums.values()
        if _playable(a, day)
        and not a["kicked"]
        and not any(x in blocked for x in a["artist_ids"])
        and (
            must(a, day)
            or (a["id"] not in used and not any(x in excluded for x in a["artist_ids"]))
        )
    ]
    discovery, era = settings["discovery"], settings["era"]
    variety = settings["variety"]
    date_score = _preference(pool, era, lambda a: a["released"])
    album_score = _preference(pool, settings["album_length"], lambda a: a["seconds"])
    track_score = _preference(
        pool, settings["track_length"], lambda a: a["seconds"] / max(1, a["tracks"])
    )
    leanings = (
        discovery,
        era,
        variety,
        settings["album_length"],
        settings["track_length"],
    )
    chance = 1 - max(abs(v - 50) / 50 for v in leanings)
    ranked = []
    for a in pool:
        noise = rng.random()
        fresh = (
            0 if any(x in familiar for x in a["artist_ids"]) else (discovery - 50) / 50
        )
        score = date_score(a) + album_score(a) + track_score(a) + fresh + chance * noise
        if a.get("again") == "soon":
            score += SOON
        ranked.append((a, noise, score))

    genres: dict[str, int] = {}

    def count(a: dict) -> None:
        if a["genre"] != "unsorted":
            genres[a["genre"]] = genres.get(a["genre"], 0) + 1

    for a in queue:
        count(a)
    length = sum(a["seconds"] for a in queue)
    chosen = [a["id"] for a in queue]
    in_pool = {a["id"] for a in pool}
    # A marked album missing from Up next, such as one Generate set aside from
    # a full lineup, still comes in.
    marked = sorted(
        (a for a in pool if must(a, day)), key=lambda a: a.get("again_on") or ""
    )
    for album_id in dict.fromkeys(
        [*data.get("up_next", ()), *(a["id"] for a in marked)]
    ):
        a = albums.get(album_id)
        if len(chosen) >= MAX_ALBUMS:
            break
        if not a or album_id not in in_pool or album_id in chosen:
            continue
        if must(a, day) or (
            length < settings["hours"] * 3600
            and not any(x in excluded for x in a["artist_ids"])
        ):
            count(a)
            chosen.append(album_id)
            excluded.update(a["artist_ids"])
            length += a["seconds"]
    avoid = set(data.get("avoid", ()))
    while len(chosen) < MAX_ALBUMS and length < settings["hours"] * 3600:
        best, high, best_noise = None, float("-inf"), -1.0
        for a, noise, base in ranked:
            if any(x in excluded for x in a["artist_ids"]) or a["id"] in avoid:
                continue
            repeats = genres.get(a["genre"], 0)
            affinity = 0.5 if a["genre"] == "unsorted" else 1 / (1 + repeats)
            score = base + ((variety - 50) / 50) * affinity
            if score > high or (score == high and noise > best_noise):
                best, high, best_noise = a, score, noise
        if best is None:
            if not avoid:
                break
            # Too few others: the set-aside albums fill the rest.
            avoid = set()
            continue
        count(best)
        chosen.append(best["id"])
        excluded.update(best["artist_ids"])
        length += best["seconds"]
    return chosen
