"""Auto-fill on the server: a daily mix from the Library, for scheduled mixes.

A port of the browser's `features/daily/autoFill.ts`, so a scheduled mix
follows the same six sliders the owner uses by hand. Pure: it reads the desk
data (`repositories/desk.load`'s shape) and takes its randomness from the
caller. A Neutral verdict says nothing about an artist, so it neither pulls
nor un-pulls one.
"""

import random as _random
from datetime import date, timedelta

MAX_ALBUMS = 100


def week_dates(day: date) -> list[str]:
    """The Monday-to-Sunday dates around `day`, as ISO strings."""
    monday = day - timedelta(days=day.weekday())
    return [(monday + timedelta(days=i)).isoformat() for i in range(7)]


def _preference(pool: list[dict], setting: int, measure):
    """Percentile within the pool, so one box set can't skew every score."""
    if setting == 50:
        return lambda album: 0.0
    values = sorted({measure(a) for a in pool})
    span = max(1, len(values) - 1)
    scores = {v: ((setting - 50) / 50) * i / span for i, v in enumerate(values)}
    return lambda album: scores.get(measure(album), 0.0)


def _excluded_artists(data: dict) -> tuple[set[str], set[str]]:
    """(familiar, pulled): artists ever mixed or rated, and those whose latest
    verdict is Pulled."""
    familiar: set[str] = set()
    albums = data["albums"]
    for mix in data["daily"].values():
        for album_id in mix["album_ids"]:
            familiar.update(albums.get(album_id, {}).get("artist_ids", ()))
    verdicts: list[tuple[str, str, str | None]] = []
    for week in data["weeks"]:
        end = (date.fromisoformat(week["starts_on"]) + timedelta(days=6)).isoformat()
        verdicts += [(end, e["album_id"], e["verdict"]) for e in week["entries"]]
    for day, mix in data["daily"].items():
        verdicts += [
            (day, album_id, mark.get("verdict"))
            for album_id, mark in (mix.get("marks") or {}).items()
        ]
    verdicts.sort(key=lambda v: v[0])
    pulled: set[str] = set()
    for _, album_id, verdict in verdicts:
        for artist in albums.get(album_id, {}).get("artist_ids", ()):
            familiar.add(artist)
            if verdict == "pulled":
                pulled.add(artist)
            elif verdict and verdict != "neutral":
                pulled.discard(artist)
    return familiar, pulled


def auto_fill(
    data: dict, day: date, settings: dict, rng: _random.Random | None = None
) -> list[str]:
    """Album IDs for `day`'s mix: its current albums, then Up next
    (`data["up_next"]`, in order), then fresh ones until the mix reaches
    `settings["hours"]`. Never repeats an album from that week's other mixes,
    an artist within the mix, a pulled artist, or a kicked album."""
    rng = rng or _random.Random()
    albums = data["albums"]
    dates = week_dates(day)
    queue = [
        albums[i]
        for i in data["daily"].get(day.isoformat(), {}).get("album_ids", [])
        if i in albums
    ]
    used = {i for d in dates for i in data["daily"].get(d, {}).get("album_ids", [])}
    familiar, excluded = _excluded_artists(data)
    for a in queue:
        excluded.update(a["artist_ids"])
    pool = [
        a
        for a in albums.values()
        if any(link["service"] == "spotify" for link in a["links"])
        and a["id"] not in used
        and not a["kicked"]
        and not any(x in excluded for x in a["artist_ids"])
    ]
    discovery, era = settings["discovery"], settings["era"]
    variety = settings["variety"]
    date_score = _preference(pool, era, lambda a: a["released"])
    album_score = _preference(pool, settings["album_length"], lambda a: a["seconds"])
    track_score = _preference(
        pool, settings["track_length"], lambda a: a["seconds"] / max(1, a["tracks"])
    )
    sliders = (
        discovery,
        era,
        variety,
        settings["album_length"],
        settings["track_length"],
    )
    chance = 1 - max(abs(v - 50) / 50 for v in sliders)
    ranked = []
    for a in pool:
        noise = rng.random()
        fresh = (
            0 if any(x in familiar for x in a["artist_ids"]) else (discovery - 50) / 50
        )
        score = date_score(a) + album_score(a) + track_score(a) + fresh + chance * noise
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
    for album_id in data.get("up_next", ()):
        a = albums.get(album_id)
        if length >= settings["hours"] * 3600 or len(chosen) >= MAX_ALBUMS:
            break
        if (
            a
            and album_id in in_pool
            and album_id not in chosen
            and not any(x in excluded for x in a["artist_ids"])
        ):
            count(a)
            chosen.append(album_id)
            excluded.update(a["artist_ids"])
            length += a["seconds"]
    while len(chosen) < MAX_ALBUMS and length < settings["hours"] * 3600:
        best, high, best_noise = None, float("-inf"), -1.0
        for a, noise, base in ranked:
            if any(x in excluded for x in a["artist_ids"]):
                continue
            repeats = genres.get(a["genre"], 0)
            affinity = 0.5 if a["genre"] == "unsorted" else 1 / (1 + repeats)
            score = base + ((variety - 50) / 50) * affinity
            if score > high or (score == high and noise > best_noise):
                best, high, best_noise = a, score, noise
        if best is None:
            break
        count(best)
        chosen.append(best["id"])
        excluded.update(best["artist_ids"])
        length += best["seconds"]
    return chosen
