"""Operator only: find the albums each Library holds more than once, and merge them.

    python -m palinsesto.library_twins             # dry run: what would merge
    python -m palinsesto.library_twins --counts    # dry run, counts only
    python -m palinsesto.library_twins --apply     # merge, once the owner agrees

Run in a trusted terminal on the Box, from the release folder, like
palinsesto.access_requests. The dry run only reads. It prints each album held
more than once, why, the copy kept and what moves onto it, so it shows a
Library's titles: keep its output out of the repository and logs
(CONSTITUTION §4). --apply is a write to production data outside the app, so
it needs the owner's approval first (CONSTITUTION §7); it merges every group
the dry run lists in one transaction per Workspace under its lock.
"""

import argparse
import asyncio
import json
from collections import Counter

from sqlalchemy import select

from palinsesto.db import async_session, engine
from palinsesto.models.accounts import workspaces
from palinsesto.services import twins


def _copy(c: twins.Copy) -> dict:
    return {
        "title": c.title,
        "artists": c.artists,
        "tracks": c.tracks,
        "links": sorted(c.links),
        "entries": c.entries,
        "rated": c.rated,
        "from": c.came_from,
    }


async def main(apply: bool, counts_only: bool) -> None:
    try:
        async with async_session() as session:
            ids = list(await session.scalars(select(workspaces.c.id)))
        for workspace_id in ids:
            async with async_session() as session, session.begin():
                if apply:
                    await session.execute(
                        select(workspaces.c.id)
                        .where(workspaces.c.id == workspace_id)
                        .with_for_update()
                    )
                groups = await twins.find(session, workspace_id)
                causes = Counter(g.cause for g in groups)
                summary = {
                    "workspace": workspace_id,
                    "groups": len(groups),
                    "albums_removed": sum(len(g.merge) for g in groups),
                    "singles_or_eps_left": sum(len(g.short) for g in groups),
                    "entries_moved": sum(c.entries for g in groups for c in g.merge),
                    "causes": dict(causes),
                }
                print(json.dumps(summary))
                if not counts_only:
                    for g in groups:
                        print(
                            json.dumps(
                                {
                                    "cause": g.cause,
                                    "keep": _copy(g.keep),
                                    "merge": [_copy(c) for c in g.merge],
                                    "left": [_copy(c) for c in g.short],
                                },
                                ensure_ascii=False,
                            )
                        )
                if apply:
                    for g in groups:
                        if g.merge:
                            await twins.merge(session, workspace_id, g)
                    print(json.dumps({"workspace": workspace_id, "merged": True}))
                else:
                    await session.rollback()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--counts", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.apply, args.counts))
