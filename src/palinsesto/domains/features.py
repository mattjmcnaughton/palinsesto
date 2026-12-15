"""Features: a named block of two or three albums that play together. Pure.

A Feature is a theme on the lineup, such as a label hour or a year. Its albums
carry the same `feature` title and always sit next to each other, so every
reorder keeps the block whole: a block moves as one, and a new order puts the
block where its first album lands. A Feature with fewer than two albums left
is no longer a Feature.
"""

from collections.abc import Hashable, Mapping, Sequence

MIN, MAX = 2, 3
TITLE_MAX = 80


def keep_blocks[K: Hashable](
    order: Sequence[K], feature: Mapping[K, str | None]
) -> list[K]:
    """`order` with each Feature's albums gathered where its first one is."""
    members: dict[str, list[K]] = {}
    for key in order:
        if title := feature.get(key):
            members.setdefault(title, []).append(key)
    result: list[K] = []
    placed: set[str] = set()
    for key in order:
        title = feature.get(key)
        if not title:
            result.append(key)
        elif title not in placed:
            placed.add(title)
            result += members[title]
    return result


def move[K: Hashable](
    order: Sequence[K], feature: Mapping[K, str | None], moving: K, to: int
) -> list[K]:
    """Move one album to index `to`. An album in a Feature moves its whole
    block past the album at `to`, unless that album is in the same block."""
    order = list(order)
    title = feature.get(moving)
    to = max(0, min(len(order) - 1, to))
    target = order[to]
    if not title or feature.get(target) == title:
        rest = [k for k in order if k != moving]
        rest.insert(to, moving)
        # Dropped into the middle of a block, it lands after the block.
        return keep_blocks(rest, feature)
    block = [k for k in order if feature.get(k) == title]
    rest = [k for k in order if feature.get(k) != title]
    at = rest.index(target)
    if order.index(moving) < to:
        at += 1
    return rest[:at] + block + rest[at:]


def orphans[K: Hashable](feature: Mapping[K, str | None]) -> list[K]:
    """Albums whose Feature has fewer than MIN albums left."""
    count: dict[str, int] = {}
    for title in feature.values():
        if title:
            count[title] = count.get(title, 0) + 1
    return [k for k, title in feature.items() if title and count[title] < MIN]
