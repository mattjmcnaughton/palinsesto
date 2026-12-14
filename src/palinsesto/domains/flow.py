"""Flow checks and the rules draft of an air order. Pure: no HTTP, database or clock.

The weekly checks in rotation.py judge what is in a week. These judge the order
it airs in, for the weekly log and each daily mix alike:

- no more than two albums of one genre in a row;
- the opener the owner pinned airs first, and the closer last.

Unsorted is not a genre: it never counts toward a run, and it breaks one,
because nobody knows yet whether it matches its neighbours. A Feature's
albums (domains/features.py) are one unit in a drafted order.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from palinsesto.domains.features import keep_blocks
from palinsesto.domains.rotation import Album, Check, genre_name

MAX_RUN = 2
UNSORTED = "unsorted"


@dataclass(frozen=True)
class Step:
    """One album in a drafted order, with how it follows the album before it."""

    album_id: str
    # None for the opener.
    segue: str | None
    # The Producer's estimate, 1 (still) to 5 (driving); None from the rules.
    energy: int | None = None


def pinned(order: Sequence[Album], album_id: str | None) -> str | None:
    """A pin only counts while its album is in the order."""
    return album_id if any(a.id == album_id for a in order) else None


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


def checks(
    order: Sequence[Album], opener: str | None, closer: str | None
) -> list[Check]:
    """The flow lamps for an air order. None for an empty order."""
    if not order:
        return []
    run = worst_run(order)
    unsorted = sum(a.genre == UNSORTED for a in order)
    if run and run[2] > MAX_RUN:
        genre, start, length = run
        run_value = f"{genre_name(genre)}, {start + 1} to {start + length}"
    else:
        run_value = f"{unsorted} Unsorted" if unsorted else ""

    def slot(check_id: str, label: str, album_id: str | None, index: int) -> Check:
        found = next((i for i, a in enumerate(order) if a.id == album_id), None)
        if found is None:
            return Check(check_id, label, False, "Not set")
        title = order[found].title
        ok = found == index % len(order)
        return Check(check_id, label, ok, title if ok else f"{title} at {found + 1}")

    return [
        Check(
            "run",
            f"No more than {MAX_RUN} of a genre in a row",
            not run or run[2] <= MAX_RUN,
            run_value,
        ),
        slot("opener", "Opener airs first", opener, 0),
        slot("closer", "Closer airs last", closer, -1),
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
    opener: str | None,
    closer: str | None,
    feature: Mapping[str, str | None] | None = None,
) -> list[Album]:
    """The owner's order, changed only where the rules ask for it.

    A Feature's albums move as one unit and keep their order. The opener's
    unit goes first and the closer's last. Between them, each next unit is the
    earliest remaining one that changes genre and artist; failing that, the
    earliest that keeps the run within MAX_RUN; failing that, the earliest.
    """
    opener, closer = pinned(order, opener), pinned(order, closer)
    pool = units(order, feature or {})
    head = [u for u in pool if any(a.id == opener for a in u)]
    tail = [u for u in pool if any(a.id == closer for a in u) and u not in head]
    pool = [u for u in pool if u not in head and u not in tail]
    out = [a for u in head for a in u]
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
    return out + [a for u in tail for a in u]


def segue(previous: Album, album: Album) -> str:
    """A plain sentence from the catalog's own facts about one segue."""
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
    opener: str | None,
    closer: str | None,
    feature: Mapping[str, str | None] | None = None,
) -> list[Step]:
    """The air order the rules draft, with a factual line for each segue."""
    drafted = rules_order(order, opener, closer, feature)
    return [
        Step(a.id, segue(drafted[i - 1], a) if i else None)
        for i, a in enumerate(drafted)
    ]
