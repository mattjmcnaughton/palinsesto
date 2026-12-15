"""Make Storybook's desk fixture from the prototype seed, through the real API code.

The candidates and checks in the fixture are computed by the backend's
candidate engine, so stories show what the server would. Run with `just
storybook-fixture`, which pipes the prototype seed in and writes
src/palinsesto/web/frontend/src/stories/mocks/desk.json. Needs a migrated,
disposable database whose name contains "test" in PALINSESTO_TEST_DATABASE_URL.
Every artist, album, rating and note in the seed is invented.
"""

import asyncio
import json
import os
import re
import sys
from datetime import UTC, date, datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from palinsesto.domains.candidates import Rules, day_label
from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.producer import picks
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.services.browser_auth import provision
from palinsesto.services.desk import load, view

# The prototype seed still uses its first names for lanes and verdicts.
LANE = {
    "current": "new_release",
    "first": "first_play",
    "gold": "favourite",
    "recurrent": "kept_artist",
    "pick": "pick",
    "manual": "manual",
}
# Its verdicts become stars, and what they said about the artist a mark.
STARS = {"heavy": 5, "keep": 4, "neutral": 3, "pulled": 1, None: None}
MARK = {"heavy": None, "keep": "favourite", "pulled": "blocked"}
# Its reasons use the retired words too; these put them in today's.
REASON_WORDS = (
    (r"Heavy rotation in week", "Five stars in week"),
    (r"Off the log (\d+) weeks\.", r"Last played \1 weeks ago."),
    (r" in rotation\b", ""),
    (r"Never logged\.", "Never played."),
    (r"More from an artist you kept\.", "More from a favourite artist."),
    (
        r"A favourite you had not played in a while\.",
        "Five stars, not played in a while.",
    ),
    (r"You kept (.+) on (\w+ \d+ \w+)\.", r"\1, a favourite artist since \2."),
    # Reasons name the session's day ("on Mon 28 Sep"); the seed's weeks are 2026's.
    (
        r"in week (\d+)",
        lambda m: f"on {day_label(date.fromisocalendar(2026, int(m[1]), 1))}",
    ),
)


def reword(reason: str) -> str:
    for old, new in REASON_WORDS:
        reason = re.sub(old, new, reason)
    return reason


def stable(kind: str, key: str):
    return uuid5(NAMESPACE_URL, f"palinsesto-storybook:{kind}:{key}")


async def build(seed: dict, url: str) -> dict:
    assert "test" in url.rsplit("/", 1)[-1], "Use a disposable test database."
    engine = create_async_engine(url)
    async with engine.connect() as conn, conn.begin():
        session = AsyncSession(bind=conn)
        user = await provision(session, "https://storybook.test/", uuid4().hex)
        workspace = await session.scalar(
            select(workspaces.c.id).where(workspaces.c.owner_id == user)
        )
        artist_ids = {}
        for key, a in seed["artists"].items():
            artist_ids[key] = await session.scalar(
                insert(artists)
                .values(
                    workspace_id=workspace, name=a["name"], uuid=stable("artist", key)
                )
                .returning(artists.c.id)
            )
            for link in a["links"]:
                await session.execute(
                    insert(service_links).values(
                        workspace_id=workspace,
                        artist_id=artist_ids[key],
                        service=link["service"],
                        ref=link["ref"],
                        matched_by=link["matchedBy"],
                    )
                )
        album_ids = {}
        for key, a in seed["albums"].items():
            album_ids[key] = await session.scalar(
                insert(albums)
                .values(
                    workspace_id=workspace,
                    uuid=stable("album", key),
                    title=a["title"],
                    released=date.fromisoformat(a["released"]),
                    label=a.get("label"),
                    tracks=a["tracks"],
                    seconds=a["seconds"],
                    genre=a["genre"],
                    upc=a.get("upc"),
                    note=a.get("note", ""),
                )
                .returning(albums.c.id)
            )
            for position, artist in enumerate(a["artistIds"]):
                await session.execute(
                    insert(album_artists).values(
                        album_id=album_ids[key],
                        artist_id=artist_ids[artist],
                        position=position,
                    )
                )
            for link in a["links"]:
                await session.execute(
                    insert(service_links).values(
                        workspace_id=workspace,
                        album_id=album_ids[key],
                        service=link["service"],
                        ref=link["ref"],
                        matched_by=link["matchedBy"],
                    )
                )
        marks: list[tuple[date, str, str | None]] = []
        for w in seed["weeks"]:
            starts = date.fromisoformat(w["startsOn"])
            sent = w.get("sent")
            # Closed weeks are named as the copy names them; the open one by its day.
            spun = await session.scalar(
                insert(spin_sessions)
                .values(
                    workspace_id=workspace,
                    uuid=stable("week", w["id"]),
                    starts_on=starts,
                    name=f"Week {starts.isocalendar().week}" if w["closed"] else "",
                    closed_at=datetime(
                        starts.year, starts.month, starts.day, tzinfo=UTC
                    )
                    if w["closed"]
                    else None,
                    sent={
                        "at": sent["at"] + "+00:00",
                        "service": "spotify",
                        "playlist_ref": sent["playlistRef"],
                        "album_ids": [
                            str(stable("album", i)) for i in sent["albumIds"]
                        ],
                        "tracks": sum(
                            seed["albums"][i]["tracks"] for i in sent["albumIds"]
                        ),
                        "left_out": 0,
                    }
                    if sent
                    else None,
                )
                .returning(spin_sessions.c.id)
            )
            for position, e in enumerate(w["entries"]):
                await session.execute(
                    insert(spin_entries).values(
                        session_id=spun,
                        album_id=album_ids[e["albumId"]],
                        position=position,
                        lane=LANE[e["lane"]],
                        reason=reword(e["reason"]),
                        stars=STARS[e.get("verdict")],
                        note=e.get("note", ""),
                    )
                )
                if w["closed"] and e.get("verdict") in MARK:
                    marks += [
                        (starts, artist, MARK[e["verdict"]])
                        for artist in seed["albums"][e["albumId"]]["artistIds"]
                    ]
        for starts, artist, mark in sorted(marks, key=lambda m: m[0]):
            await session.execute(
                update(artists)
                .where(artists.c.id == artist_ids[artist])
                .values(
                    mark=mark,
                    marked_at=datetime(
                        starts.year, starts.month, starts.day, tzinfo=UTC
                    ),
                )
            )
        # One Pick the owner approved from the Producer, on an album on no lineup.
        placed = {e["albumId"] for w in seed["weeks"] for e in w["entries"]}
        picked = next(k for k in seed["albums"] if k not in placed)
        await session.execute(
            insert(picks).values(
                workspace_id=workspace,
                album_id=album_ids[picked],
                reason="Synthetic note: a quiet album for this week's late hours.",
            )
        )
        data = {**await load(session, workspace), "sync": None}
        await conn.rollback()
    await engine.dispose()
    synced = datetime.fromisoformat(seed["signals"]["syncedAt"]).replace(tzinfo=UTC)
    result = view(data, Rules())
    result["spotify"] = {
        "state": "connected",
        "client_id": "0123456789abcdef0123456789abcdef",
        "error": None,
        "account_name": "Synthetic Listener",
        "connected_at": "2026-11-02T09:00:00+00:00",
        "synced_at": synced.isoformat(),
        "needs_reconnect": False,
    }
    return result


if __name__ == "__main__":
    url = os.environ["PALINSESTO_TEST_DATABASE_URL"]
    print(json.dumps(asyncio.run(build(json.load(sys.stdin), url)), indent=1))
