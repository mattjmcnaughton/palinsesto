"""Flow checks and the rules draft of an air order. Pure: no HTTP, database or clock.

The weekly checks in rotation.py judge what is in a week. These judge the order
it airs in, for the weekly log and each daily mix alike:

- no more than two albums of one genre in a row;
- the opener the owner pinned airs first, and the closer last.

Unsorted is not a genre: it never counts toward a run, and it breaks one,
because nobody knows yet whether it matches its neighbours.
"""

from collections.abc import Sequence
from dataclasses import dataclass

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


def rules_order(
    order: Sequence[Album], opener: str | None, closer: str | None
) -> list[Album]:
    """The owner's order, changed only where the rules ask for it.

    The opener goes first and the closer last. Between them, each next album is
    the earliest remaining one that changes genre and artist; failing that, the
    earliest that keeps the run within MAX_RUN; failing that, the earliest.
    """
    opener, closer = pinned(order, opener), pinned(order, closer)
    head = [a for a in order if a.id == opener]
    tail = [a for a in order if a.id == closer and a.id != opener]
    pool = [a for a in order if a not in head and a not in tail]
    out = list(head)
    while pool:
        prev = out[-1] if out else None

        def fits(album: Album, strict: bool, prev=prev) -> bool:
            if prev is None:
                return True
            if _shares_artist(prev, album):
                return False
            if strict:
                return _run_after(out, album) <= 1
            return _run_after(out, album) <= MAX_RUN

        chosen = next(
            (a for a in pool if fits(a, True)),
            next((a for a in pool if fits(a, False)), pool[0]),
        )
        out.append(chosen)
        pool.remove(chosen)
    return out + tail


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
    order: Sequence[Album], opener: str | None, closer: str | None
) -> list[Step]:
    """The air order the rules draft, with a factual line for each segue."""
    drafted = rules_order(order, opener, closer)
    return [
        Step(a.id, segue(drafted[i - 1], a) if i else None)
        for i, a in enumerate(drafted)
    ]
