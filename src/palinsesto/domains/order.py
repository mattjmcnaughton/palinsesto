"""Order checks and the drafted order of a lineup. Pure: no HTTP, database or clock.

The checks in candidates.py judge what is in a session. These judge the order
its lineup plays in:

- no more than two albums of one genre in a row.

Pinned albums keep their place through Generate, Sequence and Refine:
`spots` records where each one is and `place` puts them back there.

Unsorted is not a genre: it never counts toward a run, and it breaks one,
because nobody knows yet whether it matches its neighbours. A Feature's
albums (domains/features.py) are one unit in a drafted order.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from palinsesto.domains.candidates import Album, Check, genre_name
from palinsesto.domains.features import keep_blocks

MAX_RUN = 2
UNSORTED = "unsorted"


@dataclass(frozen=True)
class Step:
    """One album in a drafted order, with how it follows the album before it."""

    album_id: str
    # None for the opener.
    segue: str | None
    # The Maestro's estimate, 1 (still) to 5 (driving); None without it.
    energy: int | None = None


def spots(ids: Sequence[str], pinned) -> dict[str, int]:
    """Where each pinned album is in `ids`: its index, or -1 when it plays
    last, so a pinned last album stays last as the lineup grows or shrinks."""
    last = len(ids) - 1
    return {
        a: (-1 if i == last and last else i) for i, a in enumerate(ids) if a in pinned
    }


def place(ids: Sequence[str], spot: Mapping[str, int]) -> list[str]:
    """`ids` with each album in `spot` at its index (-1 is last), as near as
    the length allows; the others keep their order around them."""
    n = len(ids)
    out: list[str | None] = [None] * n
    fixed = sorted(
        ((a, spot[a] if spot[a] >= 0 else n + spot[a]) for a in ids if a in spot),
        key=lambda x: x[1],
    )
    for album, at in fixed:
        at = min(max(at, 0), n - 1)
        free = min(
            (i for i in range(n) if out[i] is None), key=lambda i: (abs(i - at), i)
        )
        out[free] = album
    rest = iter([a for a in ids if a not in spot])
    return [a if a is not None else next(rest) for a in out]


def worst_run(order: Sequence[Album]) -> tuple[str, int, int] | None:
    """The longest run of one genre: (genre, start index, length), or None."""
    best: tuple[str, int, int] | None = None
    start = 0
    for i in range(1, len(order) + 1):
        if i < len(order) and order[i].genre == order[start].genre != UNSORTED:
            continue
        length = i - start
        if order[start].genre != UNSORTED and (best is None or length > best[2]):
            best = (order[start].genre, start, length)
        start = i
    return best


def checks(order: Sequence[Album]) -> list[Check]:
    """The order checks for a lineup's order. None for an empty order."""
    if not order:
        return []
    run = worst_run(order)
    unsorted = sum(a.genre == UNSORTED for a in order)
    if run and run[2] > MAX_RUN:
        genre, start, length = run
        run_value = f"{genre_name(genre)}, {start + 1} to {start + length}"
    else:
        run_value = f"{unsorted} Unsorted" if unsorted else ""

    return [
        Check(
            "run",
            f"No more than {MAX_RUN} of a genre in a row",
            not run or run[2] <= MAX_RUN,
            run_value,
        ),
    ]


def _shares_artist(a: Album, b: Album) -> bool:
    return bool(set(a.artist_ids) & set(b.artist_ids))


def _run_after(out: Sequence[Album], album: Album) -> int:
    """How long the genre run would be with `album` next."""
    if album.genre == UNSORTED:
        return 0
    n = 1
    for previous in reversed(out):
        if previous.genre != album.genre:
            break
        n += 1
    return n


def units(
    order: Sequence[Album], feature: Mapping[str, str | None]
) -> list[list[Album]]:
    """The order as units that move together: each Feature's albums, gathered
    where its first one is and in their order, or a single album."""
    gathered = keep_blocks(list(order), {a: feature.get(a.id) for a in order})
    out: list[list[Album]] = []
    for album in gathered:
        title = feature.get(album.id)
        if out and title and feature.get(out[-1][-1].id) == title:
            out[-1].append(album)
        else:
            out.append([album])
    return out


def rules_order(
    order: Sequence[Album],
    spot: Mapping[str, int] | None = None,
    feature: Mapping[str, str | None] | None = None,
) -> list[Album]:
    """The owner's order, changed only where the rules ask for it.

    Pinned albums (`spot`, see `spots`) stay in their places. A Feature's
    albums move as one unit and keep their order. Each next unit is the
    earliest remaining one that changes genre and artist; failing that, the
    earliest that keeps the run within MAX_RUN; failing that, the earliest.
    """
    spot = spot or {}
    pool = units([a for a in order if a.id not in spot], feature or {})
    out: list[Album] = []
    while pool:
        prev = out[-1] if out else None

        def fits(unit: list[Album], strict: bool, prev=prev) -> bool:
            if prev is None:
                return True
            if _shares_artist(prev, unit[0]):
                return False
            return _run_after(out, unit[0]) <= (1 if strict else MAX_RUN)

        chosen = next(
            (u for u in pool if fits(u, True)),
            next((u for u in pool if fits(u, False)), pool[0]),
        )
        out.extend(chosen)
        pool.remove(chosen)
    by_id = {a.id: a for a in order}
    ids = [a.id for a in out] + [a.id for a in order if a.id in spot]
    return [by_id[i] for i in place(ids, spot)]


def segue(previous: Album, album: Album) -> str:
    """A plain sentence from the Library's own facts about one segue."""
    if UNSORTED in (previous.genre, album.genre):
        line = "Genre unknown until it is tagged."
    elif previous.genre == album.genre:
        line = f"Stays in {genre_name(album.genre)}."
    else:
        line = f"{genre_name(previous.genre)} into {genre_name(album.genre)}."
    gap = album.released.year - previous.released.year
    if abs(gap) >= 15:
        line += f" {'Forward' if gap > 0 else 'Back'} {abs(gap)} years."
    elif previous.released.year // 10 == album.released.year // 10:
        line += f" Both from the {album.released.year // 10 * 10}s."
    return line


def rules_draft(
    order: Sequence[Album],
    spot: Mapping[str, int] | None = None,
    feature: Mapping[str, str | None] | None = None,
) -> list[Step]:
    """The order drafted without the Maestro, with a factual line for each segue."""
    drafted = rules_order(order, spot, feature)
    return [
        Step(a.id, segue(drafted[i - 1], a) if i else None)
        for i, a in enumerate(drafted)
    ]
